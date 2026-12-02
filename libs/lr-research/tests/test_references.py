"""Tests of the statute reference parser and label formatting."""

from __future__ import annotations

import pytest

from lr_contracts.research import StatuteArticle
from lr_research import ArticleReference, parse_reference, parse_references
from lr_research.references import (
    act_variants,
    find_references,
    format_label,
    is_fully_parsed,
)


def _parts(text: str) -> list[tuple[str, str, str, str]]:
    return [
        (r.act, r.article, r.paragraph, r.letter)
        for r in parse_references(text)
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("art. 429 al. 1 let. c CPP", ("CPP", "429", "1", "c")),
        ("Art. 429 Abs. 1 lit. c StPO", ("CPP", "429", "1", "c")),
        ("art. 429 cpv. 1 lett. c CPP", ("CPP", "429", "1", "c")),
        ("Art. 431 Abs. 2 StPO", ("CPP", "431", "2", "")),
        ("art. 5 par. 5 CEDH", ("CEDH", "5", "5", "")),
        ("art. 5 § 5 CEDH", ("CEDH", "5", "5", "")),
        ("Art. 5 Ziff. 5 EMRK", ("CEDH", "5", "5", "")),
        ("Article 5(5) ECHR", ("CEDH", "5", "5", "")),
        (
            "art. 5 par. 5 de la Convention européenne des droits de l'homme",
            ("CEDH", "5", "5", ""),
        ),
        ("art. 5 par. 5 Conv. EDH", ("CEDH", "5", "5", "")),
        ("art. 51 CP", ("CP", "51", "", "")),
        ("Art. 41 OR", ("CO", "41", "", "")),
        ("art. 41 ss CO", ("CO", "41", "", "")),
        ("art. 41 et seq. CO", ("CO", "41", "", "")),
        ("art. 10 al. 2 Cst.", ("Cst.", "10", "2", "")),
        ("Art. 10 Abs. 2 BV", ("Cst.", "10", "2", "")),
        ("art. 336c al. 1 let. b CO", ("CO", "336c", "1", "b")),
        ("art. 260 bis CP", ("CP", "260bis", "", "")),
        ("art. 429(1)(c) CPP", ("CPP", "429", "1", "c")),
        ("CPP 429 al. 1", ("CPP", "429", "1", "")),
        ("429 CPP", ("CPP", "429", "", "")),
        ("art. 429 al. 1 let. c CPP (tort moral)", ("CPP", "429", "1", "c")),
        (
            "art. 429 al. 1 let. c du Code de procédure pénale suisse",
            ("CPP", "429", "1", "c"),
        ),
        ("art. 12 LPA", ("LPA", "12", "", "")),
    ],
)
def test_parse_reference_forms(text: str, expected: tuple[str, ...]) -> None:
    reference = parse_reference(text)
    assert reference is not None
    assert (
        reference.act,
        reference.article,
        reference.paragraph,
        reference.letter,
    ) == expected


def test_written_act_is_kept() -> None:
    reference = parse_reference("Art. 431 Abs. 2 StPO")
    assert reference == ArticleReference(
        "CPP", "431", "2", "", "StPO", "312.0"
    )
    assert act_variants(reference) == ["CPP", "StPO"]
    constitution = parse_reference("art. 29 Cst.")
    assert constitution is not None
    assert act_variants(constitution) == ["Cst."]


def test_enumerations_and_ranges() -> None:
    assert _parts("art. 429 et 430 CPP") == [
        ("CPP", "429", "", ""),
        ("CPP", "430", "", ""),
    ]
    assert _parts("Art. 429 und 431 StPO") == [
        ("CPP", "429", "", ""),
        ("CPP", "431", "", ""),
    ]
    assert _parts("art. 429-431 CPP") == [
        ("CPP", "429", "", ""),
        ("CPP", "430", "", ""),
        ("CPP", "431", "", ""),
    ]


@pytest.mark.parametrize(
    "text",
    ["ATF 143 IV 339", "principe de la bonne foi", "", "art. 429", "al. 2"],
)
def test_non_references(text: str) -> None:
    assert parse_reference(text) is None


def _article(sr: str, abbr: str, lang: str, number: str) -> StatuteArticle:
    return StatuteArticle(
        sr=sr,
        act_abbr=abbr,
        act_title="",
        lang=lang,
        article=number,
        heading="",
        text="",
        url="",
    )


