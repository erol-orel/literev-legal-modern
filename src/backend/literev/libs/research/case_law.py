"""Case-law search over the per-source Elasticsearch indexes.

``ElasticsearchCaseLawSearch`` implements
``lr_contracts.research.CaseLawSearchPort`` for the research engine, and
``fetch_decision`` serves the decision viewer
(``GET /api/project/decisions/<source>/<record_key>/``). Both read the indexes
named after the source keys of ``literev.libs.sources``; every importer
indexes a decision under its ``record_key`` as the document ``_id``.

Five properties matter for the engine:

- **Every court level is represented.** One sub-search per level (federal,
  cantonal, international) runs in a single ``msearch`` and the results are
  interleaved by rank, so a large federal index cannot crowd the cantonal
  courts out of the candidates. A missing index is skipped
  (``ignore_unavailable``). The practice levels (administrative authorities,
  private tribunals) have their own sub-searches; their decisions come after
  the court decisions, never in their place.
- **Indexes are scored on the same scale.** A sub-search spans several
  indexes (``atf`` and ``bundesgericht`` for the federal level) whose term
  statistics differ widely: in a small index of leading decisions on one
  subject, the words of the query are common and score low, so its
  decisions would rank below those of a larger index. Each sub-search runs
  as ``dfs_query_then_fetch`` so BM25 uses term statistics gathered across
  all the indexes it searches, with a ``preference`` derived from the query
  (:func:`search_preference`): a query is served by the same shard copies
  on every run, so it ranks its decisions the same way each time.
- **An outage is never "no case law".** Sub-searches rejected for load
  (HTTP 429, or on some shards only) are retried; when every sub-search
  fails, ``search`` raises
  :class:`CaseLawUnavailable`. A partial failure (one level failing, or
  failed shards) keeps the healthy results and is recorded in
  ``ElasticsearchCaseLawSearch.warnings_in``, which the runner adds to the
  memo's ``verification.warnings`` in the memo's language.
- **Language is a preference, not a hard filter.** Upstream language tags are
  unreliable (thousands of French Geneva decisions are tagged ``lt`` or
  ``sl``, some courts have no tag at all). Documents in a requested language
  get a score boost; only documents tagged with a *different known* language
  are excluded, so untagged and mis-tagged decisions stay searchable.
- **Swiss and leading ECtHR cases first.** The international sub-search
  multiplies the score of a case against Switzerland, a Grand Chamber or key
  case and a level 1 case (:data:`AUTHORITY_FACTORS`), so an ordinary
  judgment against another State only outranks them on a clearly better
  match; a ranking signal, not a filter.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
import html
import logging
import math
import re
import threading
import time

from typing import Any, Callable, Hashable, Iterable, Sequence, TypeVar

from django.conf import settings
from django.core.cache import cache
from django.utils.html import strip_tags

from literev.libs.reranking import rerank_scores
from literev.libs.research.decision_links import decision_links, hit_source
from literev.libs.research.es_client import elasticsearch_client
from literev.libs.sources import SOURCES, SourceInfo, source_info
from lr_contracts.research import (
    COURT_LEVELS,
    PRACTICE_LEVELS,
    PRACTICE_SHARE,
    CaseLawHit,
    CaseLawHits,
    CourtLevel,
    SearchReport,
)
from lr_legal import decision_outcome, outcome_from_label
from lr_legal.structure import DecisionParts, split_decision
from lr_research.citations import find_decision_citations
from lr_research.i18n import t

logger = logging.getLogger(__name__)

# Field boosts: the short descriptive fields say what a decision is about,
# the full text says everything else.
SEARCH_FIELDS: tuple[str, ...] = (
    "title^3",
    "descriptors^2.5",
    "summary^2",
    "document_text",
)
# The citation and docket number let the engine look a cited decision up by
# its reference ("ATF 149 IV 289"). They only count when the reference
# matches as a whole (one token may differ: ATF / BGE / DTF), never on a
# single number: keyword queries start with an article number ("429 CPP …")
# and docket numbers are full of such numbers ("CAPE … 2019/429").
CITATION_FIELDS: tuple[str, ...] = ("citation^4", "decision_type^3")
CITATION_MINIMUM_SHOULD_MATCH = "-1"
# Where a decision's reference is kept whole (:func:`exact_reference`), and
# its score there, above any score of words.
REFERENCE_FIELDS: tuple[str, ...] = (
    "citation.keyword",
    "decision_type.keyword",
)
EXACT_REFERENCE_BOOST = 1000.0
# A search asking for most terms (the planner's Swiss keyword queries: an
# article and a few terms of art) must match three quarters of them, so a
# decision matching only "429" and a common word no longer ranks with one
# matching the point at issue. Measured with scripts/replay_retrieval.py on
# four plans (docs/rag-evaluation.md): more relevant decisions read on all
# four, though not every one ranks higher; 60 % did no better. The ECHR
# queries were not measured and match on any term.
KEYWORD_MINIMUM_SHOULD_MATCH = "75%"
# A query of more than LONG_QUERY_TERMS words that opens with an article
# and act ("429 CPP", query_anchor) also lets in decisions matching
# LONG_QUERY_MINIMUM_SHOULD_MATCH of its words and holding both the article
# and the act; those matching KEYWORD_MINIMUM_SHOULD_MATCH are still found
# without them. The two matches are summed: the strict one weighs
# STRICT_BOOST (2) times its score S, the looser one S, so a decision
# matching 75 % scores 3S with the article and act and 2S without them
# (about 1.5 times more), one matching 60 % with them S. It is a weighting,
# not an order: a short decision matching 60 % can outscore a long one
# matching 75 %. A long query without an article and act is matched as a
# shorter one (75 %): the article is what makes 60 % precise, stop words
# counting among the words (3 of 6 words could be « de », « la » and one
# term). On the server, 4 of 41 gold decisions held only 4 of 7 or 5 of 8
# words of every query meant for them. A first form, which also required
# the article and act of the decisions matching 75 %, read 17 gold
# decisions against 16 there (within the 1 or 2 of noise between runs) and
# lowered the MRR on the local G1 plan (0.21 to 0.12): this form needs
# repeated measurement. None turns it off.
LONG_QUERY_TERMS: int | None = 5
LONG_QUERY_MINIMUM_SHOULD_MATCH = "60%"
STRICT_BOOST = 2.0
# An article number and an act abbreviation opening a query: "429 CPP",
# "8a LTr", "337 OR".
_ANCHOR = re.compile(r"^\s*(\d{1,4}[a-z]?)\s+([A-Z][A-Za-z]{1,9})(?=\s|$)")
_QUERY_WORD = re.compile(r"\w+")
# Languages the importers tag reliably. A document tagged with one of these
# that the caller did not ask for is excluded; any other tag (or none) is
# treated as unknown and kept.
KNOWN_LANGUAGES: tuple[str, ...] = ("de", "fr", "it", "en")
LANGUAGE_BOOST = 2.0
LEVEL_ORDER: tuple[CourtLevel, ...] = (*COURT_LEVELS, *PRACTICE_LEVELS)
# BM25 with term statistics gathered across every index of a sub-search.
SEARCH_TYPE = "dfs_query_then_fetch"
# Citation keys of the federal courts' decisions (lr_research.citations): a
# query that is one of them searches the federal courts only.
FEDERAL_CITATIONS = ("atf:", "docket:")

PASSAGE_CHARS = 500
PASSAGES_PER_HIT = 3
# Highlighting stops after this many characters of a decision instead of
# erroring on very long texts (index.highlight.max_analyzed_offset).
MAX_HIGHLIGHT_OFFSET = 500_000
MAX_SIZE = 100
# Sub-searches rejected for load, whole or on some shards, are retried this
# many times, after 1, 2 and 4 seconds: in research 53 a force merge and
# parallel replays made the cluster reject 902 searches within two minutes,
# and one cantonal search lost 90 of its 93 shards.
MSEARCH_RETRIES = 3
MSEARCH_BACKOFF_S = 1.0
REJECTION_ERRORS = frozenset(
    {"es_rejected_execution_exception", "circuit_breaking_exception"}
)
MAX_RERANK_POOL = 100
TITLE_FALLBACK_CHARS = 200
# The research searches find only decisions with a text to read
# (``document_text``, or the ``document`` markup :meth:`fetch_text` falls
# back to): 5,502 Geneva decisions have neither, and a chosen one wasted a
# reading slot (audit S5). False lets them be found again (replay: --set
# literev.libs.research.case_law:REQUIRE_TEXT=false).
REQUIRE_TEXT = True
TEXT_FILTER: dict[str, Any] = {
    "bool": {
        "should": [
            {"exists": {"field": "document_text"}},
            {"exists": {"field": "document"}},
        ],
        "minimum_should_match": 1,
    }
}
# The international level holds the ECtHR's cases against Switzerland and its
# leading case law against every State (docs/echr-integration.md). For the
# same text match, a case against Switzerland ranks first, then Grand Chamber
# judgments and key cases, then level 1 cases, then an ordinary judgment
# against another State: a hit's score is multiplied by the largest factor
# whose field holds one of the values, or by 1 when none does (an index
# without these fields is unaffected). ``respondents`` is matched on its
# ``.keyword`` sub-field (dynamic mapping).
AUTHORITY_FACTORS: tuple[tuple[str, tuple[Any, ...], float], ...] = (
    ("respondents", ("CHE",), 2.0),
    ("grand_chamber", (True,), 1.5),
    ("importance", (1,), 1.5),
    ("importance", (2,), 1.25),
)
_KEYWORD_SUBFIELD = frozenset({"respondents"})
# An Elasticsearch error type such as ``parsing_exception``; anything else in
# an error's message (a reason, a raw response body) is not reported.
_ERROR_TYPE = re.compile(r"[a-z][a-z0-9_.]{0,79}")

# Metadata returned with each hit; the full text is fetched separately.
HIT_SOURCE_FIELDS: list[str] = [
    "record_key",
    "court",
    "canton",
    "level",
    "citation",
    "url",
    "title",
    "decision_date",
    "decision_type",
    "language",
    "summary",
    "descriptors",
    "collector_name",
    "dockets",
    "truncated",
]
# Attribution and provenance the decision viewer must display: the ECHR
# documents carry the Court's credit ("© ECHR-CEDH", or a translator's credit
# for an unofficial translation) and whether the text is OCR of a scan.
ATTRIBUTION_FIELDS: list[str] = ["credit", "ocr", "unofficial_translation"]
# What the outcome badge is read from: the text's operative part, else the
# court's own result label (the Geneva chambers' « résultat »).
OUTCOME_SOURCE_FIELDS: list[str] = ["document_text", "result"]
DECISION_SOURCE_FIELDS: list[str] = [
    *HIT_SOURCE_FIELDS,
    *ATTRIBUTION_FIELDS,
    *OUTCOME_SOURCE_FIELDS,
    "document",
]
_TRUE_STRINGS = frozenset({"true", "1", "yes"})
# What names one msearch sub-search: a court level, or a text and a level.
Key = TypeVar("Key", bound=Hashable)

_WHITESPACE = re.compile(r"\s+")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")


class CaseLawUnavailable(RuntimeError):
    """Elasticsearch could not be reached or refused the request."""


def _status_of(error: Any) -> int:
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(getattr(error, "meta", None), "status", None)
    try:
        return int(status) if status is not None else 0
    except (TypeError, ValueError):
        return 0


def describe_error(error: Any) -> str:
    """Type and HTTP status of an Elasticsearch error, without its reason.

    The reason ES gives can quote the query, which is built from the user's
    question (docs/legal-research.md, "Confidentiality"), so it is never
    logged or put in an exception message.

    Parameters
    ----------
    error
        A client exception, or the ``error`` object of an msearch item.

    Returns
    -------
    str
        For example ``"BadRequestError (HTTP 400, parsing_exception)"``.
    """
    if isinstance(error, dict):
        kind = error.get("type")
        if isinstance(kind, str) and _ERROR_TYPE.fullmatch(kind):
            return kind
        return "unknown_error"
    status = _status_of(error)
    details = [f"HTTP {status}"] if status else []
    kind = getattr(error, "error", None)
    if isinstance(kind, str) and _ERROR_TYPE.fullmatch(kind):
        details.append(kind)
    name = type(error).__name__
    return f"{name} ({', '.join(details)})" if details else name


def _is_rejection(item: dict[str, Any]) -> bool:
    """Whether an msearch item failed, whole or on some shards, because the
    cluster was overloaded."""
    error = item.get("error")
    if error:
        error_type = error.get("type") if isinstance(error, dict) else ""
        return item.get("status") == 429 or error_type in REJECTION_ERRORS
    if item.get("timed_out"):
        return True
    shards = item.get("_shards") or {}
    if not int(shards.get("failed") or 0):
        return False
    return any(
        isinstance(failure, dict)
        and isinstance(failure.get("reason"), dict)
        and failure["reason"].get("type") in REJECTION_ERRORS
        for failure in shards.get("failures") or []
    )


def msearch_with_retries(
    client: Any,
    plan: list[tuple[Key, dict[str, Any], dict[str, Any]]],
    *,
    sleep: Callable[[float], None] = time.sleep,
    retried: dict[Key, int] | None = None,
) -> dict[Key, dict[str, Any]]:
    """Run one ``msearch`` sub-search per ``(key, header, body)``.

    Sub-searches the cluster rejected for load (HTTP 429, for example
    ``es_rejected_execution_exception``), on every shard or only some, or
    that timed out, are retried with backoff; the last attempt's answer is
    kept, partial or not. A sub-search with no response is reported as an
    error.

    Parameters
    ----------
    client
        The Elasticsearch client.
    plan
        The sub-searches, each under a distinct key.
    sleep
        Sleep function used between retries, injectable for tests.
    retried
        When given, counts per key the times its sub-search was sent again.

    Returns
    -------
    dict
        Each key's response item (``hits``, or ``error``).

    Raises
    ------
    CaseLawUnavailable
        When Elasticsearch cannot be reached or refuses the whole request.
    """
    from elasticsearch import ApiError, TransportError

    results: dict[Key, dict[str, Any]] = {}
    pending = list(plan)
    for attempt in range(MSEARCH_RETRIES + 1):
        last_attempt = attempt == MSEARCH_RETRIES
        searches = [
            part for _, header, body in pending for part in (header, body)
        ]
        try:
            response = client.msearch(searches=searches)
        except ApiError as exc:
            if _status_of(exc) == 429 and not last_attempt:
                _count_retries(retried, pending)
                sleep(MSEARCH_BACKOFF_S * 2**attempt)
                continue
            raise CaseLawUnavailable(describe_error(exc)) from exc
        except TransportError as exc:
            raise CaseLawUnavailable(describe_error(exc)) from exc
        items = list(response.get("responses") or [])
        retry: list[tuple[Key, dict[str, Any], dict[str, Any]]] = []
        for index, search in enumerate(pending):
            item = (
                items[index]
                if index < len(items)
                else {"error": {"type": "missing_response"}}
            )
            if _is_rejection(item) and not last_attempt:
                retry.append(search)
            else:
                results[search[0]] = item
        if not retry:
            break
        _count_retries(retried, retry)
        pending = retry
        sleep(MSEARCH_BACKOFF_S * 2**attempt)
    return {key: results[key] for key, _header, _body in plan}


def _count_retries(
    retried: dict[Key, int] | None,
    searches: list[tuple[Key, dict[str, Any], dict[str, Any]]],
) -> None:
    if retried is None:
        return
    for key, _header, _body in searches:
        retried[key] = retried.get(key, 0) + 1


def resolve_sources(sources: Sequence[str] | None) -> list[SourceInfo]:
    """Return the registry entries to search, in registry order.

    ``None`` means every registered source. Unknown keys are skipped with a
    warning, so a stale source name never fails a search.
    """
    if sources is None:
        return list(SOURCES)
    wanted = {str(key).strip() for key in sources}
    unknown = sorted(key for key in wanted if source_info(key) is None)
    if unknown:
        logger.warning("Ignoring unregistered case-law sources: %s", unknown)
    return [source for source in SOURCES if source.key in wanted]


def normalize_languages(languages: Iterable[str]) -> list[str]:
    """Lower-case, strip and de-duplicate language codes, keeping order."""
    result: list[str] = []
    for language in languages:
        code = str(language).strip().lower()
        if code and code not in result:
            result.append(code)
    return result


def language_clauses(
    languages: Sequence[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return the ``(filter, should)`` clauses for a language preference.

    The filter keeps documents in a requested language **and** documents
    whose language is missing or not one of ``KNOWN_LANGUAGES`` (unreliable
    upstream tags); the should clause boosts the requested languages so they
    rank first. No languages means no constraint.
    """
    wanted = normalize_languages(languages)
    if not wanted:
        return [], []
    language_filter = {
        "bool": {
            "should": [
                {"terms": {"language": wanted}},
                {
                    "bool": {
                        "must_not": [
                            {"terms": {"language": list(KNOWN_LANGUAGES)}}
                        ]
                    }
                },
            ],
            "minimum_should_match": 1,
        }
    }
    boost = {"terms": {"language": wanted, "boost": LANGUAGE_BOOST}}
    return [language_filter], [boost]


