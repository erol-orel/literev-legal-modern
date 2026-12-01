# The tests quote French court texts verbatim (typographic apostrophes).
# ruff: noqa: RUF001
"""Tests for case names, article labels and citations."""

from __future__ import annotations

import dataclasses
import datetime

from typing import Any, Callable

import pytest

from lr_echr.citation import (
    CaseName,
    article_label,
    case_name,
    format_application_numbers,
    format_citation,
    format_date,
    most_specific_articles,
    respondent_name,
    title_case_name,
)
from lr_echr.records import HudocRecord
from lr_echr.text import html_to_text


def record_from(
    rows: dict[str, dict[str, Any]], itemid: str, **columns: str
) -> HudocRecord:
    return HudocRecord.from_columns({**rows[itemid], **columns})


# -- dates and numbers ------------------------------------------------------


@pytest.mark.parametrize(
    "day, language, expected",
    [
        (datetime.date(2021, 1, 12), "fr", "12 janvier 2021"),
        (datetime.date(2021, 7, 1), "fr", "1er juillet 2021"),
        (datetime.date(2010, 8, 31), "fr", "31 août 2010"),
        (datetime.date(2021, 1, 12), "en", "12 January 2021"),
        (datetime.date(2021, 7, 1), "en", "1 July 2021"),
    ],
)
def test_format_date(day: datetime.date, language: str, expected: str) -> None:
    assert format_date(day, language) == expected


@pytest.mark.parametrize(
    "numbers, language, expected",
    [
        ((), "fr", ""),
        (("12345/19",), "fr", "n° 12345/19"),
        (("12345/19",), "en", "no. 12345/19"),
        (("1/19", "2/20"), "fr", "nos 1/19 et 2/20"),
        (("1/19", "2/20"), "en", "nos. 1/19 and 2/20"),
        (("1/19", "2/20", "3/21"), "fr", "nos 1/19 et 2 autres"),
        (("1/19", "2/20", "3/21"), "en", "nos. 1/19 and 2 others"),
    ],
)
def test_format_application_numbers(
    numbers: tuple[str, ...], language: str, expected: str
) -> None:
    assert format_application_numbers(numbers, language) == expected


def test_format_application_numbers_can_list_more() -> None:
    assert (
        format_application_numbers(
            ("1/19", "2/20", "3/21"), "en", max_listed=3
        )
        == "nos. 1/19, 2/20 and 3/21"
    )


@pytest.mark.parametrize(
    "codes, language, expected",
    [
        (("CHE",), "fr", "Suisse"),
        (("CHE",), "en", "Switzerland"),
        (("CHE", "ITA"), "fr", "Suisse et Italie"),
        (("CHE", "ITA"), "en", "Switzerland and Italy"),
        (("GBR",), "en", "the United Kingdom"),
        (("AUT", "BEL", "CHE"), "fr", "Autriche et autres"),
        (("AUT", "BEL", "CHE"), "en", "Austria and Others"),
        (("XXX",), "fr", ""),
        ((), "fr", ""),
    ],
)
def test_respondent_name(
    codes: tuple[str, ...], language: str, expected: str
) -> None:
    assert respondent_name(codes, language) == expected


# -- names ------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, language, expected",
    [
        ("ROUX", "fr", "Roux"),
        ("ALONSO RADESCA AND OTHERS", "en", "Alonso Radesca and Others"),
        ("BELLI ET ARQUIER-MARTINEZ", "fr", "Belli et Arquier-Martinez"),
        (
            "LIGUE DES MUSULMANS DE SUISSE ET AUTRES",
            "fr",
            "Ligue des Musulmans de Suisse et autres",
        ),
        ("NAÏT-LIMAN", "fr", "Naït-Liman"),
        ("E.L., R.L. AND J.O.-L.", "en", "E.L., R.L. and J.O.-L."),
        ("A.P., M.P. AND T.P.", "en", "A.P., M.P. and T.P."),
        ("X.", "fr", "X."),
        ("Y AND OTHERS", "en", "Y and Others"),
        ("J.M", "en", "J.M"),
        (
            "VEREIN GEGEN TIERFABRIKEN SCHWEIZ (VgT)",
            "fr",
            "Verein gegen Tierfabriken Schweiz (VgT)",
        ),
        (
            "SOCIÉTÉ SUISSE DE RADIODIFFUSION ET TÉLÉVISION (SSR) AND OTHERS",
            "en",
            "Société Suisse de Radiodiffusion et Télévision (SSR) and Others",
        ),
        (
            "AL-DULIMI AND MONTANA MANAGEMENT INC.",
            "en",
            "Al-Dulimi and Montana Management Inc.",
        ),
        (
            "SCHWEIZERISCHE RADIO- UND FERNSEHGESELLSCHAFT ET PUBLISUISSE SA",
            "fr",
            "Schweizerische Radio- und Fernsehgesellschaft et Publisuisse SA",
        ),
        (
            "COMMUNAUTÉ GENEVOISE D'ACTION SYNDICALE (CGAS)",
            "fr",
            "Communauté Genevoise d'Action Syndicale (CGAS)",
        ),
        ("D'ALMEIDA", "fr", "D'Almeida"),
        ("MCCANN", "en", "McCann"),
        ("VON HANNOVER", "en", "Von Hannover"),
        (
            "STIFTUNG GIESSBACH DEM SCHWEIZERVOLK",
            "fr",
            "Stiftung Giessbach dem Schweizervolk",
        ),
        ("Mouvement raëlien suisse", "fr", "Mouvement raëlien suisse"),
        ("F.S.J. AND 22 OTHERS", "en", "F.S.J. and 22 Others"),
    ],
)
def test_title_case_name(raw: str, language: str, expected: str) -> None:
    assert title_case_name(raw, language) == expected


