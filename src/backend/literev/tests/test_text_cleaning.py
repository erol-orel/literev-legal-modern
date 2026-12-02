"""Unit tests for ``libs.text_cleaning`` (database- and XML-safe text)."""

from __future__ import annotations

import datetime

from literev.libs.text_cleaning import clean_json, clean_text


def test_clean_text_removes_what_postgres_and_xml_reject() -> None:
    assert clean_text("a\x00b\x07c\x1bd\x7fe￾f￿g") == "abcdefg"
    assert clean_text("lone \ud800 surrogate") == "lone  surrogate"


def test_clean_text_keeps_layout_and_separates_words() -> None:
    assert clean_text("l1\nl2\tcol\r\n") == "l1\nl2\tcol\r\n"
    assert clean_text("page\x0cnext\x0bline\x1erecord") == (
        "page next line record"
    )
    assert clean_text("Zürich — « déjà »") == "Zürich — « déjà »"


def test_clean_json_cleans_every_string_and_number() -> None:
    value = {
        "ti\x00tle": "a\x00b",
        "items": ({"x": float("nan")}, float("-inf"), 1.5, 2, True, None),
        "when": datetime.date(2026, 12, 1),
    }
    assert clean_json(value) == {
        "title": "ab",
        "items": [{"x": None}, None, 1.5, 2, True, None],
        "when": "2026-12-01",
    }
