"""« Cité par » and the subsequent history of a decision.

``GET /api/project/decisions/<source>/<record_key>/cited-by/`` and
``…/history/`` (see docs/legal-research.md). A decision is cited by the
phrases that name it, so no citation graph is needed: a phrase query over
every case-law index finds the citing decisions, and the highlighted
fragment around the phrase is the citing passage. The phrases are

- a leading decision's number without its collection (``143 IV 339``
  matches ``ATF``, ``BGE``, ``DTF`` and the later items of a list) and the
  dockets of the judgments it publishes (``6B_478/2016``, from its
  ``dockets`` field or the header line naming them);
- a Federal Court judgment's docket;
- a cantonal case number when it is distinctive (``ARMP.2023.167``,
  ``UH110338``; ``lr_legal.docket_phrase``);
- an ECtHR application number (``29553/08``).

The decision's own other versions are left out: documents whose citation
or case number is one of its own (the Federal Court judgment of an ATF)
and, for a Federal Court judgment, the ATF that publishes it, returned as
``published_as`` instead.

Each citation in a passage gets a treatment from
``lr_legal.classify_treatment``; a passage's and a decision's treatment is
the most severe one, ``cited`` when no rule holds. Negative treatments are
rare and may be on any page, so a second search finds the citing decisions
with a negative cue near the citation; those whose text is classified
negative around one of its citations are the ``signals``, with the
citation's sentence and the next one as their passage. A decision of the
page that is also a signal takes the signal's treatment and passage.

A later decision ruling on an appeal against this one is its subsequent
history: its header names the decision (case number and date) after
"recours contre" / "Beschwerde gegen" / "ricorso contro", and its
operative part says whether the appeal was allowed
(``lr_legal.appeal_ruling``). A third search finds the candidates. The
searches of one request run in one ``msearch``.
"""

from __future__ import annotations

import logging
import re

from dataclasses import dataclass
from typing import Any

from literev.libs.research.case_law import (
    HIT_SOURCE_FIELDS,
    OUTCOME_SOURCE_FIELDS,
    CaseLawUnavailable,
    decision_metadata,
    describe_error,
    find_document,
    outcome_of,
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
    APPEAL_NOUNS,
    APPEAL_PREPOSITIONS,
    Treatment,
    appeal_ruling,
    classify_treatment,
    docket_phrase,
    extract_citations,
    find_citation_spans,
    is_negative_treatment,
    most_severe,
    search_phrase,
    treatment_cues,
    treatment_passage,
)
from lr_research.citations import published_from
from lr_search import (
    MAX_CITING_WINDOW,
    appeal_candidates_body,
    cited_by_body,
    cited_by_count_body,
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
# Candidates of the negative-cue search; most are only "cited" once their
# text is classified, so several times MAX_SIGNALS are read.
SIGNAL_CANDIDATES = 30
# How far before a phrase a citation's collection may start ("BGE ").
_CITATION_LEAD = 30
# Appeal rulings naming a decision: rarely more than one or two.
MAX_APPEALS = 5
_APPLICATION_NUMBER = re.compile(r"^\d{3,6}/\d{2}$")
NEGATIVE_TREATMENTS: tuple[Treatment, ...] = tuple(
    treatment for treatment in Treatment if is_negative_treatment(treatment)
)
# No appeal lies from these: the ECtHR and the published leading decisions.
NO_APPEAL_SOURCES: tuple[str, ...] = ("echr", *LEADING_SOURCES)
# A citing decision's metadata, and what its outcome badge is read from.
CITING_SOURCE_FIELDS: list[str] = [*HIT_SOURCE_FIELDS, *OUTCOME_SOURCE_FIELDS]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def hit_metadata(hit: dict[str, Any]) -> dict[str, Any] | None:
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
    its own versions; ``docket`` is a Federal Court judgment's own docket.
    """

    phrases: tuple[str, ...]
    own_references: tuple[str, ...]
    docket: str | None


def _atf_dockets(document: dict[str, Any]) -> tuple[str, ...]:
    """The dockets of the judgments an ATF publishes (joined cases too).

    The importer's ``dockets`` field when present, otherwise the header
    line naming them ("6B_611/2012 / 6B_693/2012 vom 19. April 2013"),
    read by the importer's own parser (``lr_research.citations
    .published_from``): a docket the header only mentions (a revised
    judgment) is another judgment.
    """
    stored = document.get("dockets")
    if isinstance(stored, str):
        stored = [stored]
    if isinstance(stored, list):
        dockets = [_text(value) for value in stored if _text(value)]
        if dockets:
            return tuple(dict.fromkeys(dockets))
    return tuple(
        dict.fromkeys(
            citation.label
            for citation in published_from(
                _text(document.get("document_text"))
            )
        )
    )


def citation_forms(source: str, document: dict[str, Any]) -> CitationForms:
    """The phrases citing a decision and the references of its versions.

    Parameters
    ----------
    source
        The decision's source key.
    document
        Its ``_source``: ``citation``, ``decision_type``, plus
        ``dockets`` / ``document_text`` for a leading decision and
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
        docket = None
        dockets = _atf_dockets(document)
        phrases.extend(dockets)
        own.extend(dockets)
    return CitationForms(
        phrases=tuple(dict.fromkeys(phrases)),
        own_references=tuple(dict.fromkeys(own)),
        docket=docket,
    )