@pytest.mark.parametrize(
    "docname, language, respondent, expected",
    [
        ("AFFAIRE ROUX c. SUISSE", "FRE", "CHE", "Roux c. Suisse"),
        ("CASE OF ROUX v. SWITZERLAND", "ENG", "CHE", "Roux v. Switzerland"),
        ("CLAVIEN c. SUISSE", "FRE", "CHE", "Clavien c. Suisse"),
        (" Z.S. c. SUISSE", "FRE", "CHE", "Z.S. c. Suisse"),
        ("MARTY contre la SUISSE", "FRE", "CHE", "Marty c. Suisse"),
        ("SCHENK C. SUISSE", "FRE", "CHE", "Schenk c. Suisse"),
        (
            "AFFAIRE I.L. c. SUISSE (N° 2)",
            "FRE",
            "CHE",
            "I.L. c. Suisse (n° 2)",
        ),
        (
            "CASE OF EMRE v. SWITZERLAND (No. 2) [Extracts]",
            "ENG",
            "CHE",
            "Emre v. Switzerland (no. 2)",
        ),
        (
            "CASE OF RUIZ RIVERA v. SWITZERLAND [Extracts]",
            "ENG",
            "CHE",
            "Ruiz Rivera v. Switzerland",
        ),
        (
            "AFFAIRE BUCHS c. SUISSE – [Traduction française] par O. Bleicker",
            "FRE",
            "CHE",
            "Buchs c. Suisse",
        ),
        (
            "CASE OF SCHULER-ZGRAGGEN v. SWITZERLAND (ARTICLE 50)",
            "ENG",
            "CHE",
            "Schuler-Zgraggen v. Switzerland (Article 50)",
        ),
        (
            "AFFAIRE SCHULER-ZGRAGGEN c. SUISSE (ARTICLE 50)",
            "FRE",
            "CHE",
            "Schuler-Zgraggen c. Suisse (article 50)",
        ),
        (
            "E.T. AND N.T. v. SWITZERLAND AND ITALY",
            "ENG",
            "CHE;ITA",
            "E.T. and N.T. v. Switzerland and Italy",
        ),
        (
            "M.M. c. SUISSE ET ITALIE",
            "FRE",
            "CHE;ITA",
            "M.M. c. Suisse et Italie",
        ),
        ("A. ; M. contre la SUISSE", "FRE", "CHE", "A. et M. c. Suisse"),
        ("W. ; K. v. SWITZERLAND", "ENG", "CHE", "W. and K. v. Switzerland"),
        (
            "BRAND AND 22 OTHERS v. SWITZERLAND ; BÖTSCHI AND 12 OTHERS v. "
            "SWITZERLAND",
            "ENG",
            "CHE",
            "Brand and 22 Others v. Switzerland",
        ),
        ("X. v. SWITZERLAND", "ENG", "", "X. v. Switzerland"),
        ("X. v. THE UNITED KINGDOM", "ENG", "", "X. v. United Kingdom"),
    ],
)
def test_case_name_from_docname(
    rows: dict[str, dict[str, Any]],
    docname: str,
    language: str,
    respondent: str,
    expected: str,
) -> None:
    record = record_from(
        rows,
        "001-177720",
        docname=docname,
        languageisocode=language,
        respondent=respondent,
    )
    assert case_name(record).render(record.language) == expected


def test_case_name_prefers_the_spelling_in_the_judgment(
    rows: dict[str, dict[str, Any]],
) -> None:
    record = record_from(
        rows,
        "001-231077",
        docname="AFFAIRE MOUVEMENT RAËLIEN SUISSE c. SUISSE",
    )
    text = (
        "ARRÊT\n\nEn l’affaire Mouvement raëlien suisse c. Suisse,\n\nLa Cour"
    )
    assert case_name(record, text).applicants == "Mouvement raëlien suisse"
    # Without the text, the HUDOC title is title-cased.
    assert case_name(record).applicants == "Mouvement Raëlien Suisse"


