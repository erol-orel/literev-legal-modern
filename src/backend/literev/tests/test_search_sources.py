"""Tests for the searchable-source registry (``libs.search``).

Ensures every federal court imported from entscheidsuche is registered as a
searchable source, that the options handed to the search page carry the
grouping fields and whether each source exists in Elasticsearch, and that
selection validation accepts the new sources.
"""

from __future__ import annotations

from typing import Any, Iterator
from unittest import mock

import pytest

from django.core.cache import cache

from literev.libs import search
from literev.libs.entscheidsuche import FEDERAL_COURTS
from literev.libs.search import (
    SEARCH_SOURCE_OPTIONS,
    SEARCH_SOURCE_VALUES,
    SECTION_SOURCES,
    available_index_names,
    get_search_source_options,
    get_source_status,
    source_freshness,
    validate_selected_indices,
)
from literev.libs.sources import SOURCES, SOURCES_BY_KEY, sources_languages

# entscheidsuche court (hierarchy code) -> registered source key.
COURT_TO_SOURCE = {
    "CH_BGer": "bundesgericht",
    "CH_BGE": "atf",
    "CH_BGB": "atf_avant_1954",
    "CH_BVGE": "bundesverwaltungsgericht",
    "CH_BSTG": "bundesstrafgericht",
    "CH_PATG": "bundespatentgericht",
    "CH_MKG": "militaerkassationsgericht",
}


@pytest.fixture(autouse=True)
def _clear_cache() -> Iterator[None]:
    cache.delete_many(
        [search.AVAILABILITY_CACHE_KEY, search.FRESHNESS_CACHE_KEY]
    )
    yield
    cache.delete_many(
        [search.AVAILABILITY_CACHE_KEY, search.FRESHNESS_CACHE_KEY]
    )


class FakeIndices:
    def __init__(self, response: dict[str, Any] | Exception) -> None:
        self.response = response
        self.calls = 0

    def get_alias(self, *, index: str) -> dict[str, Any]:
        self.calls += 1
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeElasticsearch:
    indices: FakeIndices

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.kwargs = kwargs


def _patch_es(response: dict[str, Any] | Exception) -> Any:
    indices = FakeIndices(response)
    FakeElasticsearch.indices = indices
    return mock.patch("elasticsearch.Elasticsearch", FakeElasticsearch)


def test_all_federal_courts_have_a_registered_source() -> None:
    assert {court.codes[0]: court.source for court in FEDERAL_COURTS} == (
        COURT_TO_SOURCE
    )
    for source_key in COURT_TO_SOURCE.values():
        assert source_key in SEARCH_SOURCE_VALUES
        info = SOURCES_BY_KEY[source_key]
        assert (info.level, info.canton) == ("federal", "CH")


def test_section_rag_only_for_sources_with_section_embeddings() -> None:
    for source_key in ("atf", "bundespatentgericht", "chambre_civile"):
        assert source_key in SECTION_SOURCES
    for source_key in ("atf_avant_1954", "zh_og", "ti_trap", "ge_cj_014"):
        assert source_key not in SECTION_SOURCES


def test_new_sources_appear_in_ui_options() -> None:
    with _patch_es(RuntimeError("down")):
        options = {
            opt["value"]: opt["label"] for opt in get_search_source_options()
        }
    assert options["atf"] == "Tribunal fédéral — arrêts principaux (ATF)"
    assert options["bundespatentgericht"] == "Tribunal fédéral des brevets"
    assert options["zh_og"] == "Zurich — Tribunal supérieur (Obergericht)"


def test_ui_options_carry_level_canton_and_availability() -> None:
    response = {
        "bundesgericht-20261201120000": {"aliases": {"bundesgericht": {}}},
        "ti_trap": {"aliases": {}},
        ".kibana": {"aliases": {}},
    }
    with _patch_es(response):
        options = {opt["value"]: opt for opt in get_search_source_options()}
    assert options["bundesgericht"]["level"] == "federal"
    assert options["bundesgericht"]["canton"] == "CH"
    assert options["ti_trap"]["level"] == "cantonal"
    assert options["ti_trap"]["canton"] == "TI"
    assert options["chambre_penale"]["canton"] == "GE"
    assert options["chambre_penale"]["languages"] == ["fr"]
    assert options["bundesgericht"]["languages"] == ["fr", "de", "it"]
    # An alias (after --recreate-index) or a plain index makes a source
    # available; a registered source without either is not.
    assert options["bundesgericht"]["available"] is True
    assert options["ti_trap"]["available"] is True
    assert options["zh_og"]["available"] is False
    assert [opt["value"] for opt in get_search_source_options()] == [
        source.key for source in SOURCES
    ]