def _passages(hit: dict[str, Any]) -> list[dict[str, Any]]:
    """The highlighted passages of a hit, each with its treatment.

    The highlights are the citations; each is classified in its passage,
    and the passage takes the most severe treatment.
    """
    fragments = (hit.get("highlight") or {}).get("document_text") or []
    passages = []
    for fragment in fragments:
        if not isinstance(fragment, str):
            continue
        text, spans = split_highlight(fragment)
        if not text.strip():
            continue
        treatment = most_severe(
            classify_treatment(text, start, end) for start, end in spans
        )
        passages.append(
            {
                "text": text,
                "highlights": [list(span) for span in spans],
                "treatment": treatment.value,
            }
        )
    return passages


def _citing_decision(hit: dict[str, Any]) -> dict[str, Any] | None:
    meta = hit_metadata(hit)
    if meta is None:
        return None
    passages = _passages(hit)
    treatment = most_severe(
        Treatment(passage["treatment"]) for passage in passages
    )
    return {
        **meta,
        "outcome": outcome_of(hit.get("_source") or {}),
        "treatment": treatment.value,
        "passages": passages,
        "appeal": None,
    }


def _phrase_pattern(phrases: tuple[str, ...]) -> re.Pattern[str]:
    """The phrases in a text, whatever the spaces between their words."""
    alternatives = [
        r"\s+".join(re.escape(word) for word in phrase.split())
        for phrase in phrases
        if phrase.split()
    ]
    return re.compile(
        rf"(?<![\w.])(?:{'|'.join(alternatives)})(?!\.?\w)", re.IGNORECASE
    )


def _citation_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """A phrase's bounds widened to the citation holding it ("BGE 1…")."""
    low = max(0, start - _CITATION_LEAD)
    for span in find_citation_spans(text[low:end]):
        if low + span.start <= start < low + span.end:
            return low + span.start, max(end, low + span.end)
    return start, end


def _signal(
    hit: dict[str, Any], pattern: re.Pattern[str]
) -> dict[str, Any] | None:
    """A citing decision whose text is negative around one citation.

    Each citation of the decision in the hit's full text is classified;
    the negative ones become the passages (the citation's sentence and the
    next one).
    """
    meta = hit_metadata(hit)
    text = _text((hit.get("_source") or {}).get("document_text"))
    if meta is None or not text:
        return None
    passages = []
    for match in pattern.finditer(text):
        start, end = _citation_bounds(text, match.start(), match.end())
        treatment = classify_treatment(text, start, end)
        if not is_negative_treatment(treatment):
            continue
        low, high = treatment_passage(text, start, end)
        passages.append(
            {
                "text": text[low:high],
                "highlights": [[start - low, end - low]],
                "treatment": treatment.value,
            }
        )
    if not passages:
        return None
    treatment = most_severe(
        Treatment(passage["treatment"]) for passage in passages
    )
    return {
        **meta,
        "outcome": outcome_of(hit.get("_source") or {}, text),
        "treatment": treatment.value,
        "passages": passages,
        "appeal": None,
    }


