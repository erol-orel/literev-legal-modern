from __future__ import annotations

import datetime
import logging

from typing import Any, Sequence, TypedDict

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.utils import timezone

from literev.libs.collectors import search_client
from literev.libs.openai_chat import chat_request_options
from literev.libs.parsing import process_search_query
from literev.libs.sources import SOURCES, sources_languages
from literev.libs.utils import (
    get_number_documents,
    get_number_unsupported_language_documents,
)
from literev.models import Project
from literev_core.boolean_query import BooleanQuery, convert_nl_to_boolean

SEARCH_SOURCE_OPTIONS: tuple[tuple[str, str], ...] = tuple(
    (source.key, source.label) for source in SOURCES
)
SEARCH_SOURCE_VALUES = {value for value, _label in SEARCH_SOURCE_OPTIONS}

# Sources eligible for the section-based ``CustomRagAnswersGenerator``, whose
# per-source Chroma collection carries ``section`` metadata (Majeure /
# Mineure-Faits / Mineure-Subsommation / Conclusion). The Geneva chambers
# always ship section embeddings; other sources join transparently once their
# section embeddings are built and otherwise fall back to the generic RAG
# manager (see ``literev.libs.chroma_utils.has_section_collection``).
SECTION_SOURCES = {source.key for source in SOURCES if source.section_rag}
# Sources that also publish in English, which the project pipeline discards
# (the ECHR); the preview counts those documents so clustering is not
# promised on documents that will be dropped.
ENGLISH_SOURCES = {
    source.key for source in SOURCES if source.level == "international"
}
# Visible output of the natural-language -> boolean conversion: the concepts
# and their terms in up to three languages, as JSON.
BOOLEAN_QUERY_MAX_TOKENS = 2048


class SearchPayload(TypedDict):
    project_name: str
    selected_indices: list[str]
    natural_language_query: str
    query: str
    range_begin_date: datetime.date
    range_end_date: datetime.date


class SearchPreview(TypedDict):
    project_name: str
    selected_indices: list[str]
    natural_language_query: str
    query: str
    range_begin_date: str
    range_end_date: str
    total_documents: int
    unsupported_language_documents: int
    clustering_min_documents: int
    can_cluster: bool
    can_continue: bool


class SourceOption(TypedDict):
    value: str
    label: str
    level: str
    canton: str
    languages: list[str]
    available: bool


class SourceFreshness(TypedDict):
    documents: int
    earliest_decision_date: str | None
    latest_decision_date: str | None


class SourceStatus(SourceOption):
    """A source option with its size and the dates of its oldest and newest
    decisions, ``None`` when unknown."""

    documents: int | None
    earliest_decision_date: str | None
    latest_decision_date: str | None


AVAILABILITY_CACHE_KEY = "literev:search:es-index-names"
# Seconds the index list is cached, and how long an unreachable
# Elasticsearch is remembered before it is asked again.
AVAILABILITY_TTL = 300
AVAILABILITY_FAILURE_TTL = 30
# The probe runs while a page renders: give up quickly when Elasticsearch is
# down (the failure is then cached for AVAILABILITY_FAILURE_TTL).
AVAILABILITY_TIMEOUT_S = 0.5

FRESHNESS_CACHE_KEY = "literev:search:source-freshness:v2"
# The counts change when an import runs: an hour old is fresh enough.
FRESHNESS_TTL = 3600
FRESHNESS_FAILURE_TTL = 60
# It runs while the search page loads; a slow cluster leaves the counts out
# (for FRESHNESS_FAILURE_TTL) rather than holding the page.
FRESHNESS_TIMEOUT_S = 1.0
# Dates before the federal state (1848) or in the future are typos
# upstream, left out of the oldest and newest decision dates.
FIRST_DECISION_DATE = "1848-01-01"
# Size, oldest and latest decision of one index: no hit is fetched, the
# minimum and maximum come from doc values.
FRESHNESS_BODY: dict[str, Any] = {
    "size": 0,
    "track_total_hits": True,
    "aggs": {
        "decided": {
            "filter": {
                "range": {
                    "decision_date": {
                        "gte": FIRST_DECISION_DATE,
                        "lte": "now/d",
                    }
                }
            },
            "aggs": {
                "earliest": {
                    "min": {"field": "decision_date", "format": "yyyy-MM-dd"}
                },
                "latest": {
                    "max": {"field": "decision_date", "format": "yyyy-MM-dd"}
                },
            },
        }
    },
}


