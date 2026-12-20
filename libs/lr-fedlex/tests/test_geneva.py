"""Geneva acts: rsGE numbers, the catalogue, designations, documents."""

from __future__ import annotations

import pytest

from lr_contracts import StatuteParagraph
from lr_fedlex import (
    GENEVA_ACTS,
    GenevaAct,
    ParsedArticle,
    geneva_act_designation,
    geneva_act_entry,
    geneva_article_document,
    geneva_catalogue,
    geneva_kind,
    index_mapping,
    is_geneva_designation,
    normalize_rsge_number,
    rsge_slug,
    rsge_url,
    split_canton,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("E 4 10", "E 4 10"),
        ("e4 10", "E 4 10"),
        ("E410", "E 4 10"),
        ("rsGE E 4 10", "E 4 10"),
        ("RSG E 4 10", "E 4 10"),
        ("E 4 10.03", "E 4 10.03"),
        ("E 4 10.3", "E 4 10.03"),
        ("B 5 05.01", "B 5 05.01"),
        ("312.0", None),
        ("LPA", None),
        ("Z 4 10", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize_rsge_number(value: object, expected: str | None) -> None:
    assert normalize_rsge_number(value) == expected


def test_slug_and_url_follow_silgeneve() -> None:
    assert rsge_slug("E 4 10") == "e4_10"
    assert rsge_slug("E 4 10.03") == "e4_10p03"
    assert rsge_url("B 5 05.01") == (
        "https://silgeneve.ch/legis/data/rsg_b5_05p01.htm"
    )
    with pytest.raises(ValueError):
        rsge_slug("312.0")


def test_catalogue_lists_distinct_numbers_and_abbreviations() -> None:
    numbers = [act.number for act in GENEVA_ACTS]
    assert len(numbers) == len(set(numbers))
    assert all(normalize_rsge_number(n) == n for n in numbers)
    abbreviations = [
        a.casefold() for act in GENEVA_ACTS for a in act.all_abbreviations
    ]
    assert len(abbreviations) == len(set(abbreviations))
    # Every act of the rsGE table, the curated ones first with their
    # aliases: the LTPH (E 3 10) is in no curated list.
    catalogue = geneva_catalogue()
    assert len(catalogue) > 800
    assert [act.number for act in list(catalogue)[: len(GENEVA_ACTS)]] == [
        act.number for act in GENEVA_ACTS
    ]
    assert catalogue.find("LTPH").number == "E 3 10"
    assert catalogue.find("LaLEI").number == "F 2 10"


@pytest.mark.parametrize(
    ("designation", "number"),
    [
        ("LaCP", "E 4 10"),
        ("lacp", "E 4 10"),
        ("LPA", "E 5 10"),
        ("LREC", "A 2 40"),
        ("Cst-GE", "A 2 00"),
        ("E 4 10.03", "E 4 10.03"),
        ("rsGE E 5 10", "E 5 10"),
        ("LaLEI", "F 2 10"),
    ],
)
def test_catalogue_finds_acts(designation: str, number: str) -> None:
    act = geneva_catalogue().find(designation)
    assert act is not None and act.number == number


def test_bare_abbreviation_of_a_marked_act_needs_the_marker() -> None:
    catalogue = geneva_catalogue()
    assert catalogue.find("Cst.") is None
    found = catalogue.find("Cst.", marked=True)
    assert found is not None and found.abbreviation == "Cst-GE"


@pytest.mark.parametrize(
    ("designation", "expected"),
    [
        ("LPA/GE", ("LPA", "GE")),
        ("LPA-GE", ("LPA", "GE")),
        ("LPA GE", ("LPA", "GE")),
        ("LPA (GE)", ("LPA", "GE")),
        ("Cst./GE", ("Cst.", "GE")),
        ("Cst-GE", ("Cst", "GE")),
        ("LPA genevoise", ("LPA", "GE")),
        ("Cst. gen.", ("Cst.", "GE")),
        ("LPers/VD", ("LPers", "VD")),
        ("LPA cant.", ("LPA", "")),
        ("LPA", ("LPA", None)),
        ("LGE", ("LGE", None)),
        ("loi sur la police", ("loi sur la police", None)),
    ],
)
def test_split_canton(
    designation: str, expected: tuple[str, str | None]
) -> None:
    assert split_canton(designation) == expected


@pytest.mark.parametrize(
    ("designation", "number"),
    [
        ("E 5 10", "E 5 10"),
        ("LPA/GE", "E 5 10"),
        ("LPA-GE", "E 5 10"),
        ("Cst./GE", "A 2 00"),
        ("Cst-GE", "A 2 00"),
        ("LaCP genevoise", "E 4 10"),
        ("LPA", None),
        ("LPers/VD", None),
        ("CPP", None),
    ],
)
def test_geneva_act_designation(designation: str, number: str | None) -> None:
    act = geneva_act_designation(designation)
    assert (act.number if act else None) == number


def test_is_geneva_designation_needs_a_number_or_a_marker() -> None:
    assert is_geneva_designation("E 4 10")
    assert is_geneva_designation("LXYZ/GE")
    assert not is_geneva_designation("LPA")
    assert not is_geneva_designation("312.0")
    assert not is_geneva_designation("LPers/VD")


def test_kind_from_the_title() -> None:
    assert (
        geneva_kind("Constitution de la République et canton de Genève")
        == "act"
    )
    assert geneva_kind("Loi sur la police") == "act"
    assert geneva_kind("Règlement fixant le tarif des frais") == "ordinance"
    assert geneva_kind("Concordat sur les entreprises de sécurité") == "other"


def test_article_document_fits_the_statute_mapping() -> None:
    act = GenevaAct("E 5 10", "LPA", "Loi sur la procédure administrative")
    article = ParsedArticle(
        article="62",
        eid="",
        heading="Délai de recours",
        paragraphs=(
            StatuteParagraph(
                "1",
                "Le délai de recours est de :",
                (("a", "30 jours s'il s'agit d'une décision finale;"),),
            ),
        ),
        section_path=("Titre IV Procédure de recours en général",),
    )
    document = geneva_article_document(
        act, article, version_date="2025-06-01", version_articles=113
    )
    assert set(document) == set(index_mapping()["mappings"]["properties"])
    assert document["sr"] == "E 5 10"
    assert document["lang"] == "fr"
    assert document["act_abbrs"] == ["LPA"]
    assert document["act_kind"] == "act"
    assert document["url"] == "https://silgeneve.ch/legis/data/rsg_e5_10.htm"
    assert document["valid_until"] == ""
    assert document["text"] == (
        "1 Le délai de recours est de : a. 30 jours s'il s'agit d'une "
        "décision finale;"
    )
    assert document["act_entry"] == geneva_act_entry(act)


def test_entry_fingerprint_follows_the_entry() -> None:
    act = GenevaAct("E 5 10", "LPA", "Loi sur la procédure administrative")
    renamed = GenevaAct(
        "E 5 10", "LPA", "Loi sur la procédure administrative", ("LPA-GE",)
    )
    assert geneva_act_entry(act) != geneva_act_entry(renamed)
