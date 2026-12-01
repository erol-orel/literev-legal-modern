"""Tests for the cantonal court registry.

Every cantonal court published on entscheidsuche.ch is a searchable source
named after its lower-cased ``hierarchy[1]`` code, and every entscheidsuche
court with documents is either registered or deliberately left out with a
reason. ``hierarchy_counts.json`` is the live per-court document count
(terms aggregation on ``hierarchy``, November 2026).
"""

from __future__ import annotations

import json

from pathlib import Path

from literev.libs.entscheidsuche import (
    ALL_COURTS,
    CANTONAL_COURTS,
    COURTS_BY_SOURCE,
    FEDERAL_COURTS,
    UNREGISTERED_CODES,
)
from literev.libs.search import (
    SEARCH_SOURCE_VALUES,
    SECTION_SOURCES,
    validate_selected_indices,
)
from literev.libs.sources import SOURCES, SOURCES_BY_KEY

COUNTS: dict[str, int] = json.loads(
    (
        Path(__file__).parent
        / "data"
        / "entscheidsuche"
        / "hierarchy_counts.json"
    ).read_text()
)["court_counts"]

CANTONS_FR = {
    "AG": "Argovie",
    "AI": "Appenzell Rhodes-Intérieures",
    "AR": "Appenzell Rhodes-Extérieures",
    "BE": "Berne",
    "BL": "Bâle-Campagne",
    "BS": "Bâle-Ville",
    "FR": "Fribourg",
    "GE": "Genève",
    "GL": "Glaris",
    "GR": "Grisons",
    "JU": "Jura",
    "LU": "Lucerne",
    "NE": "Neuchâtel",
    "NW": "Nidwald",
    "OW": "Obwald",
    "SG": "Saint-Gall",
    "SH": "Schaffhouse",
    "SO": "Soleure",
    "SZ": "Schwytz",
    "TG": "Thurgovie",
    "TI": "Tessin",
    "UR": "Uri",
    "VD": "Vaud",
    "VS": "Valais",
    "ZG": "Zoug",
    "ZH": "Zurich",
}
# The Geneva chambers come from the internal Geneva corpus, not entscheidsuche.
GENEVA_CHAMBERS = {
    "chambre_administrative",
    "chambre_penale",
    "chambre_civile",
}


def test_cantonal_courts_are_registered_cantonal_sources() -> None:
    for court in CANTONAL_COURTS:
        info = SOURCES_BY_KEY[court.source]
        assert info.level == "cantonal", court.source
        assert info.canton == court.source[:2].upper(), court.source
        assert court.source in SEARCH_SOURCE_VALUES
        assert court.source in SECTION_SOURCES, court.source


def test_every_cantonal_source_is_importable() -> None:
    cantonal = {s.key for s in SOURCES if s.level == "cantonal"}
    assert cantonal - GENEVA_CHAMBERS == {c.source for c in CANTONAL_COURTS}


def test_cantonal_source_keys_are_the_lower_cased_court_code() -> None:
    for court in CANTONAL_COURTS:
        assert court.source == court.codes[0].lower()


def test_cantonal_labels_name_the_canton_and_the_court() -> None:
    for court in CANTONAL_COURTS:
        label = SOURCES_BY_KEY[court.source].label
        canton = SOURCES_BY_KEY[court.source].canton
        assert label.startswith(f"{CANTONS_FR[canton]} — "), label
        assert court.court_name and " — " not in court.court_name
        assert label.endswith(court.court_name)


def test_existing_cantonal_sources_keep_their_labels() -> None:
    # Keys and labels are stored on projects: they must not change.
    expected = {
        "vd_tc": "Vaud — Tribunal cantonal",
        "fr_tc": "Fribourg — Tribunal cantonal",
        "ne_tc": "Neuchâtel — Tribunal cantonal",
        "ju_tc": "Jura — Tribunal cantonal",
        "vs_tc": "Valais — Tribunal cantonal",
        "vs_bzg": "Valais — Tribunaux de district",
        "ge_tapi": "Genève — Tribunal administratif de première instance",
        "ge_tp": "Genève — Tribunal pénal",
        "be_vg": "Berne — Tribunal administratif",
    }
    for key, label in expected.items():
        assert SOURCES_BY_KEY[key].label == label


