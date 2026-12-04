"""« Cité par »: the decisions citing a decision, with their passages.

``GET /api/project/decisions/<source>/<record_key>/cited-by/`` (see
docs/legal-research.md). A decision is cited by the phrases that name it,
so no citation graph is needed: a phrase query over every case-law index
finds the citing decisions, and the highlighted fragment around the phrase
is the citing passage. The phrases are

- a leading decision's number without its collection (``143 IV 339``
  matches ``ATF``, ``BGE``, ``DTF`` and the later items of a list) and the
  docket of the judgment it publishes (``6B_478/2016``, read from the head
  of its text);
- a Federal Court judgment's docket;
- a cantonal case number when it is distinctive (``ARMP.2023.167``,
  ``UH110338``; ``lr_legal.docket_phrase``);
- an ECtHR application number (``29553/08``).

The decision's own other versions are left out: documents whose citation
or case number is one of its own (the Federal Court judgment of an ATF)
and, for a Federal Court judgment, the ATF of the same day that publishes
it, returned as ``published_as`` instead.

Each passage gets a treatment from ``lr_legal.classify_treatment``; a
decision's treatment is the most severe of its passages', and ``cited``
when no cue is recognised. Negative treatments are rare and may be on any
page, so a second search finds the citing decisions with a negative cue
near the citation; those whose passage is confirmed negative are the
``signals``. All the searches run in one ``msearch``.
"""

from __future__ import annotations

import logging
import re

from dataclasses import dataclass
from typing import Any

from literev.libs.research.case_law import (
    HIT_SOURCE_FIELDS,
    CaseLawUnavailable,
    decision_metadata,
    find_document,
)
from literev.libs.research.decision_links import (
    ATF_COLLECTIONS,
    FEDERAL_COURT_SOURCES,
    LEADING_SOURCES,
    hit_source,
)
from literev.libs.research.es_client import elasticsearch_client
from literev.libs.sources import SOURCES, source_info
from lr_legal import (
    Treatment,
    classify_treatment,
    docket_phrase,
    extract_citations,
    find_citation_spans,
    search_phrase,
    treatment_cues,
)
from lr_search import (
    MAX_CITING_WINDOW,
    cited_by_body,
    citing_query,
    negative_treatment_body,
    published_version_body,
    published_version_filter,
    split_highlight,
)

logger = logging.getLogger(__name__)

PAGE_SIZE = 20
MAX_PAGE = MAX_CITING_WINDOW // PAGE_SIZE
MAX_SIGNALS = 10
# The head of an ATF (number, title, docket and date of the judgment)
# ends with its "Regeste"; the docket is in the first few hundred chars.
ATF_HEAD_CHARS = 600
_ATF_HEAD_END = re.compile(r"\bReg(?:este|esto)\b")
_APPLICATION_NUMBER = re.compile(r"^\d{3,6}/\d{2}$")
# Most severe first: a decision's treatment is its most severe passage's.
SEVERITY: tuple[Treatment, ...] = (
    Treatment.OVERRULED,
    Treatment.CRITICIZED,
    Treatment.DISTINGUISHED,
    Treatment.FOLLOWED,
    Treatment.CITED,
)
NEGATIVE: tuple[Treatment, ...] = (Treatment.OVERRULED, Treatment.CRITICIZED)
_WHITESPACE = re.compile(r"\s+")


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _hit_metadata(hit: dict[str, Any]) -> dict[str, Any] | None:
    """Display metadata of a hit, ``None`` without a record key."""
    document = hit.get("_source") or {}
    record_key = _text(document.get("record_key")) or _text(hit.get("_id"))
    if not record_key:
        return None
    source = hit_source(hit, document) or _text(hit.get("_index"))
    return decision_metadata(source, document, record_key)


@dataclass(frozen=True)
class CitationForms:
    """How a decision is cited, and how its own versions are recognised.

    ``phrases`` are searched in the text of the other decisions;
    ``own_references`` are the ``citation`` / ``decision_type`` values of
    its own versions; ``docket`` is the Federal Court docket, if any.
    """

    phrases: tuple[str, ...]
    own_references: tuple[str, ...]
    docket: str | None