def test_case_name_ignores_an_opening_line_for_another_case(
    rows: dict[str, dict[str, Any]],
) -> None:
    record = record_from(rows, "001-253455")
    text = "In the case of Dupont v. Switzerland,\n\nThe Court"
    assert case_name(record, text).applicants == "Roux"


def test_case_name_from_fixture_texts(
    records: dict[str, HudocRecord], load_html: Callable[[str], str]
) -> None:
    text = html_to_text(load_html("001-253228_alonso_radesca_eng.html.txt"))
    name = case_name(records["001-253228"], text)
    assert name == CaseName("Alonso Radesca and Others", "Switzerland")
    text = html_to_text(load_html("001-231077_il2_fre.html.txt"))
    name = case_name(records["001-231077"], text)
    assert name == CaseName("I.L.", "Suisse", "(n° 2)")


# -- articles ---------------------------------------------------------------


@pytest.mark.parametrize(
    "code, language, expected",
    [
        ("5", "fr", "art. 5 CEDH"),
        ("5-5", "fr", "art. 5 § 5 CEDH"),
        ("5-1-c", "fr", "art. 5 § 1 let. c CEDH"),
        ("5-1-c", "en", "Art. 5 § 1 (c) ECHR"),
        ("P1-1", "fr", "art. 1 Prot. n° 1 CEDH"),
        ("P1-1", "en", "Art. 1 of Protocol No. 1 to the ECHR"),
        ("P7-4-1", "en", "Art. 4 § 1 of Protocol No. 7 to the ECHR"),
        ("13+5-4", "fr", "art. 13 en relation avec l'art. 5 § 4 CEDH"),
        ("14+8", "en", "Art. 14 in conjunction with Art. 8 ECHR"),
        ("weird", "en", "weird"),
    ],
)
def test_article_label(code: str, language: str, expected: str) -> None:
    assert article_label(code, language) == expected


def test_most_specific_articles() -> None:
    assert most_specific_articles(
        ["35", "35-3-a", "11", "11-1", "11-2", "41", "5", "5-1", "5-1-c"]
    ) == ["35-3-a", "11-1", "11-2", "41", "5-1-c"]
    assert most_specific_articles(["5", "5", "", "50"]) == ["5", "50"]


# -- citations --------------------------------------------------------------


def test_citations_of_the_recorded_documents(
    records: dict[str, HudocRecord],
) -> None:
    expected = {
        "001-253732": "Roux c. Suisse, n° 45008/22, 12 novembre 2026",
        "001-253455": "Roux v. Switzerland, no. 45008/22, 12 November 2026",
        "001-253228": (
            "Alonso Radesca and Others v. Switzerland, nos. 38204/19 and "
            "2 others, 5 November 2026"
        ),
        "001-231077": "I.L. c. Suisse (n° 2), n° 36609/16, 20 février 2024",
        "001-99817": (
            "Neulinger and Shuruk v. Switzerland [GC], no. 41615/07, "
            "6 July 2010"
        ),
        "001-177720": (
            "Clavien c. Suisse (déc.), n° 16730/15, 12 septembre 2017"
        ),
        "001-24341": (
            "P.S. c. Suisse, n° 12425/86, décision de la Commission du "
            "2 avril 1990"
        ),
        "001-87911": (
            "K. W. c. Suisse, n° 26382/95, décision de la Commission du "
            "3 décembre 1997"
        ),
    }
    for itemid, citation in expected.items():
        record = records[itemid]
        assert format_citation(record, case_name(record)) == citation


def test_citation_of_a_grand_chamber_decision_and_two_applications(
    rows: dict[str, dict[str, Any]],
) -> None:
    record = record_from(
        rows,
        "001-177720",
        doctypebranch="GRANDCHAMBER",
        appno="1/19;2/20",
        languageisocode="ENG",
        docname="DUPONT v. SWITZERLAND",
        kpdate="2021-07-01T00:00:00",
    )
    assert format_citation(record, case_name(record)) == (
        "Dupont v. Switzerland (dec.) [GC], nos. 1/19 and 2/20, 1 July 2021"
    )


def test_citation_of_an_english_commission_decision_without_number(
    rows: dict[str, dict[str, Any]],
) -> None:
    record = record_from(
        rows,
        "001-24341",
        languageisocode="ENG",
        docname="S. v. SWITZERLAND",
        appno="",
    )
    assert format_citation(record, case_name(record)) == (
        "S. v. Switzerland, Commission decision of 2 April 1990"
    )


def test_citation_without_date(rows: dict[str, dict[str, Any]]) -> None:
    record = dataclasses.replace(
        record_from(rows, "001-253455"), decision_date=None
    )
    assert format_citation(record, case_name(record)) == (
        "Roux v. Switzerland, no. 45008/22"
    )
    commission = dataclasses.replace(
        record_from(rows, "001-24341"), decision_date=None
    )
    assert format_citation(commission, case_name(commission)) == (
        "P.S. c. Suisse, n° 12425/86, décision de la Commission"
    )
