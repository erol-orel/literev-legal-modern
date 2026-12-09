"""Keep the Geneva Cour de justice chambers current from entscheidsuche.ch.

The three chamber sources (``chambre_civile``, ``chambre_penale``,
``chambre_administrative``) were built from the court's export
(``import_geneva_export``), which stops in October 2025. entscheidsuche.ch
publishes the same court, chamber by chamber (``GE_CJ_0xx``).
:data:`GENEVA_FEEDS` maps each chamber that belongs to a chamber source to
it, under the export's collection; ``manage.py update_geneva_chambers`` adds
the decisions a chamber does not hold yet:

- a decision is *present* when the chamber holds a record with its decision
  number (``ACJC/1352/2025``, read from the header of the published text,
  see :func:`~literev.libs.entscheidsuche.geneva_decision_number`), else
  with its case number on its date, or the entscheidsuche record itself
  from an earlier run (:func:`present_records`);
- a new decision is written in the chamber's document shape
  (:func:`chamber_document`): ``decision_type`` the decision number,
  ``procedure_type`` the case number, ``collector_name`` the collection,
  ``descriptors`` the abstract's keywords. Fields that only the export
  holds (HTML, result, parties, appeals) are left out, not invented.

The mapping was checked against the export's collections
(:data:`lr_search.geneva_export.GENEVA_COLLECTIONS`) and the decision series
of each chamber: see ``docs/federal-court-integration.md``.
"""

from __future__ import annotations

import datetime

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from literev.libs.entscheidsuche import (
    DECISION_INDEX_PREFIX,
    CourtSelector,
    EntscheidsucheCourt,
    map_hit,
)
from literev.libs.search import FRESHNESS_BODY
from lr_legal import (
    decision_number,
    identity_keys,
    number_variants,
    same_decision,
)
from lr_search import alias_state

GENEVA_CANTON = "GE"
# Fields of an existing chamber document the presence check compares.
PRESENCE_FIELDS: tuple[str, ...] = (
    "record_key",
    "decision_type",
    "procedure_type",
    "decision_date",
    "collector_name",
)
# Matched by its own record key: a decision imported by an earlier run.
EARLIER_RUN = "entscheidsuche"
_NUMERIC_TYPES = frozenset(
    {"long", "integer", "short", "byte", "double", "float", "unsigned_long"}
)
_MAX_PRESENCE_HITS = 10_000


@dataclass(frozen=True, slots=True)
class GenevaFeed:
    """One entscheidsuche chamber of the Cour de justice and its source.

    Parameters
    ----------
    code
        entscheidsuche ``hierarchy`` code of the chamber (``GE_CJ_011``).
    chamber
        The chamber source it feeds (``chambre_penale``).
    collection
        The export's collection of the same decisions (``pcpr``), written
        as ``collector_name``.
    name
        The chamber's name, for the ``court`` field.
    """

    code: str
    chamber: str
    collection: str
    name: str

    @property
    def court(self) -> EntscheidsucheCourt:
        """The court :func:`~literev.libs.entscheidsuche.map_hit` maps with:
        cited by decision number (``geneva`` style)."""
        return EntscheidsucheCourt(
            self.chamber,
            (CourtSelector(self.code),),
            name=f"Cour de justice, {self.name}",
            citation_style="geneva",
        )


#: The entscheidsuche chambers that make up the chamber sources. Chambers
#: 005 (legal aid, DAAJ), 008, 010 and 012 (former chambers) were never in
#: the export's collections; 014 (ATAS) and 015 (ACST) are the sources
#: ``ge_cj_014`` and ``ge_cj_015``.
GENEVA_FEEDS: tuple[GenevaFeed, ...] = (
    GenevaFeed("GE_CJ_001", "chambre_civile", "acjc", "Chambre civile"),
    GenevaFeed("GE_CJ_002", "chambre_civile", "sommaires", "Chambre civile"),
    GenevaFeed(
        "GE_CJ_003", "chambre_civile", "caph", "Chambre des prud'hommes"
    ),
    GenevaFeed(
        "GE_CJ_004", "chambre_civile", "cabl", "Chambre des baux et loyers"
    ),
    GenevaFeed(
        "GE_CJ_006", "chambre_civile", "das", "Chambre de surveillance"
    ),
    GenevaFeed(
        "GE_CJ_007",
        "chambre_civile",
        "dcso",
        "Chambre de surveillance des Offices des poursuites et faillites",
    ),
    GenevaFeed(
        "GE_CJ_009",
        "chambre_penale",
        "parp",
        "Chambre pénale d'appel et de révision",
    ),
    GenevaFeed(
        "GE_CJ_011", "chambre_penale", "pcpr", "Chambre pénale de recours"
    ),
    GenevaFeed(
        "GE_CJ_013",
        "chambre_administrative",
        "ata",
        "Chambre administrative",
    ),
)