def _atf_head_docket(text: str) -> str | None:
    """The docket of the judgment an ATF publishes, from its head."""
    head = text[:ATF_HEAD_CHARS]
    end = _ATF_HEAD_END.search(head)
    if end is not None:
        head = head[: end.start()]
    for span in find_citation_spans(head):
        if span.citation.kind == "TF":
            return search_phrase(span.citation)
    return None


def citation_forms(source: str, document: dict[str, Any]) -> CitationForms:
    """The phrases citing a decision and the references of its versions.

    Parameters
    ----------
    source
        The decision's source key.
    document
        Its ``_source``: ``citation``, ``decision_type``, plus
        ``document_text`` for a leading decision and
        ``application_numbers`` for an ECtHR one.
    """
    values = list(
        dict.fromkeys(
            value
            for value in (
                _text(document.get("citation")),
                _text(document.get("decision_type")),
            )
            if value
        )
    )
    phrases: list[str] = []
    own = list(values)
    docket: str | None = None
    if source == "echr":
        numbers = document.get("application_numbers") or []
        if isinstance(numbers, str):
            numbers = [numbers]
        phrases.extend(
            number.strip()
            for number in numbers
            if isinstance(number, str)
            and _APPLICATION_NUMBER.match(number.strip())
        )
    else:
        for value in values:
            citations = extract_citations(value)
            if citations and citations[0].kind == "ATF":
                number = search_phrase(citations[0])
                phrases.append(number)
                own.extend(f"{name} {number}" for name in ATF_COLLECTIONS)
            elif citations:
                docket = search_phrase(citations[0])
                phrases.append(docket)
            else:
                phrase = docket_phrase(value)
                if phrase:
                    phrases.append(phrase)
    if source in LEADING_SOURCES:
        docket = _atf_head_docket(_text(document.get("document_text")))
        if docket:
            phrases.append(docket)
            own.append(docket)
    return CitationForms(
        phrases=tuple(dict.fromkeys(phrases)),
        own_references=tuple(dict.fromkeys(own)),
        docket=docket,
    )


def _severity(treatment: Treatment) -> int:
    return SEVERITY.index(treatment)


def _passages(hit: dict[str, Any]) -> list[dict[str, Any]]:
    fragments = (hit.get("highlight") or {}).get("document_text") or []
    passages = []
    for fragment in fragments:
        if not isinstance(fragment, str):
            continue
        text, spans = split_highlight(fragment)
        if not text.strip():
            continue
        passages.append(
            {
                "text": text,
                "highlights": [list(span) for span in spans],
                "treatment": classify_treatment(text).value,
            }
        )
    return passages


def _citing_decision(hit: dict[str, Any]) -> dict[str, Any] | None:
    meta = _hit_metadata(hit)
    if meta is None:
        return None
    passages = _passages(hit)
    treatment = min(
        (Treatment(passage["treatment"]) for passage in passages),
        key=_severity,
        default=Treatment.CITED,
    )
    return {**meta, "treatment": treatment.value, "passages": passages}


def _mentions(passage: str, phrases: tuple[str, ...]) -> bool:
    text = _WHITESPACE.sub(" ", passage).lower()
    return any(
        _WHITESPACE.sub(" ", phrase).lower() in text for phrase in phrases
    )


def _signal(
    hit: dict[str, Any], phrases: tuple[str, ...]
) -> dict[str, Any] | None:
    """A citing decision whose passage naming the decision is negative."""
    decision = _citing_decision(hit)
    if decision is None:
        return None
    passages = [
        passage
        for passage in decision["passages"]
        if Treatment(passage["treatment"]) in NEGATIVE
        and _mentions(passage["text"], phrases)
    ]
    if not passages:
        return None
    treatment = min(
        (Treatment(passage["treatment"]) for passage in passages),
        key=_severity,
    )
    return {**decision, "treatment": treatment.value, "passages": passages}


def _published(hit: dict[str, Any]) -> dict[str, Any] | None:
    meta = _hit_metadata(hit)
    if meta is None:
        return None
    return {
        key: meta[key]
        for key in ("source", "record_key", "citation", "decision_date")
    }


