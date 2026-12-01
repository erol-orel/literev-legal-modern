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
    validate_selected_indices,
)
from literev.libs.sources import SOURCES, SOURCES_BY_KEY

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
    cache.delete(search.AVAILABILITY_CACHE_KEY)
    yield
    cache.delete(search.AVAILABILITY_CACHE_KEY)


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
    # An alias (after --recreate-index) or a plain index makes a source
    # available; a registered source without either is not.
    assert options["bundesgericht"]["available"] is True
    assert options["ti_trap"]["available"] is True
    assert options["zh_og"]["available"] is False
    assert [opt["value"] for opt in get_search_source_options()] == [
        source.key for source in SOURCES
    ]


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