def query_words(query: str) -> list[str]:
    """The words of ``query`` counted for ``minimum_should_match``.

    The analyser keeps stop words and drops elided articles (``l'``,
    ``d'``): one-letter words other than digits are left out.
    """
    return [
        word
        for word in _QUERY_WORD.findall(query)
        if len(word) > 1 or word.isdigit()
    ]


def _is_long(query: str) -> bool:
    """Whether ``query`` has more than ``LONG_QUERY_TERMS`` words (never
    while ``LONG_QUERY_TERMS`` is ``None``)."""
    return (
        LONG_QUERY_TERMS is not None
        and len(query_words(query)) > LONG_QUERY_TERMS
    )


def most_terms(query: str) -> str:
    """The share of its words a decision holding the query's article and
    act must match when the search asks for most terms:
    ``LONG_QUERY_MINIMUM_SHOULD_MATCH`` for a query of more than
    ``LONG_QUERY_TERMS`` words opening with them (:func:`query_anchor`),
    else ``KEYWORD_MINIMUM_SHOULD_MATCH``, the share any decision must
    match."""
    if query_anchor(query):
        return LONG_QUERY_MINIMUM_SHOULD_MATCH
    return KEYWORD_MINIMUM_SHOULD_MATCH


def query_anchor(query: str) -> str:
    """The article and act opening a long query (``"429 CPP"``), or ``""``.

    Only beyond ``LONG_QUERY_TERMS`` words, and only an act abbreviation
    with two capitals at least (``CPP``, ``StPO``, ``SchKG``), not a noun.
    """
    if not _is_long(query):
        return ""
    match = _ANCHOR.match(query)
    if match is None or sum(c.isupper() for c in match.group(2)) < 2:
        return ""
    return f"{match.group(1)} {match.group(2)}"