@pytest.mark.parametrize(
    ("key", "languages"),
    [
        ("chambre_penale", ("fr",)),
        ("vd_tc", ("fr",)),
        ("bundesgericht", ("fr", "de", "it")),
        ("atf", ("fr", "de", "it")),
        ("zh_og", ("de",)),
        ("ag_og", ("de",)),
        ("ti_trap", ("it",)),
        ("vs_tc", ("fr", "de")),
        ("fr_tc", ("fr", "de")),
        ("be_og", ("fr", "de")),
        ("gr_kg", ("de", "it")),
        ("echr", ("fr",)),
    ],
)
def test_source_languages_follow_level_and_canton(
    key: str, languages: tuple[str, ...]
) -> None:
    assert SOURCES_BY_KEY[key].languages == languages


def test_sources_languages_is_the_ordered_union() -> None:
    assert sources_languages(["ti_trap", "chambre_penale", "unknown"]) == (
        "fr",
        "it",
    )
    assert sources_languages(["zh_og", "ag_og"]) == ("de",)
    assert sources_languages(["unknown"]) == ()


def test_availability_is_cached() -> None:
    with _patch_es({"atf": {"aliases": {}}}):
        assert available_index_names() == {"atf"}
        assert available_index_names() == {"atf"}
        assert FakeElasticsearch.indices.calls == 1


def test_availability_fails_open_when_elasticsearch_is_down() -> None:
    with _patch_es(ConnectionError("refused")):
        assert available_index_names() is None
        options = get_search_source_options()
        # The failure is remembered briefly instead of retried per request.
        assert FakeElasticsearch.indices.calls == 1
    assert all(option["available"] for option in options)


def test_validate_selected_indices_accepts_new_sources() -> None:
    assert validate_selected_indices(
        ["atf", "bundespatentgericht", "zh_og"]
    ) == [
        "atf",
        "bundespatentgericht",
        "zh_og",
    ]


def test_source_options_have_no_duplicate_keys() -> None:
    keys = [value for value, _label in SEARCH_SOURCE_OPTIONS]
    assert len(keys) == len(set(keys))


def test_availability_probe_gives_up_quickly() -> None:
    with mock.patch("elasticsearch.Elasticsearch") as client_class:
        client_class.return_value.indices.get_alias.return_value = {}
        available_index_names()
    kwargs = client_class.call_args.kwargs
    assert kwargs["request_timeout"] == search.AVAILABILITY_TIMEOUT_S <= 0.5
    assert kwargs["max_retries"] == 0


def test_only_signed_in_pages_probe_source_availability() -> None:
    from django.contrib.auth.models import AnonymousUser
    from django.test import RequestFactory

    from literev.views_public import build_frontend_context

    factory = RequestFactory()
    anonymous = factory.get("/product/")
    anonymous.user = AnonymousUser()
    signed_in = factory.get("/search/")
    signed_in.user = mock.Mock(is_authenticated=True, email="a@example.ch")

    with mock.patch.object(
        search, "available_index_names", return_value={"atf"}
    ) as probe:
        public = build_frontend_context(anonymous)
        probe.assert_not_called()
        private = build_frontend_context(signed_in)
        probe.assert_called_once_with()

    assert all(option["available"] for option in public["search"]["sources"])
    availability = {
        option["value"]: option["available"]
        for option in private["search"]["sources"]
    }
    assert availability["atf"] is True
    assert availability["zh_og"] is False


def test_preview_counts_every_source_with_one_client() -> None:
    import datetime

    payload: Any = {
        "project_name": "P",
        "selected_indices": ["atf", "bundesgericht", "echr", "vd_tc"],
        "natural_language_query": "",
        "query": "bail",
        "range_begin_date": datetime.date(2020, 1, 1),
        "range_end_date": datetime.date(2020, 12, 31),
    }
    client = object()
    with (
        mock.patch.object(
            search, "search_client", return_value=client
        ) as factory,
        mock.patch.object(
            search, "get_number_documents", return_value=3
        ) as count,
        mock.patch.object(
            search, "get_number_unsupported_language_documents", return_value=1
        ) as count_english,
    ):
        preview = search.build_search_preview(payload, 20)

    factory.assert_called_once_with()
    assert preview["total_documents"] == 12
    assert count.call_count == 4
    assert all(
        call.kwargs["client"] is client for call in count.call_args_list
    )
    assert all(
        call.kwargs["client"] is client
        for call in count_english.call_args_list
    )


def _date(value: str | None) -> dict[str, Any]:
    """A min or max aggregation of dates."""
    return (
        {"value": 1.0, "value_as_string": value} if value else {"value": None}
    )


def _freshness_response(
    **known: tuple[int, str | None] | tuple[int, str | None, str | None],
) -> dict[str, Any]:
    """An msearch response: ``known`` sources hold decisions, others none.

    Each is ``(documents, latest)`` or ``(documents, latest, earliest)``.
    """
    responses: list[dict[str, Any]] = []
    for source in SOURCES:
        documents, latest, *rest = known.get(source.key, (0, None))
        earliest = rest[0] if rest else None
        responses.append(
            {
                "hits": {"total": {"value": documents}, "hits": []},
                "aggregations": {
                    "decided": {
                        "earliest": _date(earliest),
                        "latest": _date(latest),
                    }
                },
            }
        )
    return {"responses": responses}