def _probe_client(timeout: float) -> Any:
    """An Elasticsearch client that gives up after ``timeout`` seconds."""
    from elasticsearch import Elasticsearch

    return Elasticsearch(
        [str(getattr(settings, "ES_HOST_URL", "") or "")],
        basic_auth=(
            str(getattr(settings, "ES_USERNAME", "") or ""),
            str(getattr(settings, "ES_PASSWORD", "") or ""),
        ),
        verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
        request_timeout=timeout,
        max_retries=0,
    )


def available_index_names() -> set[str] | None:
    """Names of the Elasticsearch indexes and aliases that exist.

    Cached for :data:`AVAILABILITY_TTL` seconds. Returns ``None`` when
    Elasticsearch cannot be asked (fail-open: callers then treat every
    source as available).
    """
    cached = cache.get(AVAILABILITY_CACHE_KEY)
    if isinstance(cached, dict):
        names = cached.get("names")
        return set(names) if names is not None else None
    try:
        client = _probe_client(AVAILABILITY_TIMEOUT_S)
        response = client.indices.get_alias(index="*")
    except Exception as error:
        logging.warning("Source availability unknown: %s", error)
        cache.set(
            AVAILABILITY_CACHE_KEY, {"names": None}, AVAILABILITY_FAILURE_TTL
        )
        return None
    found: set[str] = set()
    for index, info in dict(response).items():
        found.add(index)
        found.update((info or {}).get("aliases", {}) or {})
    cache.set(
        AVAILABILITY_CACHE_KEY, {"names": sorted(found)}, AVAILABILITY_TTL
    )
    return found


def get_search_source_options(
    check_availability: bool = True,
) -> list[SourceOption]:
    """Return the supported jurisprudence source options.

    Each option carries the court ``level`` and ``canton`` so the UI can group
    the list, the ``languages`` of its decisions (the languages a generated
    boolean query must cover), and ``available``: whether the source's index
    (or alias) exists in this deployment's Elasticsearch. When Elasticsearch
    cannot be asked, or ``check_availability`` is off (pages that do not
    search), every source is reported available without asking.
    """
    existing = available_index_names() if check_availability else None
    return [
        {
            "value": source.key,
            "label": source.label,
            "level": source.level,
            "canton": source.canton,
            "languages": list(source.languages),
            "available": existing is None or source.key in existing,
        }
        for source in SOURCES
    ]


def source_freshness() -> dict[str, SourceFreshness] | None:
    """Number of decisions and oldest and latest decision dates of each
    source.

    One ``msearch`` of size-0 searches, one per registered source, cached
    for :data:`FRESHNESS_TTL` seconds. Sources without an index or without
    a decision are left out. Returns ``None`` when Elasticsearch cannot be
    asked (remembered for :data:`FRESHNESS_FAILURE_TTL` seconds).
    """
    cached = cache.get(FRESHNESS_CACHE_KEY)
    if isinstance(cached, dict):
        sources = cached.get("sources")
        return dict(sources) if sources is not None else None
    searches: list[dict[str, Any]] = []
    for source in SOURCES:
        searches.append(
            {
                "index": source.key,
                "ignore_unavailable": True,
                "allow_no_indices": True,
            }
        )
        searches.append(FRESHNESS_BODY)
    try:
        response = _probe_client(FRESHNESS_TIMEOUT_S).msearch(
            searches=searches
        )
        items = list(response["responses"])
    except Exception as error:
        logging.warning("Source freshness unknown: %s", type(error).__name__)
        cache.set(
            FRESHNESS_CACHE_KEY, {"sources": None}, FRESHNESS_FAILURE_TTL
        )
        return None
    freshness: dict[str, SourceFreshness] = {}
    for source, item in zip(SOURCES, items):
        hits = item.get("hits") or {}
        total = hits.get("total") or {}
        documents = int(total.get("value") or 0)
        if item.get("error") or not documents:
            continue
        decided = (item.get("aggregations") or {}).get("decided") or {}
        earliest = (decided.get("earliest") or {}).get("value_as_string")
        latest = (decided.get("latest") or {}).get("value_as_string")
        freshness[source.key] = {
            "documents": documents,
            "earliest_decision_date": str(earliest)[:10] if earliest else None,
            "latest_decision_date": str(latest)[:10] if latest else None,
        }
    cache.set(FRESHNESS_CACHE_KEY, {"sources": freshness}, FRESHNESS_TTL)
    return freshness


