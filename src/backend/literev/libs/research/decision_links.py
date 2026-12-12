"""Links from a decision's text to the decisions and statutes it cites.

The decision viewer turns the references in a decision's text into links
(the ``links`` of the decision object, docs/legal-research.md):

- a leading decision (``ATF 143 IV 339``, ``BGE …``, ``DTF …``, and the
  later items of a list such as ``ATF 146 IV 231; 143 IV 339``) or a Federal
  Court docket (``6B_478/2016``) links to that decision in the viewer when
  it is indexed; one search resolves every cited decision. A reference that
  does not resolve, or a failed search, leaves the text plain;
- a federal statute article (``art. 429 al. 1 let. c CPP``) of the Fedlex
  catalogue links to its text (``GET /api/project/statutes/<sr>/<article>/``).
  In the decision of a source that is not federal (a cantonal court or
  authority, a sports tribunal, the ECtHR: a ``SourceInfo.canton`` other
  than ``CH``), an act generated from Fedlex links only when the
  text also gives its SR number or title: ``art. 12 LPers`` in a cantonal
  decision is the canton's staff act, not the federal one. The curated acts
  (CPP, CO, Cst., …) link in every decision;
- a Geneva article links to its text by its rsGE number, with ``canton``
  ``GE``: in a Geneva decision by its bare abbreviation (``art. 62 LPA``,
  ``art. 9 LaCP``), anywhere when the text names the canton
  (``art. 62 LPA/GE``), for the acts of the Geneva catalogue
  (``lr_fedlex.geneva``).

Offsets are code points into the decision's ``text`` (Python string
indices); the frontend converts them to UTF-16.
"""

from __future__ import annotations

import logging

from typing import Any, Iterable, Sequence

from elasticsearch import ApiError, TransportError

from literev.libs.sources import source_info
from lr_fedlex.references import extract_references
from lr_legal import Citation, extract_citations, find_citation_spans
from lr_search import is_version_of, references_body

logger = logging.getLogger(__name__)

# Where a cited leading decision and a cited docket are indexed.
LEADING_SOURCES: tuple[str, ...] = ("atf", "atf_avant_1954")
FEDERAL_COURT_SOURCES: tuple[str, ...] = ("bundesgericht",)
# A long judgment cites a few dozen decisions; this bounds the search.
MAX_RESOLVED = 300
RESOLVE_FIELDS: list[str] = [
    "record_key",
    "citation",
    "decision_type",
    "collector_name",
]
ATF_COLLECTIONS: tuple[str, ...] = ("ATF", "BGE", "DTF")


def citation_references(citation: Citation) -> list[str]:
    """The ``citation`` / ``decision_type`` values that name ``citation``.

    A leading decision is indexed as ``ATF 143 IV 339`` (citation) and
    ``BGE 143 IV 339`` (decision type), in any of the three collection
    names; a Federal Court judgment under its docket.
    """
    if citation.kind == "ATF":
        number = citation.text.removeprefix("ATF ")
        return [f"{collection} {number}" for collection in ATF_COLLECTIONS]
    return [citation.text.removeprefix("TF ")]


def _citation_keys(values: Iterable[Any]) -> set[str]:
    keys: set[str] = set()
    for value in values:
        if isinstance(value, str):
            keys.update(citation.key for citation in extract_citations(value))
    return keys