GENEVA_CHAMBER_SOURCES: tuple[str, ...] = tuple(
    dict.fromkeys(feed.chamber for feed in GENEVA_FEEDS)
)


class ChamberIndexError(RuntimeError):
    """A chamber's index cannot take the update."""


def _body(response: Any) -> Any:
    return getattr(response, "body", response)


def feeds_of(chamber: str) -> tuple[GenevaFeed, ...]:
    """The feeds of one chamber source, in :data:`GENEVA_FEEDS` order."""
    return tuple(feed for feed in GENEVA_FEEDS if feed.chamber == chamber)


def feed_for_record(
    record: dict[str, Any], feeds: tuple[GenevaFeed, ...]
) -> GenevaFeed | None:
    """The feed among ``feeds`` an entscheidsuche record belongs to."""
    codes = record.get("hierarchy") or []
    return next((feed for feed in feeds if feed.code in codes), None)


def feed_query(
    feeds: tuple[GenevaFeed, ...],
    since: datetime.date | None,
    *,
    index_prefix: str = DECISION_INDEX_PREFIX,
) -> dict[str, Any]:
    """The entscheidsuche search for ``feeds`` decided on or after ``since``.

    Oldest first, then by id: an interrupted run resumes from the newest
    decision it wrote (the default ``--since``), and ``search_after``
    pages on a stable order.
    """
    filters: list[dict[str, Any]] = [
        {"prefix": {"_index": index_prefix}},
        {"terms": {"hierarchy": [feed.code for feed in feeds]}},
    ]
    if since is not None:
        filters.append({"range": {"date": {"gte": since.isoformat()}}})
    return {
        "query": {"bool": {"filter": filters}},
        "sort": [{"date": "asc"}, {"id": "asc"}],
    }


def _is_keyword_list(segment: str) -> bool:
    """Geneva's abstracts list keywords in capitals (``DÉTENTION
    PROVISOIRE;RISQUE DE COLLUSION``)."""
    return any(char.isalpha() for char in segment) and segment == (
        segment.upper()
    )


def split_abstract(summary: str) -> tuple[str, str]:
    """The keywords and the prose of a mapped Geneva abstract.

    Parameters
    ----------
    summary
        The mapper's ``summary``: the abstract's segments joined by
        ``" | "``, its provisions already moved to ``standards``.

    Returns
    -------
    tuple[str, str]
        The keywords as the export writes its ``descriptors``
        (``SUSPENSION DE LA PROCÉDURE;PRINCIPE DE LA CÉLÉRITÉ``), and the
        other segments as the summary; ``""`` for what is missing.
    """
    keywords: list[str] = []
    prose: list[str] = []
    for segment in (part.strip() for part in summary.split(" | ")):
        if not segment:
            continue
        if _is_keyword_list(segment):
            keywords.extend(
                word.strip() for word in segment.split(";") if word.strip()
            )
        else:
            prose.append(segment)
    return ";".join(dict.fromkeys(keywords)), " | ".join(prose)


def chamber_document(
    record: dict[str, Any],
    feed: GenevaFeed,
    *,
    full_text: str | None = None,
) -> dict[str, Any] | None:
    """Map an entscheidsuche record into its chamber's document shape.

    Parameters
    ----------
    record
        The entscheidsuche ``_source``.
    feed
        The chamber it belongs to.
    full_text
        The complete text of a record cut upstream (see
        :func:`~literev.libs.entscheidsuche.map_hit`).

    Returns
    -------
    dict[str, Any] | None
        The document, or ``None`` without usable text. ``decision_type`` is
        the decision number the header gives, else ``""``;
        ``procedure_type`` the case number; ``citation`` the decision
        number, else the case number.
    """
    mapped = map_hit(
        record,
        collector_name=feed.collection,
        court=feed.court,
        full_text=full_text,
    )
    if mapped is None:
        return None
    document = dict(mapped)
    document.pop("dockets", None)
    citation = str(document["citation"])
    descriptors, summary = split_abstract(str(document["summary"]))
    document.update(
        decision_type=citation if decision_number(citation) else "",
        procedure_type=mapped["decision_type"],
        descriptors=descriptors,
        summary=summary,
    )
    return document


