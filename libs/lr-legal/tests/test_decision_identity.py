"""Tests for matching one decision across sources.

The headers are the first lines of real Geneva decisions published on
entscheidsuche.ch (December 2026), whitespace shortened.
"""

from __future__ import annotations

import pytest

from lr_legal import (
    DecisionRecord,
    decision_number,
    duplicate_groups,
    find_decision_number,
    identity_keys,
    number_variants,
    same_decision,
)

# GE_CJ_007_A-4561-2025_2026-11-06: a two-digit year after the case number.
DCSO_HEADER = (
    "R E P U B L I Q U E   E T \n\nCANTON DE GENEVE \n\n"
    "P O U V O I R  J U D I C I A I R E \n\nA/4561/2025-CS DCSO/868/26 \n\n"
    "DECISION \n\nDE LA COUR DE JUSTICE \n\nChambre de surveillance \n\n"
    "Demande de nouvelle expertise (A/4561/2025-CS) formée en date du "
    "22 décembre 2025"
)
# GE_CJ_007_A-3970-2008_2009-01-29: the number before any case number.
OLD_DCSO_HEADER = (
    "REPUBLIQUE ET \n\nCANTON DE GENEVE \n\nPOUVOIR JUDICIAIRE \n\n"
    "DCSO/36/09 \n\nLe recours en matière civile au sens de l'art. 72 al. 2 "
    "let. a de la loi sur le Tribunal fédéral"
)
# GE_TAPI_001_A-1963-2020_2021-03-29: a subject code in between.
TAPI_HEADER = (
    "CANTON DE GENÈVE \n\nP O U V O I R  J U D I C I A I R E \n\n"
    "A/1963/2020 ICC/IFD JTAPI/323/2021 \n\nJUGEMENT \n\n"
    "DU TRIBUNAL ADMINISTRATIF \n\nDE PREMIÈRE INSTANCE"
)
# GE_CJ_009_P-16296-2020_2022-05-12: an ordinance citing a judgment of the
# same chamber further down.
OARP_HEADER = (
    "REPUBLIQUE ET \n\nCANTON DE GENEVE \n\nPOUVOIR JUDICIAIRE \n\n"
    "P/16296/2020 OARP/19/2022 \n\nCOUR DE JUSTICE \n\n"
    "Chambre pénale d'appel et de révision \n\nOrdonnance du 12 mai 2022 "
    "\n\nVu le dossier de la procédure, notamment l'arrêt AARP/98/2022 du "
    "8 avril 2022"
)
# GE_CJ_003_C-15795-2005_2007-07-17: the number in parentheses.
CAPH_HEADER = (
    "RÉPUBLIQUE ET CANTON DE GENÈVE Juridiction des prud'hommes \n "
    "Cause n° C/15795/2005 - 3 \n\nPOUVOIR  JUDICIAIRE * COUR D'APPEL* \n "
    "(CAPH/115/2007) \n\nT___"
)
# GE_CJ_002_C-15548-2025_2025-10-16 (shortened): the lower court's number
# and a later ruling of the chamber after the chamber's own number.
SOMMAIRES_HEADER = (
    "POUVOIR JUDICIAIRE \n\nC/15548/2025 ACJC/1444/2025 \n\nARRÊT \n\n"
    "DE LA COUR DE JUSTICE \n\nChambre civile \n\n"
    "Appel d'un jugement rendu par le Tribunal de première instance "
    "(JTPI/12224/2025), voir aussi ACJC/1256/2025"
)


@pytest.mark.parametrize(
    ("reference", "expected"),
    [
        ("ATA/975/2025", "ATA/975/2025"),
        ("ATA/0975/2025", "ATA/975/2025"),
        (" ATAS / 1030 / 2014 ", "ATAS/1030/2014"),
        ("DCSO/868/26", "DCSO/868/2026"),
        ("DCSO/526/06", "DCSO/526/2006"),
        ("DCSO/1/99", "DCSO/1/1999"),
        ("A/1951/2013", None),
        ("AC/730/2026", None),
        ("6B_1374/2021", None),
        ("ATF 143 IV 339", None),
        ("ATA/975/2025-FORMA", None),
        ("", None),
    ],
)
def test_decision_numbers_are_normalised(
    reference: str, expected: str | None
) -> None:
    assert decision_number(reference) == expected


def test_number_variants_cover_both_year_forms() -> None:
    assert number_variants("DCSO/868/26") == ("DCSO/868/2026", "DCSO/868/26")
    assert number_variants("ATA/975/2025") == ("ATA/975/2025", "ATA/975/25")
    assert number_variants("A/1951/2013") == ()