def test_cantonal_sources_pass_validation() -> None:
    keys = [court.source for court in CANTONAL_COURTS]
    assert validate_selected_indices(keys) == keys


def test_geneva_cour_de_justice_is_not_registered() -> None:
    # GE_CJ overlaps the existing chambre_* Geneva sources and is deliberately
    # excluded to avoid double-counting.
    assert all("GE_CJ" not in court.codes for court in ALL_COURTS)
    assert "GE_CJ" in UNREGISTERED_CODES
    assert "ge_cj" not in SEARCH_SOURCE_VALUES


def test_every_court_with_documents_is_registered_or_excluded() -> None:
    registered = {code for court in ALL_COURTS for code in court.codes}
    assert set(COUNTS) <= registered | set(UNREGISTERED_CODES)
    assert registered.isdisjoint(UNREGISTERED_CODES)
    # Exclusions must name a real entscheidsuche court with documents.
    assert set(UNREGISTERED_CODES) <= set(COUNTS)


def test_every_registered_court_has_documents() -> None:
    for court in ALL_COURTS:
        assert sum(COUNTS.get(code, 0) for code in court.codes) > 0, (
            court.source
        )


def test_every_canton_but_obwalden_has_a_court() -> None:
    covered = {
        SOURCES_BY_KEY[court.source].canton for court in CANTONAL_COURTS
    }
    # Obwalden publishes abstracts only: entscheidsuche has no decision text.
    assert covered == set(CANTONS_FR) - {"OW"}
    assert all(
        UNREGISTERED_CODES[code] for code in ("OW_OG", "OW_VB", "OW_VG")
    )


def test_valais_courts_split_the_vs_bzg_records() -> None:
    vs_tc = COURTS_BY_SOURCE["vs_tc"]
    vs_bzg = COURTS_BY_SOURCE["vs_bzg"]
    cantonal = {
        "hierarchy": ["VS", "VS_BZG", "VS_BZG_999"],
        "meta": {"fr": "KGVS Z1"},
    }
    district = {
        "hierarchy": ["VS", "VS_BZG", "VS_BZG_999"],
        "meta": {"fr": "TDSIO Z1"},
    }
    assert vs_tc.matches(cantonal) and not vs_bzg.matches(cantonal)
    assert vs_bzg.matches(district) and not vs_tc.matches(district)
    # Should entscheidsuche file them under VS_TC one day, they still land
    # in vs_tc.
    assert vs_tc.matches({"hierarchy": ["VS", "VS_TC", "VS_TC_001"]})


def test_valais_court_filters_select_the_same_records() -> None:
    assert COURTS_BY_SOURCE["vs_tc"].es_filter() == {
        "bool": {
            "should": [
                {"bool": {"filter": [{"term": {"hierarchy": "VS_TC"}}]}},
                {
                    "bool": {
                        "filter": [
                            {"term": {"hierarchy": "VS_BZG"}},
                            {
                                "multi_match": {
                                    "query": "KGVS",
                                    "fields": ["meta.*"],
                                }
                            },
                        ]
                    }
                },
            ],
            "minimum_should_match": 1,
        }
    }
    assert COURTS_BY_SOURCE["vs_bzg"].es_filter() == {
        "bool": {
            "should": [
                {
                    "bool": {
                        "filter": [{"term": {"hierarchy": "VS_BZG"}}],
                        "must_not": [
                            {
                                "multi_match": {
                                    "query": "KGVS",
                                    "fields": ["meta.*"],
                                }
                            }
                        ],
                    }
                }
            ],
            "minimum_should_match": 1,
        }
    }


def test_all_courts_is_federal_plus_cantonal() -> None:
    assert ALL_COURTS == (*FEDERAL_COURTS, *CANTONAL_COURTS)
    sources = [court.source for court in ALL_COURTS]
    assert len(sources) == len(set(sources))
    assert set(COURTS_BY_SOURCE) == set(sources)