def document_keys(document: dict[str, Any]) -> frozenset[str]:
    """The identity keys of a chamber document (export or update)."""
    return identity_keys(
        [
            str(document.get("decision_type") or ""),
            str(document.get("procedure_type") or ""),
        ],
        canton=GENEVA_CANTON,
        decision_date=str(document.get("decision_date") or "") or None,
    )


def presence_query(documents: list[dict[str, Any]]) -> dict[str, Any]:
    """The search for the chamber records that may be ``documents``.

    Candidates only: their record key, decision number (as written with a
    four- and a two-digit year) or case number on the date; the match is
    decided by :func:`present_records`.
    """
    should: list[dict[str, Any]] = [
        {"ids": {"values": [str(d["record_key"]) for d in documents]}}
    ]
    for document in documents:
        should.extend(
            {"match_phrase": {"decision_type": variant}}
            for variant in number_variants(str(document["decision_type"]))
        )
        case = str(document.get("procedure_type") or "")
        day = document.get("decision_date")
        if case and day:
            should.append(
                {
                    "bool": {
                        "filter": [
                            {"match_phrase": {"procedure_type": case}},
                            {"term": {"decision_date": day}},
                        ]
                    }
                }
            )
    return {"bool": {"should": should, "minimum_should_match": 1}}


def present_records(
    client: Any, index: str, documents: list[dict[str, Any]]
) -> dict[str, str]:
    """Which ``documents`` the chamber ``index`` already holds.

    Returns
    -------
    dict[str, str]
        ``record_key`` of each document held → the collection
        (``collector_name``) of the record that holds it, or
        :data:`EARLIER_RUN` when it is the entscheidsuche record itself.
    """
    if not documents:
        return {}
    response = _body(
        client.search(
            index=index,
            query=presence_query(documents),
            size=min(_MAX_PRESENCE_HITS, 20 * len(documents)),
            source=list(PRESENCE_FIELDS),
        )
    )
    held = [
        (str(hit.get("_id")), hit.get("_source") or {})
        for hit in response.get("hits", {}).get("hits", [])
    ]
    keys = [(key, source, document_keys(source)) for key, source in held]
    found: dict[str, str] = {}
    for document in documents:
        record_key = str(document["record_key"])
        own = document_keys(document)
        for key, source, other in keys:
            if key == record_key:
                found[record_key] = EARLIER_RUN
                break
            if same_decision(own, other):
                found[record_key] = str(source.get("collector_name") or "")
                break
    return found


def newest_decision(client: Any, index: str) -> datetime.date | None:
    """The newest decision date in ``index`` that is not in the future."""
    response = _body(client.search(index=index, **FRESHNESS_BODY))
    latest = (
        ((response.get("aggregations") or {}).get("decided") or {}).get(
            "latest"
        )
        or {}
    ).get("value_as_string")
    return datetime.date.fromisoformat(latest[:10]) if latest else None


def write_index(client: Any, chamber: str) -> str:
    """The one index behind the chamber's alias, which the update writes.

    Raises
    ------
    ChamberIndexError
        When the chamber has no index or several, or keys its records as
        numbers (``record_key`` mapped as a number would refuse
        entscheidsuche's ids).
    """
    state = alias_state(client, chamber)
    if not state.exists:
        raise ChamberIndexError(f"'{chamber}' has no index.")
    if len(state.indices) != 1:
        raise ChamberIndexError(
            f"'{chamber}' points at several indexes "
            f"({', '.join(state.indices)}): update one at a time."
        )
    [index] = state.indices
    mappings = _body(client.indices.get_mapping(index=index))
    properties = (
        (mappings.get(index) or {}).get("mappings", {}).get("properties", {})
    )
    kind = (properties.get("record_key") or {}).get("type")
    if kind in _NUMERIC_TYPES:
        raise ChamberIndexError(
            f"'{index}' maps record_key as {kind}: entscheidsuche ids would "
            "be refused."
        )
    return index


def _write_blocked(client: Any, index: str) -> bool:
    settings = _body(
        client.indices.get_settings(index=index, name="index.blocks.write")
    )
    value = (
        ((settings.get(index) or {}).get("settings") or {})
        .get("index", {})
        .get("blocks", {})
        .get("write")
    )
    return str(value).lower() == "true"


@contextmanager
def writable(client: Any, index: str) -> Iterator[None]:
    """Lift the write block of ``index`` (``es-legal-setup``) while writing.

    The block is put back afterwards, also when the writing fails.
    """
    blocked = _write_blocked(client, index)
    if blocked:
        client.indices.put_settings(
            index=index, settings={"index.blocks.write": False}
        )
    try:
        yield
    finally:
        if blocked:
            client.indices.put_settings(
                index=index, settings={"index.blocks.write": True}
            )