def reference_key(query: str) -> str:
    """The key of the decision ``query`` cites when it is one citation and
    nothing else (``"ATF 143 IV 339"``, ``"6B_478/2016"``: a lookup by
    reference), else ``""``."""
    citations = find_decision_citations(query)
    if len(citations) != 1:
        return ""
    citation = citations[0]
    if query[: citation.start].strip() or query[citation.stop :].strip():
        return ""
    return citation.key


def search_preference(query: str) -> str:
    """The ``preference`` of the sub-searches of ``query``: the same query
    is served by the same shard copies, whose scores can differ slightly
    (deleted documents still counted), so it ranks the same on every run."""
    digest = hashlib.sha256(query.encode("utf-8")).hexdigest()
    return f"lr-{digest[:16]}"


def exact_reference(query: str) -> dict[str, Any]:
    """The clause that puts first the decision whose reference ``query`` is.

    « AARP/296/2013 » is read as three words, which other courts' numbers
    share (« E-296/2013 »): the word match ranked those above the decision
    itself for 55 of the Geneva decisions read by 43 stored research, whose
    reference is their ``decision_type`` alone.
    """
    reference = " ".join(query.split())
    return {
        "constant_score": {
            "filter": {
                "bool": {
                    "should": [
                        {"term": {field: reference}}
                        for field in REFERENCE_FIELDS
                    ],
                    "minimum_should_match": 1,
                }
            },
            "boost": EXACT_REFERENCE_BOOST,
        }
    }