def get_source_status() -> list[SourceStatus]:
    """The source options with each source's size and freshness.

    ``documents``, ``earliest_decision_date`` and ``latest_decision_date``
    are ``None`` when unknown (Elasticsearch down, or no decision in the
    source).
    """
    freshness = source_freshness() or {}
    statuses: list[SourceStatus] = []
    for option in get_search_source_options():
        known = freshness.get(option["value"])
        statuses.append(
            {
                **option,
                "documents": known["documents"] if known else None,
                "earliest_decision_date": (
                    known["earliest_decision_date"] if known else None
                ),
                "latest_decision_date": (
                    known["latest_decision_date"] if known else None
                ),
            }
        )
    return statuses


def convert_natural_language_query(
    question: str, selected_indices: Sequence[str]
) -> BooleanQuery:
    """Draft the boolean query of ``question`` for the selected sources.

    The model names the question's legal concepts with their terms in every
    language the selected sources decide in (a Geneva-only search stays
    French; a federal one is French, German and Italian), and
    :func:`lr_query.build_boolean_query` writes the query. Generation runs
    on Hactar when ``USE_HACTAR_LLM_FOR_BOOLEAN_QUERY`` is set, else on
    OpenAI (``CHAT_MODEL``).

    Parameters
    ----------
    question
        The natural-language question.
    selected_indices
        Validated source keys (see :func:`validate_selected_indices`).

    Returns
    -------
    BooleanQuery
        The query and the languages of its terms.

    Raises
    ------
    RuntimeError
        When the model cannot be reached.
    lr_query.ConceptQueryError
        When the model's reply cannot be turned into a query.
    """
    languages = sources_languages(selected_indices)
    if getattr(settings, "USE_HACTAR_LLM_FOR_BOOLEAN_QUERY", False):
        return convert_nl_to_boolean(
            question,
            languages=languages,
            model_name=f"openai/{settings.HACTAR_BOOLEAN_QUERY_MODEL}",
            base_url=f"{settings.HACTAR_BASE_URL}/api",
            api_key=settings.HACTAR_API_KEY,
            request_options={
                "temperature": 0,
                "max_tokens": BOOLEAN_QUERY_MAX_TOKENS,
            },
        )
    model = str(settings.CHAT_MODEL)
    return convert_nl_to_boolean(
        question,
        languages=languages,
        model_name=f"openai/{model}",
        api_key=settings.OPENAI_API_KEY,
        json_mode=True,
        request_options=chat_request_options(
            model, max_tokens=BOOLEAN_QUERY_MAX_TOKENS, temperature=0
        ),
    )


def validate_selected_indices(selected_indices: Sequence[str]) -> list[str]:
    """Validate and normalize the selected Elasticsearch indices."""
    cleaned_indices: list[str] = []

    for value in selected_indices:
        normalized_value = str(value).strip()
        if normalized_value and normalized_value not in cleaned_indices:
            cleaned_indices.append(normalized_value)

    if not cleaned_indices:
        raise ValueError(
            "The 'Select Source' field is required and cannot be empty. "
            "Please ensure a valid selection is made."
        )

    invalid_indices = [
        value for value in cleaned_indices if value not in SEARCH_SOURCE_VALUES
    ]
    if invalid_indices:
        raise ValueError("Invalid search source selection.")

    return cleaned_indices