def _appeals(
    item: dict[str, Any], forms: CitationForms, decision_date: str
) -> list[dict[str, Any]]:
    """The appeal rulings among the candidates of one search response."""
    if item.get("error"):
        logger.warning(
            "Subsequent-history search failed: %s",
            describe_error(item["error"]),
        )
        return []
    rulings = []
    for hit in (item.get("hits") or {}).get("hits") or []:
        meta = hit_metadata(hit)
        text = _text((hit.get("_source") or {}).get("document_text"))
        if meta is None or not text:
            continue
        ruling = appeal_ruling(text, forms.phrases, decision_date)
        if ruling is not None:
            rulings.append(
                {
                    **meta,
                    "outcome": ruling.outcome.value,
                    "passage": ruling.passage,
                }
            )
    return rulings


def _published(hit: dict[str, Any]) -> dict[str, Any] | None:
    meta = hit_metadata(hit)
    if meta is None:
        return None
    return {
        key: meta[key]
        for key in ("source", "record_key", "citation", "decision_date")
    }


def run_msearch(
    client: Any, searches: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Run ``(header, body)`` pairs in one request; one response each."""
    from elasticsearch import ApiError, TransportError

    try:
        response = client.msearch(searches=searches)
    except (ApiError, TransportError) as exc:
        raise CaseLawUnavailable(describe_error(exc)) from exc
    items = list((response or {}).get("responses") or [])
    expected = len(searches) // 2
    items += [{"error": {"type": "missing_response"}}] * (
        expected - len(items)
    )
    return items[:expected]


@dataclass(frozen=True)
class _Citing:
    """A decision, how it is cited, and the query for its citing ones."""

    meta: dict[str, Any]
    forms: CitationForms
    query: dict[str, Any]
    published_body: dict[str, Any] | None

    def appeal_body(self) -> dict[str, Any] | None:
        date = self.meta["decision_date"]
        if self.meta["source"] in NO_APPEAL_SOURCES or not date:
            return None
        return appeal_candidates_body(
            self.forms.phrases,
            nouns=APPEAL_NOUNS,
            prepositions=APPEAL_PREPOSITIONS,
            query=self.query,
            decision_date=date,
            source_fields=HIT_SOURCE_FIELDS,
            size=MAX_APPEALS,
        )


def _citing(
    client: Any | None, source: str, record_key: str
) -> tuple[Any, dict[str, Any], _Citing] | None:
    """The client, the cited decision and its citing query.

    ``None`` when the source or the decision is unknown; an unknown source
    is refused before any client is made.
    """
    if source_info(source) is None:
        return None
    es = client if client is not None else elasticsearch_client()
    fields = [*HIT_SOURCE_FIELDS, "application_numbers"]
    if source in LEADING_SOURCES:
        fields.extend(("dockets", "document_text"))
    document = find_document(es, source, record_key, fields)
    if document is None:
        return None
    key = _text(document.get("record_key")) or record_key
    meta = decision_metadata(source, document, key)
    forms = citation_forms(source, document)
    published_filter = None
    published_body = None
    decision_date = meta["decision_date"]
    if source in FEDERAL_COURT_SOURCES and forms.docket and decision_date:
        published_filter = published_version_filter(
            forms.docket, LEADING_SOURCES, decision_date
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
    result = {
        "source": source,
        "record_key": key,
        "citation": meta["citation"],
    }
    return es, result, _Citing(meta, forms, query, published_body)


def case_law_header() -> dict[str, Any]:
    """The ``msearch`` header of a search over every case-law index."""
    return {
        "index": ",".join(info.key for info in SOURCES),
        "ignore_unavailable": True,
        "allow_no_indices": True,
    }


def hits_total(item: dict[str, Any]) -> int:
    """The number of hits of one ``msearch`` response."""
    total = (item.get("hits") or {}).get("total") or {}
    return int(total.get("value", 0) if isinstance(total, dict) else total)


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
    found = _citing(client, source, record_key)
    if found is None:
        return None
    es, result, citing = found
    page = max(1, min(int(page), MAX_PAGE))
    offset = (page - 1) * PAGE_SIZE
    result.update(
        {
            "phrases": list(citing.forms.phrases),
            "page": page,
            "page_size": PAGE_SIZE,
            "total": 0,
            "has_more": False,
            "results": [],
            "signals": [],
            "published_as": None,
        }
    )
    if not citing.forms.phrases:
        return result

    cues = [
        cue
        for treatment in NEGATIVE_TREATMENTS
        for cue in treatment_cues(treatment)
    ]
    bodies: dict[str, dict[str, Any]] = {
        "main": cited_by_body(
            citing.query,
            source_fields=CITING_SOURCE_FIELDS,
            offset=offset,
            size=PAGE_SIZE,
        ),
        "signals": negative_treatment_body(
            citing.forms.phrases,
            cues,
            query=citing.query,
            source_fields=CITING_SOURCE_FIELDS,
            size=SIGNAL_CANDIDATES,
        ),
    }
    appeal_body = citing.appeal_body()
    if appeal_body is not None:
        bodies["appeals"] = appeal_body
    if citing.published_body is not None:
        bodies["published"] = citing.published_body
    header = case_law_header()
    items = dict(
        zip(
            bodies,
            run_msearch(
                es,
                [part for body in bodies.values() for part in (header, body)],
            ),
        )
    )

    main = items["main"]
    if main.get("error"):
        raise CaseLawUnavailable(
            "Cited-by search failed: " + describe_error(main["error"])
        )
    result["total"] = hits_total(main)
    negative = items["signals"]
    if negative.get("error"):
        logger.warning(
            "Negative-treatment search failed: %s",
            describe_error(negative["error"]),
        )
    else:
        pattern = _phrase_pattern(citing.forms.phrases)
        signals = (
            _signal(hit, pattern)
            for hit in (negative.get("hits") or {}).get("hits") or []
        )
        result["signals"] = [signal for signal in signals if signal][
            :MAX_SIGNALS
        ]
    flagged = {
        (signal["source"], signal["record_key"]): signal
        for signal in result["signals"]
    }
    appeals = {
        (ruling["source"], ruling["record_key"]): ruling
        for ruling in _appeals(
            items.get("appeals") or {},
            citing.forms,
            citing.meta["decision_date"],
        )
    }
    results = []
    for hit in (main.get("hits") or {}).get("hits") or []:
        decision = _citing_decision(hit)
        if decision is None:
            continue
        key = (decision["source"], decision["record_key"])
        signal = flagged.get(key)
        if signal is not None:
            decision["treatment"] = signal["treatment"]
            decision["passages"] = [
                *signal["passages"],
                *decision["passages"],
            ]
        ruling = appeals.get(key)
        if ruling is not None:
            decision["appeal"] = {
                "outcome": ruling["outcome"],
                "passage": ruling["passage"],
            }
        results.append(decision)
    result["results"] = results
    result["has_more"] = offset + PAGE_SIZE < min(
        result["total"], MAX_CITING_WINDOW
    )
    published = items.get("published") or {}
    if not published.get("error"):
        hits = (published.get("hits") or {}).get("hits") or []
        if hits:
            result["published_as"] = _published(hits[0])
    return result


def decision_history(
    source: str, record_key: str, *, client: Any | None = None
) -> dict[str, Any] | None:
    """A decision's subsequent history and the number of decisions citing it.

    Cheap enough for every opening of the decision viewer: a count and one
    search for appeal rulings, in one ``msearch``.

    Parameters
    ----------
    source, record_key
        The decision.
    client
        Elasticsearch client; the shared one by default.

    Returns
    -------
    dict | None
        The "History object" of docs/legal-research.md, or ``None`` when the
        source is unknown or the decision does not exist.

    Raises
    ------
    CaseLawUnavailable
        When Elasticsearch cannot be reached or the count fails.
    """
    found = _citing(client, source, record_key)
    if found is None:
        return None
    es, result, citing = found
    result.update({"subsequent_history": [], "cited_by_total": 0})
    if not citing.forms.phrases:
        return result
    bodies = [cited_by_count_body(citing.query)]
    appeal_body = citing.appeal_body()
    if appeal_body is not None:
        bodies.append(appeal_body)
    header = case_law_header()
    count, *appeals = run_msearch(
        es, [part for body in bodies for part in (header, body)]
    )
    if count.get("error"):
        raise CaseLawUnavailable(
            "Cited-by count failed: " + describe_error(count["error"])
        )
    result["cited_by_total"] = hits_total(count)
    if appeals:
        result["subsequent_history"] = _appeals(
            appeals[0], citing.forms, citing.meta["decision_date"]
        )
    return result
