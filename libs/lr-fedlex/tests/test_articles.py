from __future__ import annotations

import pytest

from lr_fedlex import article_sort_key, expand_article_range, normalize_article


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("429", "429"),
        ("Art. 429", "429"),
        ("art.429", "429"),
        ("Artikel 5a", "5a"),
        ("5A", "5a"),
        ("335 bis", "335bis"),
        ("269bis", "269bis"),
        ("64A bis", "64abis"),
        ("102 aquater", "102aquater"),
        ("7 nonies", "7novies"),
        ("1 Tit. fin.", "1 Tit. fin."),
        ("1 SchlT", "1 Tit. fin."),
        ("9a tit. fin.", "9a Tit. fin."),
        ("0429", "429"),
        ("5\u00a0a", "5a"),
    ],
)
def test_normalize_article(raw: str, expected: str) -> None:
    assert normalize_article(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "  ", "abc", "art.", "12 34"])
def test_normalize_article_rejects_non_designations(raw: str | None) -> None:
    assert normalize_article(raw) is None


def test_article_sort_key() -> None:
    assert article_sort_key("429") == 429
    assert article_sort_key("5a") == 5
    assert article_sort_key("1 Tit. fin.") == 1
    assert article_sort_key("") == 0


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("105", "107", ["105", "106", "107"]),
        ("28d", "28f", ["28d", "28e", "28f"]),
        ("274", "274c", ["274", "274a", "274b", "274c"]),
        ("48bis", "48quater", ["48bis", "48ter", "48quater"]),
        ("48", "48ter", ["48", "48bis", "48ter"]),
        ("15a", "16b", ["15a", "16b"]),
        ("107", "105", ["107", "105"]),
        ("1", "1000", ["1", "1000"]),
        ("9", "9", ["9"]),
    ],
)
def test_expand_article_range(
    start: str, end: str, expected: list[str]
) -> None:
    assert expand_article_range(start, end) == expected