def build_search_body(
    query: str,
    *,
    languages: Sequence[str] = (),
    size: int = 20,
    require_most_terms: bool = False,
) -> dict[str, Any]:
    """Build the Elasticsearch body for one case-law sub-search.

    A ``multi_match`` over title / descriptors / summary / full text (that
    must match ``KEYWORD_MINIMUM_SHOULD_MATCH`` of the query's terms when
    ``require_most_terms``; for a long query opening with an article and
    act, :func:`query_anchor`, either those or :func:`most_terms` of them
    with the article and act, the two scores summed and the first weighted
    ``STRICT_BOOST``), or a match of the whole
    query on the citation or docket number (a lookup by reference; the
    decision bearing exactly that reference first, :func:`exact_reference`), the
    language preference from :func:`language_clauses`, and plain-text
    highlight fragments of ``document_text`` (the ``passages`` of each hit).
    A hit whose full text did not match, or matched only beyond the
    highlighting limit, has no passages: the engine then reads the text
    itself rather than being handed the opening of the decision. With
    ``REQUIRE_TEXT``, a filter (no score) keeps only the decisions with a
    text to read (:data:`TEXT_FILTER`), after the language filter.
    """
    filters, should = language_clauses(languages)
    if REQUIRE_TEXT:
        filters = [*filters, TEXT_FILTER]
    text_match: dict[str, Any] = {
        "query": query,
        "fields": list(SEARCH_FIELDS),
        "type": "best_fields",
        "tie_breaker": 0.3,
    }
    text_clause: dict[str, Any] = {"multi_match": text_match}
    if require_most_terms:
        text_match["minimum_should_match"] = KEYWORD_MINIMUM_SHOULD_MATCH
        share = most_terms(query)
        if share != KEYWORD_MINIMUM_SHOULD_MATCH:
            # Either the strict match, or the looser one with the article
            # and act. The scores add up: a decision matching 75 % scores
            # STRICT_BOOST times S, plus S when it holds the article and
            # act too; one matching 60 % with them S.
            looser: dict[str, Any] = {
                "bool": {
                    "must": [
                        {
                            "multi_match": {
                                **text_match,
                                "minimum_should_match": share,
                            }
                        }
                    ],
                    "filter": [
                        {
                            "multi_match": {
                                "query": query_anchor(query),
                                "fields": [
                                    name.split("^")[0]
                                    for name in SEARCH_FIELDS
                                ],
                                "type": "cross_fields",
                                "operator": "and",
                            }
                        }
                    ],
                }
            }
            text_clause = {
                "bool": {
                    "should": [
                        {"multi_match": {**text_match, "boost": STRICT_BOOST}},
                        looser,
                    ],
                    "minimum_should_match": 1,
                }
            }
    bool_query: dict[str, Any] = {
        "must": [
            {
                "bool": {
                    "should": [
                        text_clause,
                        {
                            "multi_match": {
                                "query": query,
                                "fields": list(CITATION_FIELDS),
                                "type": "best_fields",
                                "minimum_should_match": (
                                    CITATION_MINIMUM_SHOULD_MATCH
                                ),
                            }
                        },
                        exact_reference(query),
                    ],
                    "minimum_should_match": 1,
                }
            }
        ]
    }
    if filters:
        bool_query["filter"] = filters
    if should:
        bool_query["should"] = should
    return {
        "size": size,
        "query": {"bool": bool_query},
        "_source": HIT_SOURCE_FIELDS,
        "highlight": {
            "pre_tags": [""],
            "post_tags": [""],
            "max_analyzed_offset": MAX_HIGHLIGHT_OFFSET,
            "fields": {
                "document_text": {
                    "fragment_size": PASSAGE_CHARS,
                    "number_of_fragments": PASSAGES_PER_HIT,
                    "order": "score",
                }
            },
        },
    }