@pytest.mark.parametrize(
    ("header", "series", "case", "year", "expected"),
    [
        (DCSO_HEADER, ("DCSO",), "A/4561/2025", 2026, "DCSO/868/26"),
        (OLD_DCSO_HEADER, ("DCSO",), "A/3970/2008", 2009, "DCSO/36/09"),
        (TAPI_HEADER, ("JTAPI",), "A/1963/2020", 2021, "JTAPI/323/2021"),
        (OARP_HEADER, ("AARP", "OARP"), "P/16296/2020", 2022, "OARP/19/2022"),
        (CAPH_HEADER, ("ACJC", "CAPH"), "C/15795/2005", 2007, "CAPH/115/2007"),
        (SOMMAIRES_HEADER, ("ACJC",), "C/15548/2025", 2025, "ACJC/1444/2025"),
        (SOMMAIRES_HEADER, ("ACJC",), "C/15548/2025", None, "ACJC/1444/2025"),
    ],
)
def test_finds_the_courts_own_number_in_the_header(
    header: str,
    series: tuple[str, ...],
    case: str,
    year: int | None,
    expected: str,
) -> None:
    found = find_decision_number(header, series, cases=[case], year=year)
    assert found == expected


def test_lower_court_numbers_are_not_the_decisions_own() -> None:
    found = find_decision_number(
        TAPI_HEADER, ("ATA",), cases=["A/1963/2020"], year=2021
    )
    assert found is None


def test_a_cited_number_of_another_year_is_skipped() -> None:
    header = "A/304/2001-TPE du 5 février 2002, voir l'ATA/12/1998 rendu"
    found = find_decision_number(
        header, ("ATA",), cases=["A/304/2001"], year=2002
    )
    assert found is None


def test_a_number_cited_below_the_header_is_not_the_decisions_own() -> None:
    # Without the ordinance's own number, the judgment its « Vu … » line
    # cites (same chamber, same year) is not taken: it is not on the line
    # of the case number.
    header = OARP_HEADER.replace("OARP/19/2022", "")
    found = find_decision_number(
        header, ("AARP", "OARP"), cases=["P/16296/2020"], year=2022
    )
    assert found is None
    # Nor is a number on the line of another case.
    found = find_decision_number(
        TAPI_HEADER, ("JTAPI",), cases=["A/1/2020"], year=2021
    )
    assert found is None


def test_only_the_head_of_the_text_is_read() -> None:
    text = "x" * 1200 + "\nA/1/2025 ATA/12/2025"
    found = find_decision_number(text, ("ATA",), cases=["A/1/2025"], year=2025)
    assert found is None


def test_identity_keys_of_a_number_and_a_case() -> None:
    keys = identity_keys(
        ["ATAS/1030/2014", "A/1951/2013", "Genève — Chambre administrative"],
        canton="ge",
        decision_date="2014-09-29T00:00:00",
    )
    assert keys == {
        "GE|no|ATAS/1030/2014",
        "GE|case|ATAS|a/1951/2013|2014-09-29",
    }


def test_a_case_number_counts_within_the_series_of_its_court() -> None:
    # Without a decision number, the series comes from the source.
    keys = identity_keys(
        ["A/1951/2013"],
        canton="GE",
        decision_date="2014-09-29",
        series=("ATAS",),
    )
    assert keys == {"GE|case|ATAS|a/1951/2013|2014-09-29"}
    # A decision number gives its own series, whatever the source says.
    keys = identity_keys(
        ["ATA/1/2014", "A/1951/2013"],
        canton="GE",
        decision_date="2014-09-29",
        series=("ATAS",),
    )
    assert keys == {"GE|no|ATA/1/2014", "GE|case|ATA|a/1951/2013|2014-09-29"}
    # Neither: a case number alone identifies no decision.
    keys = identity_keys(
        ["A/1951/2013"], canton="GE", decision_date="2014-09-29"
    )
    assert keys == frozenset()


def test_a_case_number_needs_a_date() -> None:
    keys = identity_keys(
        ["A/1951/2013"], canton="GE", decision_date=None, series=("ATAS",)
    )
    assert keys == frozenset()
    assert identity_keys(["DCSO/36/09"], canton="GE", decision_date=None) == {
        "GE|no|DCSO/36/2009"
    }


