"""Mapping a commentary to the SR number of its act."""

from __future__ import annotations

from typing import Any, Callable

from lr_commentary.acts import resolve_sr


def test_official_abbreviations_vote(fake_find: Callable[[str], Any]) -> None:
    pairs = [("de", "StPO"), ("fr", "CrimPC"), ("it", "CPP"), ("en", "CrimPC")]

    assert resolve_sr(pairs, find=fake_find) == "312.0"


def test_english_abbreviations_are_not_looked_up() -> None:
    asked: list[str] = []

    def find(abbreviation: str) -> None:
        asked.append(abbreviation)

    assert resolve_sr([("en", "FDTA"), ("de", "DBG")], find=find) == ""
    assert asked == ["DBG"]


def test_tie_or_nothing_found_is_unmapped(
    fake_find: Callable[[str], Any],
) -> None:
    assert resolve_sr([("de", "DBG"), ("fr", "CPP")], find=fake_find) == ""
    assert resolve_sr([("de", "LugÜ"), ("fr", "CL")], find=fake_find) == ""
    assert resolve_sr([], find=fake_find) == ""


def test_packaged_catalogue_resolves_the_criminal_procedure_code() -> None:
    pairs = [("de", "StPO"), ("fr", "CPP"), ("it", "CPP")]

    assert resolve_sr(pairs) == "312.0"