def authority_ranked(body: dict[str, Any]) -> dict[str, Any]:
    """Return ``body`` with its query scored by :data:`AUTHORITY_FACTORS`.

    The query becomes a ``function_score`` (``score_mode: max``,
    ``boost_mode: multiply``), so a document matching no factor keeps its
    score, and the factor fields are returned for :func:`authority_factor`.
    """
    functions = [
        {
            "filter": {
                "terms": {
                    (
                        f"{field}.keyword"
                        if field in _KEYWORD_SUBFIELD
                        else field
                    ): list(values)
                }
            },
            "weight": weight,
        }
        for field, values, weight in AUTHORITY_FACTORS
    ]
    fields = [field for field, _values, _weight in AUTHORITY_FACTORS]
    return {
        **body,
        "query": {
            "function_score": {
                "query": body["query"],
                "functions": functions,
                "score_mode": "max",
                "boost_mode": "multiply",
            }
        },
        "_source": list(dict.fromkeys([*body["_source"], *fields])),
    }


def authority_factor(document: dict[str, Any]) -> float:
    """The factor :func:`authority_ranked` gives ``document`` (``_source``).

    Applied to reranked scores, which replace Elasticsearch's.
    """
    factor = 1.0
    for field, values, weight in AUTHORITY_FACTORS:
        held = document.get(field)
        if any(
            value in values
            for value in (held if isinstance(held, list) else [held])
        ):
            factor = max(factor, weight)
    return factor


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return " ".join(_text(item) for item in value).strip()
    return str(value).strip()