def test_freshness_is_one_cached_msearch_over_every_source() -> None:
    response = _freshness_response(
        atf=(46, "2025-08-26", "1954-03-10"),
        zh_og=(300, "2026-08-21", "2009-01-05"),
        vd_tc=(5, None),
    )
    with mock.patch("elasticsearch.Elasticsearch") as client_class:
        client_class.return_value.msearch.return_value = response
        freshness = source_freshness()
        assert source_freshness() == freshness
    client_class.return_value.msearch.assert_called_once()
    assert freshness == {
        "atf": {
            "documents": 46,
            "earliest_decision_date": "1954-03-10",
            "latest_decision_date": "2025-08-26",
        },
        "zh_og": {
            "documents": 300,
            "earliest_decision_date": "2009-01-05",
            "latest_decision_date": "2026-08-21",
        },
        "vd_tc": {
            "documents": 5,
            "earliest_decision_date": None,
            "latest_decision_date": None,
        },
    }
    searches = client_class.return_value.msearch.call_args.kwargs["searches"]
    headers, bodies = searches[::2], searches[1::2]
    assert [header["index"] for header in headers] == [
        source.key for source in SOURCES
    ]
    # A source without an index is skipped, not an error.
    assert all(header["ignore_unavailable"] for header in headers)
    # Counts, a minimum and a maximum only: no document is fetched.
    assert all(body["size"] == 0 for body in bodies)
    decided = bodies[0]["aggs"]["decided"]
    # Dates before 1848 or in the future are typos upstream.
    assert decided["filter"]["range"]["decision_date"] == {
        "gte": "1848-01-01",
        "lte": "now/d",
    }
    assert set(decided["aggs"]) == {"earliest", "latest"}
    kwargs = client_class.call_args.kwargs
    assert kwargs["request_timeout"] == search.FRESHNESS_TIMEOUT_S
    assert kwargs["max_retries"] == 0


def test_freshness_skips_failed_sources() -> None:
    response = _freshness_response(atf=(46, "2025-08-26"))
    response["responses"][1] = {"error": {"type": "index_not_found"}}
    with mock.patch("elasticsearch.Elasticsearch") as client_class:
        client_class.return_value.msearch.return_value = response
        assert source_freshness() == {
            "atf": {
                "documents": 46,
                "earliest_decision_date": None,
                "latest_decision_date": "2025-08-26",
            }
        }


def test_freshness_is_unknown_when_elasticsearch_is_down() -> None:
    with mock.patch("elasticsearch.Elasticsearch") as client_class:
        client_class.return_value.msearch.side_effect = ConnectionError("no")
        client_class.return_value.indices.get_alias.side_effect = (
            ConnectionError("no")
        )
        assert source_freshness() is None
        statuses = get_source_status()
        # The failure is remembered briefly instead of retried per request.
        client_class.return_value.msearch.assert_called_once()
    assert len(statuses) == len(SOURCES)
    assert all(
        status["documents"] is None
        and status["earliest_decision_date"] is None
        and status["latest_decision_date"] is None
        for status in statuses
    )


def test_source_status_adds_freshness_to_the_options() -> None:
    with mock.patch("elasticsearch.Elasticsearch") as client_class:
        client_class.return_value.indices.get_alias.return_value = {
            "atf": {"aliases": {}}
        }
        client_class.return_value.msearch.return_value = _freshness_response(
            atf=(46, "2025-08-26", "1954-03-10")
        )
        statuses = {status["value"]: status for status in get_source_status()}
    assert statuses["atf"] == {
        "value": "atf",
        "label": "Tribunal fédéral — arrêts principaux (ATF)",
        "level": "federal",
        "canton": "CH",
        "languages": ["fr", "de", "it"],
        "available": True,
        "documents": 46,
        "earliest_decision_date": "1954-03-10",
        "latest_decision_date": "2025-08-26",
    }
    assert statuses["zh_og"]["available"] is False
    assert statuses["zh_og"]["documents"] is None


def test_a_search_matching_more_than_a_project_collects_cannot_continue(
    settings,
) -> None:
    import datetime

    settings.PROJECT_MAX_DOCUMENTS = 10
    payload: Any = {
        "project_name": "x",
        "selected_indices": ["chambre_civile"],
        "natural_language_query": "",
        "query": "bail",
        "range_begin_date": datetime.date(2020, 1, 1),
        "range_end_date": datetime.date(2020, 12, 31),
    }
    with (
        mock.patch.object(search, "search_client", return_value=object()),
        mock.patch.object(search, "get_number_unsupported_language_documents"),
    ):
        with mock.patch.object(
            search, "get_number_documents", return_value=11
        ):
            preview = search.build_search_preview(payload, 20)
        assert preview["can_continue"] is False
        assert preview["max_documents"] == 10
        with mock.patch.object(
            search, "get_number_documents", return_value=10
        ):
            assert search.build_search_preview(payload, 20)["can_continue"]