def resolve_citations(
    client: Any, citations: Iterable[Citation]
) -> dict[str, tuple[str, str]]:
    """Map citation keys to the ``(source, record_key)`` of the decision.

    A leading decision resolves to the ``atf`` indexes, a docket to the
    Federal Court's; a citation that matches no document, or a failed
    search, is left out.
    """
    wanted = {citation.key: citation for citation in citations}
    if not wanted:
        return {}
    references = sorted(
        {
            reference
            for citation in list(wanted.values())[:MAX_RESOLVED]
            for reference in citation_references(citation)
        }
    )
    body = references_body(
        references, source_fields=RESOLVE_FIELDS, size=len(references)
    )
    try:
        response = client.search(
            index=",".join((*LEADING_SOURCES, *FEDERAL_COURT_SOURCES)),
            body=body,
            ignore_unavailable=True,
            allow_no_indices=True,
        )
        hits = response["hits"]["hits"]
    except (ApiError, TransportError, KeyError, TypeError):
        # A link is a convenience: the text stays readable without it.
        logger.warning("Resolving cited decisions failed", exc_info=True)
        return {}
    resolved: dict[str, tuple[str, str]] = {}
    for hit in hits if isinstance(hits, list) else []:
        document = hit.get("_source") or {}
        source = hit_source(hit, document)
        record_key = str(document.get("record_key") or hit.get("_id") or "")
        if not source or not record_key:
            continue
        leading = source in LEADING_SOURCES
        for key in _citation_keys(
            (document.get("citation"), document.get("decision_type"))
        ):
            # A leading decision opens as the ATF, a docket as the judgment.
            if key in wanted and (wanted[key].kind == "ATF") == leading:
                resolved.setdefault(key, (source, record_key))
    return resolved


def hit_source(hit: dict[str, Any], document: dict[str, Any]) -> str:
    """The source key of a hit, ``""`` when it names no registered source.

    A search through an alias reports the versioned index behind it
    (``chambre_penale-20261204…``, see ``lr_search.versioned_index_name``),
    which maps back to the source named by the alias. The collector name is
    the last resort: for the Geneva chambers it holds the collection code
    (``ata``, ``acjc``), not the source key.
    """
    index = hit.get("_index")
    index = index.strip() if isinstance(index, str) else ""
    if source_info(index) is not None:
        return index
    alias = index.rpartition("-")[0]
    if source_info(alias) is not None and is_version_of(index, alias):
        return alias
    collector = document.get("collector_name")
    if isinstance(collector, str) and source_info(collector) is not None:
        return collector
    return ""


def decision_links(
    text: str, *, source: str, record_key: str, client: Any
) -> list[dict[str, Any]]:
    """The links of a decision's text, sorted and never overlapping.

    Parameters
    ----------
    text
        The decision's full text.
    source, record_key
        The decision itself, never linked to. Whether ``source`` is federal
        decides which statute abbreviations link (see the module
        documentation).
    client
        Elasticsearch client used for the one resolution search.

    Returns
    -------
    list[dict]
        ``{"start", "end", "kind": "decision", "source", "record_key"}``
        and ``{"start", "end", "kind": "statute", "act", "sr",
        "article"}`` items; a Geneva article's adds ``"canton": "GE"``
        and its ``sr`` is the rsGE number.
    """
    if not text:
        return []
    spans = find_citation_spans(text)
    targets = resolve_citations(client, (span.citation for span in spans))
    links: list[dict[str, Any]] = []
    for span in spans:
        target = targets.get(span.citation.key)
        if target is None or target == (source, record_key):
            continue
        links.append(
            {
                "start": span.start,
                "end": span.end,
                "kind": "decision",
                "source": target[0],
                "record_key": target[1],
            }
        )
    info = source_info(source)
    federal = info is not None and info.canton == "CH"
    canton = info.canton if info is not None and not federal else ""
    for reference in extract_references(text, federal=federal, canton=canton):
        if reference.end <= reference.start:
            continue
        link: dict[str, Any] = {
            "start": reference.start,
            "end": reference.end,
            "kind": "statute",
            "act": reference.act or "",
            "article": reference.article,
        }
        if reference.sr is not None:
            link["sr"] = reference.sr
        elif reference.cantonal_sr is not None and reference.canton:
            link["sr"] = reference.cantonal_sr
            link["canton"] = reference.canton
        else:
            continue
        links.append(link)
    return _without_overlaps(links)


def _without_overlaps(
    links: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    for link in sorted(links, key=lambda item: (item["start"], -item["end"])):
        if kept and link["start"] < kept[-1]["end"]:
            continue
        kept.append(link)
    return kept