def validate_date_range(
    range_begin_date: datetime.date,
    range_end_date: datetime.date,
) -> tuple[datetime.date, datetime.date]:
    """Validate the inclusive decision date range."""
    if range_end_date < range_begin_date:
        raise ValueError(
            "Please provide an ending date equal to or more recent "
            "than the beginning date."
        )

    return range_begin_date, range_end_date


def normalize_boolean_query(query: str) -> str:
    """Validate and normalize a boolean search query."""
    cleaned_query = query.strip()
    if not cleaned_query:
        raise ValueError("This field may not be blank.")

    validated_search, (is_valid_query, error_in_query) = process_search_query(
        cleaned_query
    )
    if not is_valid_query:
        raise ValueError(str(error_in_query))

    return validated_search.replace("+", " ").strip()


def build_search_payload(data: dict[str, Any]) -> SearchPayload:
    """Build a normalized payload for search preview and creation."""
    range_begin_date, range_end_date = validate_date_range(
        data["range_begin_date"],
        data["range_end_date"],
    )

    return {
        "project_name": str(data["project_name"]).strip(),
        "selected_indices": validate_selected_indices(
            data["selected_indices"]
        ),
        "natural_language_query": str(
            data.get("natural_language_query", "")
        ).strip(),
        "query": normalize_boolean_query(str(data["query"])),
        "range_begin_date": range_begin_date,
        "range_end_date": range_end_date,
    }


def count_search_documents(
    payload: SearchPayload, client: Any | None = None
) -> int:
    """Count the total number of matching documents for the payload.

    All the counts share ``client`` (a new one when not given) instead of
    opening one connection pool per selected source.
    """
    client = client if client is not None else search_client()
    return sum(
        get_number_documents(
            index_name,
            payload["query"],
            payload["range_begin_date"],
            payload["range_end_date"],
            client=client,
        )
        for index_name in payload["selected_indices"]
    )


def build_search_preview(
    payload: SearchPayload,
    clustering_min_documents: int,
) -> SearchPreview:
    """Build the preview payload returned by the search preview API."""
    client = search_client()
    total_documents = count_search_documents(payload, client)
    unsupported_language_documents = sum(
        get_number_unsupported_language_documents(
            index_name,
            payload["query"],
            payload["range_begin_date"],
            payload["range_end_date"],
            client=client,
        )
        for index_name in payload["selected_indices"]
        if index_name in ENGLISH_SOURCES
    )

    return {
        "project_name": payload["project_name"],
        "selected_indices": payload["selected_indices"],
        "natural_language_query": payload["natural_language_query"],
        "query": payload["query"],
        "range_begin_date": payload["range_begin_date"].isoformat(),
        "range_end_date": payload["range_end_date"].isoformat(),
        "total_documents": total_documents,
        "unsupported_language_documents": unsupported_language_documents,
        "clustering_min_documents": clustering_min_documents,
        "can_cluster": total_documents - unsupported_language_documents
        >= clustering_min_documents,
        "can_continue": total_documents > 0,
    }


def create_search_project(
    user: User,
    payload: SearchPayload,
    total_documents: int,
) -> Project:
    """Create a project from a validated search payload."""
    return Project.objects.create(
        user=user,
        name=payload["project_name"],
        creation_date=timezone.now().date(),
        query=payload["query"],
        natural_language_query=payload["natural_language_query"],
        range_begin_date=payload["range_begin_date"],
        range_end_date=payload["range_end_date"],
        total_documents=total_documents,
        selected_indices=payload["selected_indices"],
    )


def create_and_launch_search_project(
    user: User,
    payload: SearchPayload,
    total_documents: int | None = None,
) -> tuple[Project, bool]:
    """Create a project and launch the asynchronous processing workflow."""
    if total_documents is None:
        total_documents = count_search_documents(payload)

    project = create_search_project(user, payload, total_documents)
    from literev.tasks import launch_process

    process_started = launch_process(project)

    if not process_started:
        project.delete()

    return project, process_started
