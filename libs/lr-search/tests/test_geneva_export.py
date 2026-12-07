"""Tests for splitting the Geneva export into the chamber sources."""

from __future__ import annotations

import json

from lr_search.geneva_export import (
    GENEVA_CHAMBERS,
    GENEVA_COLLECTIONS,
    ExportSummary,
    chamber_of,
    iter_chamber_records,
    looks_like_json_array,
    record_key_of,
)


def _line(key: object, collection: str, **extra: object) -> str:
    return json.dumps({"cle_fiche": key, "coll_nom": collection, **extra})


def test_every_collection_maps_to_one_of_the_three_chambers() -> None:
    assert set(GENEVA_COLLECTIONS.values()) == set(GENEVA_CHAMBERS)
    assert GENEVA_COLLECTIONS["acjc"] == "chambre_civile"
    assert GENEVA_COLLECTIONS["atas"] == "chambre_administrative"
    assert GENEVA_COLLECTIONS["pcpr"] == "chambre_penale"


def test_collection_is_matched_case_insensitively_in_both_namings() -> None:
    assert chamber_of({"coll_nom": " PARP "}) == "chambre_penale"
    assert chamber_of({"collector_name": "Ata"}) == "chambre_administrative"
    assert chamber_of({"coll_nom": "unknown"}) == ""
    assert chamber_of({}) == ""


def test_record_key_accepts_numbers_and_translated_names() -> None:
    assert record_key_of({"cle_fiche": 3394236}) == "3394236"
    assert record_key_of({"record_key": " 42 "}) == "42"
    assert record_key_of({"cle_fiche": ""}) == ""


def test_split_routes_records_and_counts_what_it_skipped() -> None:
    lines = [
        _line(1, "acjc"),
        _line(2, "ATA"),
        _line(3, "pcpr"),
        "",
        "not json",
        "[1, 2]",
        _line("", "parp"),
        _line(4, "tapi"),
        _line(1, "acjc", document_text="corrected"),
    ]
    summary = ExportSummary()

    routed = list(iter_chamber_records(lines, summary))

    assert [(chamber, key) for chamber, key, _ in routed] == [
        ("chambre_civile", "1"),
        ("chambre_administrative", "2"),
        ("chambre_penale", "3"),
        ("chambre_civile", "1"),
    ]
    assert summary.lines == 8
    assert summary.by_chamber == {
        "chambre_civile": 1,
        "chambre_administrative": 1,
        "chambre_penale": 1,
    }
    assert summary.duplicates == {"chambre_civile": 1}
    assert summary.invalid_lines == [5, 6]
    assert summary.missing_key_lines == [7]
    assert summary.skipped_collections == {"tapi": 1}
    assert summary.by_collection["acjc"] == 2


def test_split_can_keep_only_some_chambers() -> None:
    summary = ExportSummary()

    routed = list(
        iter_chamber_records(
            [_line(1, "acjc"), _line(2, "parp")],
            summary,
            chambers=["chambre_penale"],
        )
    )

    assert [chamber for chamber, _, _ in routed] == ["chambre_penale"]
    assert summary.skipped_collections == {"acjc": 1}


def test_json_array_exports_are_detected() -> None:
    assert looks_like_json_array('  \n[{"cle_fiche": 1}')
    assert not looks_like_json_array('{"cle_fiche": 1}\n')
