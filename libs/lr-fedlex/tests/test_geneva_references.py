"""Geneva citations: a canton marker, or the canton of the text."""

from __future__ import annotations

from typing import Any

import pytest

from lr_fedlex import extract_references, parse_reference


def first(text: str, **options: Any) -> Any:
    references = extract_references(text, **options)
    assert references, text
    return references[0]


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("art. 62 LPA/GE", "E 5 10"),
        ("art. 62 al. 1 let. a LPA-GE", "E 5 10"),
        ("art. 62 LPA GE", "E 5 10"),
        ("art. 62 LPA genevoise", "E 5 10"),
        ("art. 4 LREC-GE", "A 2 40"),
        ("art. 36 Cst./GE", "A 2 00"),
        ("art. 36 Cst-GE", "A 2 00"),
        ("art. 36 Cst. genevoise", "A 2 00"),
    ],
)
def test_marked_geneva_act_resolves_in_any_text(
    text: str, number: str
) -> None:
    for options in ({}, {"federal": False}, {"canton": "VD"}):
        reference = first(text, **options)
        assert reference.sr is None
        assert (reference.canton, reference.cantonal_sr) == ("GE", number)


def test_subdivisions_are_kept() -> None:
    reference = first("art. 62 al. 1 let. a LPA-GE")
    assert (reference.article, reference.paragraph, reference.letter) == (
        "62",
        "1",
        "a",
    )
    assert reference.act == "LPA-GE"


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("art. 9 LaCP", "E 4 10"),
        ("art. 4 al. 1 LREC", "A 2 40"),
        ("art. 62 LPA", "E 5 10"),
        ("art. 5 LPol", "F 1 05"),
        ("art. 87 LPA cant.", "E 5 10"),
    ],
)
def test_bare_abbreviation_is_geneva_where_the_canton_is(
    text: str, number: str
) -> None:
    for federal in (True, False):
        reference = first(text, federal=federal, canton="GE")
        assert (reference.canton, reference.cantonal_sr) == ("GE", number)
    elsewhere = first(text)
    assert elsewhere.canton is None and elsewhere.cantonal_sr is None
    assert first(text, federal=False, canton="VD").cantonal_sr is None


def test_curated_federal_act_wins_in_geneva() -> None:
    for text, sr in (
        ("art. 429 CPP", "312.0"),
        ("art. 29 al. 2 Cst.", "101"),
        ("art. 41 CO", "220"),
    ):
        reference = first(text, federal=False, canton="GE")
        assert reference.sr == sr and reference.canton is None


def test_list_mixing_geneva_and_federal_acts() -> None:
    references = extract_references(
        "art. 87 LPA et 429 CPP", federal=False, canton="GE"
    )
    assert [(r.act, r.sr, r.cantonal_sr) for r in references] == [
        ("LPA", None, "E 5 10"),
        ("CPP", "312.0", None),
    ]


def test_other_cantons_stay_unresolved() -> None:
    for text in ("art. 12 LPers/VD", "Art. 9 KV ZH", "art. 1 LaCP/VD"):
        reference = first(text, canton="GE")
        assert reference.sr is None and reference.cantonal_sr is None


def test_parse_reference_takes_the_canton() -> None:
    reference = parse_reference("art. 4 LREC", canton="GE")
    assert reference is not None and reference.cantonal_sr == "A 2 40"
    assert parse_reference("art. 4 LREC").cantonal_sr is None  # type: ignore[union-attr]