def _clean(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _decision_date(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    match = _ISO_DATE.match(text)
    return match.group(0) if match else text


def _flag(value: Any) -> bool:
    """A boolean index field, whether stored as a bool, a number or text."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return _text(value).lower() in _TRUE_STRINGS


def decision_attribution(document: dict[str, Any]) -> dict[str, Any]:
    """The credit and provenance flags of a decision, with safe defaults.

    Returns
    -------
    dict
        ``credit`` (``""`` when the source requires none), ``ocr`` (the text
        is OCR of a scanned document) and ``unofficial_translation``.
    """
    return {
        "credit": _text(document.get("credit")),
        "ocr": _flag(document.get("ocr")),
        "unofficial_translation": _flag(
            document.get("unofficial_translation")
        ),
    }


#: Seconds the courts of a source's collections are kept.
COLLECTION_COURTS_TTL_S = 24 * 3600


def collection_courts(source_key: str) -> dict[str, str]:
    """The court of each collection of a source, read from its decisions.

    A source can hold several chambers (the Geneva export puts the Chambre
    civile, the Chambre des prud'hommes, the Chambre des baux et loyers…
    in ``chambre_civile``), each decision naming its collection
    (``collector_name``: ``acjc``, ``caph``, ``cabl``). The decisions the
    court's official publication described carry their court
    (« Cour de justice, Chambre des prud'hommes »): a collection whose
    decisions name one court only is that court's, for its decisions that
    name none. Cached a day; ``{}`` when Elasticsearch cannot tell.
    """
    key = f"literev:collection-courts:{source_key}"
    cached = cache.get(key)
    if isinstance(cached, dict):
        return cached
    courts: dict[str, str] = {}
    try:
        response = elasticsearch_client().search(
            index=source_key,
            size=0,
            query={"exists": {"field": "court"}},
            aggs={
                "collections": {
                    "terms": {"field": "collector_name.keyword", "size": 100},
                    "aggs": {
                        "courts": {
                            "terms": {"field": "court.keyword", "size": 2}
                        }
                    },
                }
            },
        )
    except Exception:
        logger.warning("collection courts of %s unavailable", source_key)
        return courts
    buckets = (
        (response.get("aggregations") or {})
        .get("collections", {})
        .get("buckets", [])
    )
    for bucket in buckets:
        named = bucket.get("courts", {}).get("buckets", [])
        if len(named) == 1 and named[0].get("key"):
            courts[str(bucket["key"])] = str(named[0]["key"])
    cache.set(key, courts, COLLECTION_COURTS_TTL_S)
    return courts


def decision_court(
    source_key: str, document: dict[str, Any], info: SourceInfo | None
) -> str:
    """The court of a decision: its own, else its collection's
    (:func:`collection_courts`), else the source's label."""
    court = _text(document.get("court"))
    if court:
        return court
    collection = _text(document.get("collector_name"))
    if collection:
        court = collection_courts(source_key).get(collection, "")
    return court or (info.label if info else "")


def decision_metadata(
    source_key: str, document: dict[str, Any], record_key: str
) -> dict[str, Any]:
    """Display metadata of a decision, with registry fallbacks.

    ``court``, ``level`` and ``canton`` come from the document's optional
    fields when the importer set them, else from the source registry;
    ``citation`` falls back to the decision number (``decision_type``) and
    then to the ``record_key``; ``title`` falls back to the descriptors.
    """
    info = source_info(source_key)
    level = _text(document.get("level"))
    if level not in LEVEL_ORDER:
        level = info.level if info else "cantonal"
    if "canton" in document and document.get("canton") is not None:
        canton = _text(document.get("canton"))
    else:
        canton = info.canton if info else ""
    title = (
        _text(document.get("title"))
        or _clean(_text(document.get("descriptors")))[:TITLE_FALLBACK_CHARS]
    )
    return {
        "source": source_key,
        "record_key": record_key,
        "court": decision_court(source_key, document, info),
        "level": level,
        "canton": canton,
        "citation": _text(document.get("citation"))
        or _text(document.get("decision_type"))
        or record_key,
        "decision_date": _decision_date(document.get("decision_date")),
        "language": _text(document.get("language")).lower(),
        "title": title,
        "url": _text(document.get("url")),
    }


def hit_to_case_law(hit: dict[str, Any]) -> CaseLawHit | None:
    """Map one Elasticsearch hit to a ``CaseLawHit`` (``None`` if unusable)."""
    document = hit.get("_source") or {}
    record_key = _text(document.get("record_key")) or _text(hit.get("_id"))
    if not record_key:
        return None
    source_key = hit_source(hit, document) or _text(hit.get("_index"))
    meta = decision_metadata(source_key, document, record_key)
    fragments = (hit.get("highlight") or {}).get("document_text") or []
    passages = tuple(
        passage for passage in (_clean(_text(f)) for f in fragments) if passage
    )
    dockets = document.get("dockets") or []
    # The ECtHR's respondent States and importance: returned by the
    # international sub-search (:func:`authority_ranked`).
    respondents = document.get("respondents") or []
    aliases = tuple(
        alias
        for alias in (
            _text(d)
            for d in (dockets if isinstance(dockets, list) else [dockets])
        )
        if alias and alias != meta["citation"]
    )
    return CaseLawHit(
        source=meta["source"],
        record_key=record_key,
        court=meta["court"],
        level=meta["level"],
        citation=meta["citation"],
        decision_date=meta["decision_date"],
        language=meta["language"],
        title=meta["title"],
        summary=_text(document.get("summary")),
        url=meta["url"],
        score=float(hit.get("_score") or 0.0),
        passages=passages,
        canton=meta["canton"],
        aliases=aliases,
        truncated=_flag(document.get("truncated")),
        respondents=tuple(
            _text(code).upper()
            for code in (
                respondents if isinstance(respondents, list) else [respondents]
            )
            if _text(code)
        ),
        key_case=_text(document.get("importance")) == "1",
    )


def _rerank_text(hit: CaseLawHit) -> str:
    parts = [hit.title, hit.summary, *hit.passages]
    text = "\n".join(part for part in parts if part)
    return text[: int(getattr(settings, "RERANK_MAX_CHARS", 2000))]


def _rerank_by_level(
    query: str,
    groups: dict[str, list[CaseLawHit]],
    factors: dict[tuple[str, str], float],
) -> dict[str, list[CaseLawHit]]:
    """Reorder each level's hits by cross-encoder relevance, failing open.

    One reranker call scores every candidate; each level is then sorted on
    its own so the per-level interleaving keeps its balance. Any reranker
    failure keeps the BM25 order. Reranked hits carry the reranker score,
    multiplied by their ``factors`` entry (:func:`authority_factor`, keyed
    by source and record key; 1 when absent).
    """
    flat = [hit for level in LEVEL_ORDER for hit in groups.get(level, [])]
    if len(flat) < 2:
        return groups
    scores = rerank_scores(query, [_rerank_text(hit) for hit in flat])
    if scores is None or len(scores) != len(flat):
        return groups
    reranked: dict[str, list[CaseLawHit]] = {}
    position = 0
    for level in LEVEL_ORDER:
        hits = groups.get(level, [])
        scored = [
            dataclasses.replace(
                hit,
                score=float(scores[position + i])
                * factors.get((hit.source, hit.record_key), 1.0),
            )
            for i, hit in enumerate(hits)
        ]
        position += len(hits)
        reranked[level] = sorted(scored, key=lambda h: h.score, reverse=True)
    return reranked


def interleave_levels(
    groups: dict[str, list[CaseLawHit]], size: int
) -> list[CaseLawHit]:
    """Merge per-level rankings round-robin, de-duplicated.

    Rank 1 of every court level comes before rank 2 of any, so each level
    present gets a fair share of the ``size`` court decisions. The practice
    levels (administrative authorities, private tribunals) are merged the
    same way after them, at most ``PRACTICE_SHARE`` of ``size`` (rounded
    up): practice never takes the place of a court decision.
    """
    seen: set[tuple[str, str]] = set()

    def merge(levels: tuple[CourtLevel, ...], limit: int) -> list[CaseLawHit]:
        merged: list[CaseLawHit] = []
        depth = max((len(groups.get(lvl, [])) for lvl in levels), default=0)
        for rank in range(depth):
            for level in levels:
                hits = groups.get(level, [])
                if rank >= len(hits):
                    continue
                hit = hits[rank]
                key = (hit.source, hit.record_key)
                if key in seen:
                    continue
                seen.add(key)
                merged.append(hit)
                if len(merged) >= limit:
                    return merged
        return merged

    courts = merge(COURT_LEVELS, size)
    return courts + merge(PRACTICE_LEVELS, math.ceil(size * PRACTICE_SHARE))


def find_document(
    client: Any, source: str, record_key: str, fields: list[str]
) -> dict[str, Any] | None:
    """Return a decision's ``_source`` by ``record_key``, or ``None``.

    Importers index each decision under its ``record_key`` as ``_id``; a
    term query on ``record_key`` covers indexes loaded another way. A missing
    index or document gives ``None``; connection and server errors raise
    :class:`CaseLawUnavailable`.
    """
    from elasticsearch import ApiError, NotFoundError, TransportError

    try:
        response = client.get(
            index=source, id=record_key, source_includes=fields
        )
        if response.get("found", True):
            return dict(response.get("_source") or {})
    except NotFoundError:
        pass
    except (ApiError, TransportError) as exc:
        raise CaseLawUnavailable(describe_error(exc)) from exc

    body = {
        "size": 1,
        "query": {
            "bool": {
                "should": [
                    {"term": {"record_key.keyword": record_key}},
                    {"term": {"record_key": record_key}},
                ],
                "minimum_should_match": 1,
            }
        },
        "_source": fields,
    }
    try:
        response = client.search(
            index=source,
            body=body,
            ignore_unavailable=True,
            allow_no_indices=True,
        )
    except NotFoundError:
        return None
    except (ApiError, TransportError) as exc:
        raise CaseLawUnavailable(describe_error(exc)) from exc
    hits = (response.get("hits") or {}).get("hits") or []
    if not hits:
        return None
    return dict(hits[0].get("_source") or {})


def _document_text(document: dict[str, Any]) -> str:
    text = _text(document.get("document_text"))
    if text:
        return text
    markup = _text(document.get("document"))
    return html.unescape(strip_tags(markup)).strip() if markup else ""


# split_decision takes up to ~0.3 s on the longest decisions (1.7M
# characters); a decision viewed again is not split again.
_split_cached = functools.lru_cache(maxsize=16)(split_decision)


def decision_sections(text: str | None) -> dict[str, list[int]] | None:
    """Return the ``sections`` of the decision object.

    Parameters
    ----------
    text : str or None
        The decision's full text, as served in ``text``.

    Returns
    -------
    dict[str, list[int]] or None
        ``{"facts": [start, end], "reasoning": [...], "operative": [...]}``
        with only the parts :func:`lr_legal.split_decision` found, or
        ``None`` when there is no text or no part is found. The offsets
        are code points, as every offset of the decision object
        (docs/legal-research.md, "Offsets").
    """
    if not text:
        return None
    parts = _split_cached(text)
    return parts.as_dict() if parts is not None else None


def outcome_of(
    document: dict[str, Any],
    text: str | None = None,
    *,
    split: Callable[[str], DecisionParts | None] = split_decision,
) -> dict[str, Any] | None:
    """Return the ``outcome`` of a decision: admitted, dismissed, ...

    Parameters
    ----------
    document : dict
        The decision's ``_source``, with ``document_text`` (unless ``text``
        is given) and the optional ``result`` label.
    text : str or None
        The decision's full text, when the caller already has it.
    split : callable
        How the text is split into its parts (a cached split when the
        caller splits it too).

    Returns
    -------
    dict or None
        ``{"value", "basis", "passage"}``: the outcome read from the
        operative part (``basis`` ``"operative"``, ``passage`` its words;
        ``lr_legal.decision_outcome``), else the court's own result label
        (``basis`` ``"court"``, empty ``passage``;
        ``lr_legal.outcome_from_label``) when the text has no operative
        part or none of its clauses rules on an appeal; ``None`` when
        neither says, and when the operative part rules but gives no
        single outcome (appeals ruled differently, a clause not read, an
        operative part cut off): the label is not asked then, a Geneva
        « REJETE » being only one of the appeals (ATA/337/2023).
    """
    if text is None:
        text = _text(document.get("document_text"))
    parts = split(text) if text else None
    ruling = decision_outcome(text, parts) if parts is not None else None
    if ruling is not None:
        if ruling.outcome is None:
            return None  # the rulings disagree: no label overrides them
        return {
            "value": ruling.outcome.value,
            "basis": "operative",
            "passage": ruling.passage,
        }
    label = outcome_from_label(_text(document.get("result")))
    if label is not None:
        return {"value": label.value, "basis": "court", "passage": ""}
    return None


def fetch_decision(
    source: str, record_key: str, client: Any | None = None
) -> dict[str, Any] | None:
    """Return the decision object of the REST API, or ``None`` if missing.

    Only registered sources are looked up. The shape is the "Decision
    object" of docs/legal-research.md: display metadata, the attribution
    (``credit``, ``ocr``, ``unofficial_translation``), the full ``text``,
    its ``sections`` (:func:`decision_sections`), its ``outcome``
    (:func:`outcome_of`) and the ``links`` of its citations
    (``decision_links``).

    Raises
    ------
    CaseLawUnavailable
        When Elasticsearch cannot be reached.
    """
    if source_info(source) is None:
        return None
    es = client if client is not None else elasticsearch_client()
    document = find_document(es, source, record_key, DECISION_SOURCE_FIELDS)
    if document is None:
        return None
    key = _text(document.get("record_key")) or record_key
    text = _document_text(document)
    return {
        **decision_metadata(source, document, key),
        **decision_attribution(document),
        "text": text,
        "sections": decision_sections(text),
        # decision_sections split the text already: the split is cached.
        "outcome": outcome_of(document, text, split=_split_cached),
        "links": decision_links(
            text, source=source, record_key=key, client=es
        ),
    }


class ElasticsearchCaseLawSearch:
    """``CaseLawSearchPort`` over the per-source case-law indexes.

    Safe to call from several threads: it only uses the Elasticsearch client
    (thread-safe) and a lock-protected list of warnings.

    Parameters
    ----------
    client
        An ``elasticsearch.Elasticsearch`` client (or a compatible fake).
    default_sources
        Source keys searched when a call passes ``sources=None``; ``None``
        means every registered source.
    sleep
        Sleep function used between retries, injectable for tests.
    """

    def __init__(
        self,
        client: Any,
        *,
        default_sources: Sequence[str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._default_sources = (
            tuple(default_sources) if default_sources is not None else None
        )
        self._sleep = sleep
        self._lock = threading.Lock()
        # (message key, court level) of each problem, deduplicated.
        self._problems: list[tuple[str, str]] = []

    @property
    def warnings(self) -> list[str]:
        """Problems met by the searches so far, in English (for logs and
        scripts); :meth:`warnings_in` writes them in the memo's language."""
        return self.warnings_in("en")

    def warnings_in(self, language: str) -> list[str]:
        """Problems met by the searches so far (deduplicated, in order),
        written in ``language``.

        Partial failures keep the healthy results; these messages say which
        part of the case law may be missing, for the memo's
        ``verification.warnings``.

        Parameters
        ----------
        language
            ``fr``, ``de``, ``it`` or ``en`` (anything else: French, as
            :func:`lr_research.i18n.t`).

        Returns
        -------
        list[str]
            One message per problem.
        """
        with self._lock:
            problems = list(self._problems)
        return [
            t(key, language, courts=t(f"search.courts.{level}", language))
            for key, level in problems
        ]

    def _warn(self, key: str, level: str) -> None:
        with self._lock:
            if (key, level) not in self._problems:
                self._problems.append((key, level))

    def search(
        self,
        query: str,
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
        cantons: Sequence[str] | None = None,
        require_most_terms: bool = False,
        levels: Sequence[str] | None = None,
    ) -> CaseLawHits:
        """Return up to ``size`` court decisions matching ``query``, then
        the practice decisions (see :func:`interleave_levels`).

        Runs one sub-search per level over the requested sources (only
        those of ``levels`` when given, only the cantonal courts of
        ``cantons`` when given; with
        ``require_most_terms``, a decision must contain
        ``KEYWORD_MINIMUM_SHOULD_MATCH`` of the query's terms), optionally
        reranks each level with the cross-encoder (``RERANK_ENABLED``) and
        interleaves the levels by rank. A lookup by reference
        (:func:`reference_key`) is never reranked: the cross-encoder
        reads a citation as text, and could drop the decision it names.

        The hits carry a :class:`~lr_contracts.research.SearchReport`: the
        shards that failed of those searched by the levels answered, the
        retry rounds of the most retried sub-search, and the levels whose
        sub-search failed.

        Raises
        ------
        CaseLawUnavailable
            When Elasticsearch cannot be reached or every sub-search failed.
        """
        text = (query or "").strip()
        size = max(1, min(int(size), MAX_SIZE))
        rerank = bool(getattr(settings, "RERANK_ENABLED", False)) and not (
            reference_key(text)
        )
        pool = size
        if rerank:
            top_k = int(getattr(settings, "RERANK_TOP_K", 50))
            pool = max(size, min(top_k, MAX_RERANK_POOL))
        plan = self.level_searches(
            text,
            languages=languages,
            sources=sources,
            size=pool,
            cantons=cantons,
            require_most_terms=require_most_terms,
            levels=levels,
        )
        if not plan:
            return CaseLawHits()
        retried: dict[str, int] = {}
        results = self._msearch(plan, retried)

        failed = {
            level: result["error"]
            for level, result in results.items()
            if result.get("error")
        }
        if failed and len(failed) == len(results):
            raise CaseLawUnavailable(
                "Every case-law sub-search failed: "
                + ", ".join(
                    f"{level} {describe_error(error)}"
                    for level, error in failed.items()
                )
            )
        groups: dict[str, list[CaseLawHit]] = {}
        factors: dict[tuple[str, str], float] = {}
        failed_shards = total_shards = 0
        for level, result in results.items():
            if level in failed:
                logger.warning(
                    "Case-law search failed for the %s courts (%s).",
                    level,
                    describe_error(failed[level]),
                )
                self._warn("warn.level_search_failed", level)
                continue
            shards = result.get("_shards") or {}
            failed_shards += int(shards.get("failed") or 0)
            total_shards += int(shards.get("total") or 0)
            if int(shards.get("failed") or 0) > 0:
                logger.warning(
                    "Case-law search of the %s courts was partial "
                    "(%s of %s shards failed).",
                    level,
                    shards.get("failed"),
                    shards.get("total"),
                )
                self._warn("warn.level_search_partial", level)
            groups[level] = []
            for hit in (result.get("hits") or {}).get("hits") or []:
                mapped = hit_to_case_law(hit)
                if mapped is None:
                    continue
                groups[level].append(mapped)
                if level == "international":
                    factors[(mapped.source, mapped.record_key)] = (
                        authority_factor(hit.get("_source") or {})
                    )

        if rerank:
            groups = _rerank_by_level(text, groups, factors)
        return CaseLawHits(
            interleave_levels(groups, size),
            SearchReport(
                failed_shards=failed_shards,
                total_shards=total_shards,
                retried=max(retried.values(), default=0),
                failed_levels=tuple(failed),
            ),
        )

    def level_searches(
        self,
        query: str,
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
        cantons: Sequence[str] | None = None,
        require_most_terms: bool = False,
        levels: Sequence[str] | None = None,
    ) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
        """The ``msearch`` sub-searches :meth:`search` runs for ``query``.

        ``scripts/diagnose_gold.py`` runs the same bodies to explain why a
        decision is found or not.

        Parameters
        ----------
        query
            The query text (stripped).
        languages, sources, cantons, require_most_terms, levels
            As for :meth:`search`.
        size
            Hits each sub-search returns (the reranker's pool when it is
            on).

        Returns
        -------
        list[tuple[str, dict, dict]]
            One ``(level, header, body)`` per level holding a selected
            source, in ``LEVEL_ORDER`` (the federal level alone for an ATF
            or a federal docket number, :data:`FEDERAL_CITATIONS`): the
            header names the level's indexes, asks for ``SEARCH_TYPE`` and
            gives the query's :func:`search_preference`; the international
            body is ranked by authority (:func:`authority_ranked`), and a
            practice level returns what :func:`interleave_levels` keeps of
            it, ``PRACTICE_SHARE`` of ``size``. Empty without a query or a
            source.
        """
        selected = resolve_sources(
            sources if sources is not None else self._default_sources
        )
        if levels is not None:
            selected = [
                source for source in selected if source.level in levels
            ]
        if cantons is not None:
            wanted = {str(code).strip().upper() for code in cantons}
            selected = [
                source
                for source in selected
                if source.level == "cantonal" and source.canton in wanted
            ]
        if reference_key(query).startswith(FEDERAL_CITATIONS):
            selected = [
                source for source in selected if source.level == "federal"
            ]
        if not query or not selected:
            return []
        body = build_search_body(
            query,
            languages=languages,
            size=size,
            require_most_terms=require_most_terms,
        )
        bodies = {
            "international": authority_ranked(body),
            **{
                level: {**body, "size": math.ceil(size * PRACTICE_SHARE)}
                for level in PRACTICE_LEVELS
            },
        }
        preference = search_preference(query)
        return [
            (
                level,
                {
                    "index": ",".join(
                        source.key
                        for source in selected
                        if source.level == level
                    ),
                    "ignore_unavailable": True,
                    "allow_no_indices": True,
                    "search_type": SEARCH_TYPE,
                    "preference": preference,
                },
                bodies.get(level, body),
            )
            for level in LEVEL_ORDER
            if any(source.level == level for source in selected)
        ]

    def _msearch(
        self,
        plan: list[tuple[str, dict[str, Any], dict[str, Any]]],
        retried: dict[str, int] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Run one sub-search per ``(level, header, body)``; return each
        response (:func:`msearch_with_retries`), counting the retries in
        ``retried``."""
        return msearch_with_retries(
            self._client, plan, sleep=self._sleep, retried=retried
        )

    def fetch_text(self, source: str, record_key: str) -> str:
        """Return a decision's full text, or ``""`` when it cannot be found."""
        document = find_document(
            self._client, source, record_key, ["document_text", "document"]
        )
        return _document_text(document) if document else ""
