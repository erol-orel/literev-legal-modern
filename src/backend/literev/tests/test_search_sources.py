"""Tests for the searchable-source registry (``libs.search``).

Ensures every federal court imported from entscheidsuche is registered as a
searchable, section-RAG-eligible source, that the options handed to the
search page carry the grouping fields, and that selection validation accepts
the new sources.
"""

from __future__ import annotations

from literev.libs.entscheidsuche import FEDERAL_COURTS
from literev.libs.search import (
    SEARCH_SOURCE_OPTIONS,
    SEARCH_SOURCE_VALUES,
    SECTION_SOURCES,
    get_search_source_options,
    validate_selected_indices,
)
from literev.libs.sources import SOURCES_BY_KEY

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


def test_all_federal_courts_have_a_registered_source() -> None:
    assert {court.codes[0]: court.source for court in FEDERAL_COURTS} == (
        COURT_TO_SOURCE
    )
    for source_key in COURT_TO_SOURCE.values():
        assert source_key in SEARCH_SOURCE_VALUES
        info = SOURCES_BY_KEY[source_key]
        assert (info.level, info.canton) == ("federal", "CH")


def test_new_sources_are_section_eligible() -> None:
    for source_key in ("atf", "bundespatentgericht", "zh_og", "ti_trap"):
        assert source_key in SECTION_SOURCES


def test_new_sources_appear_in_ui_options() -> None:
    options = {
        opt["value"]: opt["label"] for opt in get_search_source_options()
    }
    assert options["atf"] == "Tribunal fédéral — arrêts principaux (ATF)"
    assert options["bundespatentgericht"] == "Tribunal fédéral des brevets"
    assert options["zh_og"] == "Zurich — Tribunal supérieur (Obergericht)"


def test_ui_options_carry_level_and_canton() -> None:
    options = {opt["value"]: opt for opt in get_search_source_options()}
    assert options["bundesgericht"]["level"] == "federal"
    assert options["bundesgericht"]["canton"] == "CH"
    assert options["ti_trap"]["level"] == "cantonal"
    assert options["ti_trap"]["canton"] == "TI"
    assert options["chambre_penale"]["canton"] == "GE"
    # The Geneva chambers stay first: the search page selects the first
    # option by default.
    assert next(iter(options)) == "chambre_administrative"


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