def test_format_label_per_language() -> None:
    assert (
        format_label(_article("312.0", "CPP", "fr", "429"), "1", "c")
        == "Art. 429 al. 1 let. c CPP"
    )
    assert (
        format_label(_article("312.0", "StPO", "de", "429"), "1", "c")
        == "Art. 429 Abs. 1 lit. c StPO"
    )
    assert (
        format_label(_article("312.0", "CPP", "it", "429"), "1", "c")
        == "Art. 429 cpv. 1 lett. c CPP"
    )
    assert (
        format_label(_article("0.101", "CEDH", "fr", "5"), "5")
        == "Art. 5 par. 5 CEDH"
    )
    assert (
        format_label(_article("0.101", "EMRK", "de", "5"), "5")
        == "Art. 5 Ziff. 5 EMRK"
    )
    assert format_label(_article("311.0", "CP", "fr", "51")) == "Art. 51 CP"


@pytest.mark.parametrize(
    ("text", "act"),
    [
        ("art. 6 Convention de Lugano", "Convention de Lugano"),
        (
            "art. 3 Convention contre la torture",
            "Convention contre la torture",
        ),
        ("art. 5 de la Convention de La Haye", "Convention de La Haye"),
        ("Article 5 § 5 of the Convention", "Convention"),
        ("art. 10 Cst./GE", "Cst./GE"),
        ("art. 10 Cst.-VD", "Cst.-VD"),
        ("Art. 11 KV/ZH", "KV/ZH"),
        ("art. 12 de la loi sur la police", "loi sur la police"),
    ],
)
def test_other_conventions_and_cantonal_constitutions_stay_distinct(
    text: str, act: str
) -> None:
    reference = parse_reference(text)
    assert reference is not None
    assert reference.act == act


def test_each_group_of_articles_keeps_its_own_act() -> None:
    assert _parts("art. 8 CEDH et 13 Cst.") == [
        ("CEDH", "8", "", ""),
        ("Cst.", "13", "", ""),
    ]
    assert _parts("Art. 8 EMRK und Art. 13 BV") == [
        ("CEDH", "8", "", ""),
        ("Cst.", "13", "", ""),
    ]
    assert _parts("art. 429 CPP, 51 CP") == [
        ("CPP", "429", "", ""),
        ("CP", "51", "", ""),
    ]


def test_partially_parsed_references_are_detected() -> None:
    assert is_fully_parsed("art. 429 al. 1 let. c CPP")
    assert not is_fully_parsed("art. 429 CPP et art. 999")
    assert not is_fully_parsed("art. 12. Le recourant")


def test_find_references_in_prose() -> None:
    text = (
        "Selon l'art. 429 al. 1 let. c CPP [L1], le prévenu a droit à une "
        "réparation. Voir l'art. 12. Le recourant invoque les art. 8 CEDH "
        "et 13 Cst. ainsi que l'Art. 5 Abs. 5 EMRK."
    )
    found = find_references(text)
    assert [f.text for f in found] == [
        "art. 429 al. 1 let. c CPP",
        "art. 8 CEDH et 13 Cst.",
        "Art. 5 Abs. 5 EMRK",
    ]
    assert text[found[0].start : found[0].end] == found[0].text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "art. 429 al. 1 et 2 CPP",
            [("CPP", "429", "1", ""), ("CPP", "429", "2", "")],
        ),
        (
            "Art. 336 Abs. 1-3 OR",
            [
                ("CO", "336", "1", ""),
                ("CO", "336", "2", ""),
                ("CO", "336", "3", ""),
            ],
        ),
        (
            "art. 429 al. 1 let. a, b et c CPP",
            [
                ("CPP", "429", "1", "a"),
                ("CPP", "429", "1", "b"),
                ("CPP", "429", "1", "c"),
            ],
        ),
        (
            "art. 429 al. 1, al. 2 CPP",
            [("CPP", "429", "1", ""), ("CPP", "429", "2", "")],
        ),
        (
            "Art. 337c Abs. 1 i.V.m. Art. 337 OR",
            [("CO", "337c", "1", ""), ("CO", "337", "", "")],
        ),
        (
            "art. 271 en relation avec art. 271a CO",
            [("CO", "271", "", ""), ("CO", "271a", "", "")],
        ),
        (
            "art. 82 cpv. 1 in combinato disposto con art. 80 LEF",
            [("LP", "82", "1", ""), ("LP", "80", "", "")],
        ),
        (
            "Article 5 § 5 read with Article 5 § 1 ECHR",
            [("CEDH", "5", "5", ""), ("CEDH", "5", "1", "")],
        ),
    ],
)
def test_lists_ranges_and_joint_references(
    text: str, expected: list[tuple[str, str, str, str]]
) -> None:
    assert _parts(text) == expected