def test_same_decision_by_number_or_by_case_on_its_day() -> None:
    chamber = identity_keys(
        ["ATAS/1030/2014", "A/1951/2013"],
        canton="GE",
        decision_date="2014-09-29",
    )
    by_case = identity_keys(
        ["A/1951/2013"],
        canton="GE",
        decision_date="2014-09-29",
        series=("ATAS",),
    )
    by_number = identity_keys(
        ["ATAS/1030/2014"], canton="GE", decision_date="2014-09-30"
    )
    other_day = identity_keys(
        ["A/1951/2013"],
        canton="GE",
        decision_date="2014-10-01",
        series=("ATAS",),
    )
    other_canton = identity_keys(
        ["ATAS/1030/2014"], canton="VD", decision_date="2014-09-29"
    )
    assert same_decision(chamber, by_case)
    assert same_decision(chamber, by_number)
    assert not same_decision(chamber, other_day)
    assert not same_decision(chamber, other_canton)


def test_two_numbers_of_one_case_and_day_are_two_decisions() -> None:
    merits = identity_keys(
        ["ACJC/10/2025", "C/1/2025"], canton="GE", decision_date="2025-01-08"
    )
    costs = identity_keys(
        ["ACJC/11/2025", "C/1/2025"], canton="GE", decision_date="2025-01-08"
    )
    # They share the case key of the series, not the decision number.
    assert merits & costs
    assert not same_decision(merits, costs)


# The series each source numbers in, as its registry tells (ge_tp: none).
SERIES = {
    "ge_cj_014": ("ATAS",),
    "ge_cj_015": ("ACST",),
    "ge_tapi": ("JTAPI",),
    "ge_tp": (),
}


def _record(
    source: str,
    *references: str,
    richness: int = 1,
    level: str = "cantonal",
    day: str = "2014-09-29",
) -> DecisionRecord:
    return DecisionRecord(
        source=source,
        level=level,
        keys=identity_keys(
            references,
            canton="GE",
            decision_date=day,
            series=SERIES.get(source, ()),
        ),
        richness=richness,
    )


def test_duplicates_are_grouped_richest_first() -> None:
    records = [
        _record("ge_cj_014", "A/1951/2013", richness=3),
        _record(
            "chambre_administrative",
            "ATAS/1030/2014",
            "A/1951/2013",
            richness=6,
        ),
        _record("ge_cj_014", "A/2000/2013", richness=3),
        _record(
            "chambre_administrative", "ATAS/7/2014", "A/2000/2013", richness=6
        ),
    ]
    assert duplicate_groups(records) == [[1, 0], [3, 2]]


def test_the_instances_of_one_case_on_one_day_stay_apart() -> None:
    # The TAPI's judgment and the Chambre administrative's ruling in one
    # case on one day: the case number follows the case on appeal.
    tapi_and_ata = [
        _record("ge_tapi", "A/1963/2025", day="2025-06-10"),
        _record(
            "chambre_administrative",
            "ATA/600/2025",
            "A/1963/2025",
            richness=6,
            day="2025-06-10",
        ),
    ]
    assert duplicate_groups(tapi_and_ata) == []
    # The Tribunal pénal's judgment (no number, no series) and the Chambre
    # pénale de recours' ruling in one P/ case on one day.
    tp_and_acpr = [
        _record("ge_tp", "P/12938/2025", day="2026-05-04"),
        _record(
            "chambre_penale",
            "ACPR/100/2025",
            "P/12938/2025",
            richness=6,
            day="2026-05-04",
        ),
    ]
    assert duplicate_groups(tp_and_acpr) == []


def test_records_of_one_source_or_of_other_levels_stay_apart() -> None:
    records = [
        _record("chambre_civile", "ACJC/1/2025"),
        _record("chambre_civile", "ACJC/1/2025"),
        _record("bundesgericht", "ACJC/1/2025", level="federal"),
    ]
    assert duplicate_groups(records) == []


def test_a_group_takes_one_record_per_source() -> None:
    records = [
        _record(
            "chambre_administrative", "ATAS/1/2014", "A/1/2014", richness=5
        ),
        _record("ge_cj_014", "A/1/2014"),
        _record("ge_cj_014", "ATAS/1/2014"),
    ]
    assert duplicate_groups(records) == [[0, 1]]


def test_a_group_never_mixes_two_decision_numbers() -> None:
    records = [
        _record("ge_cj_014", "A/1/2014", richness=5),
        _record("chambre_administrative", "ATAS/1/2014", "A/1/2014"),
        _record("ge_cj_015", "ATAS/9/2014", "A/1/2014"),
    ]
    assert duplicate_groups(records) == [[0, 1]]


def test_ties_keep_the_first_record() -> None:
    records = [
        _record("ge_cj_014", "ATAS/1/2014"),
        _record("chambre_administrative", "ATAS/1/2014"),
    ]
    assert duplicate_groups(records) == [[0, 1]]