def _msearch(
    client: Any, searches: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Run ``(header, body)`` pairs in one request; one response each."""
    from elasticsearch import ApiError, TransportError

    try:
        response = client.msearch(searches=searches)
    except (ApiError, TransportError) as exc:
        raise CaseLawUnavailable(str(exc)) from exc
    items = list((response or {}).get("responses") or [])
    expected = len(searches) // 2
    items += [{"error": {"type": "missing_response"}}] * (
        expected - len(items)
    )
    return items[:expected]


def cited_by(
    source: str, record_key: str, *, page: int = 1, client: Any | None = None
) -> dict[str, Any] | None:
    """The decisions citing a decision, most recent first.

    Parameters
    ----------
    source, record_key
        The cited decision.
    page
        1-based page of :data:`PAGE_SIZE` decisions, at most
        :data:`MAX_PAGE`.
    client
        Elasticsearch client; the shared one by default.

    Returns
    -------
    dict | None
        The "Cited-by object" of docs/legal-research.md, or ``None`` when
        the source is unknown or the decision does not exist.

    Raises
    ------
    CaseLawUnavailable
        When Elasticsearch cannot be reached or the main search fails.
    """
    if source_info(source) is None:
        return None
    es = client if client is not None else elasticsearch_client()
    fields = [*HIT_SOURCE_FIELDS, "application_numbers"]
    if source in LEADING_SOURCES:
        fields.append("document_text")
    document = find_document(es, source, record_key, fields)
    if document is None:
        return None
    key = _text(document.get("record_key")) or record_key
    meta = decision_metadata(source, document, key)
    forms = citation_forms(source, document)
    page = max(1, min(int(page), MAX_PAGE))
    offset = (page - 1) * PAGE_SIZE
    result: dict[str, Any] = {
        "source": source,
        "record_key": key,
        "citation": meta["citation"],
        "phrases": list(forms.phrases),
        "page": page,
        "page_size": PAGE_SIZE,
        "total": 0,
        "has_more": False,
        "results": [],
        "signals": [],
        "published_as": None,
    }
    if not forms.phrases:
        return result

    published_filter = None
    published_body = None
    decision_date = meta["decision_date"]
    if source in FEDERAL_COURT_SOURCES and forms.docket and decision_date:
        published_filter = published_version_filter(
            LEADING_SOURCES, decision_date
        )
        published_body = published_version_body(
            forms.docket,
            indices=LEADING_SOURCES,
            decision_date=decision_date,
            source_fields=HIT_SOURCE_FIELDS,
        )
    query = citing_query(
        forms.phrases,
        exclude_ids=[key],
        own_references=forms.own_references,
        published_version=published_filter,
    )
    cues = [cue for treatment in NEGATIVE for cue in treatment_cues(treatment)]
    header = {
        "index": ",".join(info.key for info in SOURCES),
        "ignore_unavailable": True,
        "allow_no_indices": True,
    }
    bodies = [
        cited_by_body(
            query,
            source_fields=HIT_SOURCE_FIELDS,
            offset=offset,
            size=PAGE_SIZE,
        ),
        negative_treatment_body(
            forms.phrases,
            cues,
            query=query,
            source_fields=HIT_SOURCE_FIELDS,
            size=MAX_SIGNALS,
        ),
    ]
    if published_body is not None:
        bodies.append(published_body)
    items = _msearch(es, [part for body in bodies for part in (header, body)])

    main, negative, *rest = items
    if main.get("error"):
        raise CaseLawUnavailable(f"Cited-by search failed: {main['error']}")
    hits = (main.get("hits") or {}).get("hits") or []
    total = (main.get("hits") or {}).get("total") or {}
    result["total"] = int(
        total.get("value", 0) if isinstance(total, dict) else total
    )
    result["results"] = [
        decision
        for decision in (_citing_decision(hit) for hit in hits)
        if decision is not None
    ]
    result["has_more"] = offset + PAGE_SIZE < min(
        result["total"], MAX_CITING_WINDOW
    )
    if negative.get("error"):
        logger.warning("Negative-treatment search failed: %s", negative)
    else:
        result["signals"] = [
            signal
            for signal in (
                _signal(hit, forms.phrases)
                for hit in (negative.get("hits") or {}).get("hits") or []
            )
            if signal is not None
        ]
    if rest and not rest[0].get("error"):
        published = (rest[0].get("hits") or {}).get("hits") or []
        if published:
            result["published_as"] = _published(published[0])
    return result
