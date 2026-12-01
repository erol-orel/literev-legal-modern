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
    applicants_from_header,
    article_label,
    case_name,
    format_application_numbers,
    format_citation,
    format_date,
    most_specific_articles,
    publication_reference,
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
        ("X. v. THE UNITED KINGDOM", "ENG", "", "X. v. the United Kingdom"),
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
            "K.W. c. Suisse, n° 26382/95, décision de la Commission du "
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


# -- names from the HUDOC title (reviewer probes) ----------------------------


@pytest.mark.parametrize(
    "docname, respondent, language, expected",
    [
        # Several respondents: the order and spelling of the title, not the
        # alphabetical ISO codes.
        (
            "AFFAIRE KÜÇÜK c. TURQUIE ET SUISSE",
            "CHE;TUR",
            "FRE",
            "Küçük c. Turquie et Suisse",
        ),
        (
            "E.T. AND N.T. v. SWITZERLAND AND ITALY",
            "ITA;CHE",
            "ENG",
            "E.T. and N.T. v. Switzerland and Italy",
        ),
        (
            "BOIVIN v. 34 MEMBER STATES OF THE COUNCIL OF EUROPE",
            "ALB;AUT;CHE;GBR",
            "ENG",
            "Boivin v. 34 member States of the Council of Europe",
        ),
        (
            "DALVY c. LES 47 ÉTATS MEMBRES DU CONSEIL DE L'EUROPE",
            "ALB;CHE",
            "FRE",
            "Dalvy c. les 47 États membres du Conseil de l'Europe",
        ),
        (
            "ALTIERI contre la FRANCE, CHYPRE ET LA SUISSE",
            "FRA;CYP;CHE",
            "FRE",
            "Altieri c. France, Chypre et Suisse",
        ),
        # Historical names are kept as the title has them.
        ("X. v. TURKEY", "TUR", "ENG", "X. v. Turkey"),
        # Acronyms, spaced initials, Mc, "et al." and "and others".
        (
            "NML CAPITAL LTD ET EM LIMITED c. SUISSE",
            "CHE",
            "FRE",
            "NML Capital Ltd et EM Limited c. Suisse",
        ),
        ("K. W. c. SUISSE", "CHE", "FRE", "K.W. c. Suisse"),
        ("A. M. c. SUISSE", "CHE", "FRE", "A.M. c. Suisse"),
        ("M. Z. ET N. Z. c. SUISSE", "CHE", "FRE", "M.Z. et N.Z. c. Suisse"),
        ("MCDONALD v. SWITZERLAND", "CHE", "ENG", "McDonald v. Switzerland"),
        (
            "SCHMIDT ET AL. c. SUISSE",
            "CHE",
            "FRE",
            "Schmidt et autres c. Suisse",
        ),
        (
            "SCHMIDT AND OTHERS v. SWITZERLAND",
            "CHE",
            "ENG",
            "Schmidt and Others v. Switzerland",
        ),
    ],
)
def test_case_names_follow_the_title(
    rows: dict[str, dict[str, Any]],
    docname: str,
    respondent: str,
    language: str,
    expected: str,
) -> None:
    record = record_from(
        rows,
        "001-177720",
        docname=docname,
        respondent=respondent,
        languageisocode=language,
    )
    citation = format_citation(record, case_name(record))
    assert citation.startswith(f"{expected} (")


@pytest.mark.parametrize(
    "docname, language, text, expected",
    [
        # 001-82028 / 001-84096: no applicant in the title; the scan's
        # header has it.
        (
            "c. CHE",
            "FRE",
            "K . c/SUISSE\n\nEN FAIT\n\nLe requérant est un ressortissant "
            "suisse.",
            "K. c. Suisse (déc.), n° 16730/15, 12 septembre 2017",
        ),
        (
            "v. SWITZERLAND",
            "ENG",
            "APPLICATION No. 16730/15\n\nby H. M.\nagainst Switzerland\n\n"
            "THE FACTS",
            "H.M. v. Switzerland (dec.), no. 16730/15, 12 September 2017",
        ),
        (
            "c. CHE",
            "FRE",
            "Requête n° 16730/15\n\nprésentée par P.S.\n\ncontre la Suisse",
            "P.S. c. Suisse (déc.), n° 16730/15, 12 septembre 2017",
        ),
        # No header either (001-81520): the application stands for the name.
        (
            "c. CHE",
            "FRE",
            "",
            "Requête n° 16730/15 c. Suisse (déc.), 12 septembre 2017",
        ),
        (
            "v. SWITZERLAND",
            "ENG",
            "",
            "Application no. 16730/15 v. Switzerland (dec.), "
            "12 September 2017",
        ),
    ],
)
def test_titles_without_applicant(
    rows: dict[str, dict[str, Any]],
    docname: str,
    language: str,
    text: str,
    expected: str,
) -> None:
    record = record_from(
        rows, "001-177720", docname=docname, languageisocode=language
    )
    assert format_citation(record, case_name(record, text)) == expected


def test_applicants_from_header() -> None:
    assert applicants_from_header("K . c/SUISSE\n\nEN FAIT", "fr") == "K."
    assert applicants_from_header("by H. M.\nagainst Switzerland", "en") == (
        "H.M."
    )
    assert applicants_from_header("EN FAIT\n\nLe requérant...", "fr") == ""


@pytest.mark.parametrize(
    "docname, language, expected",
    [
        (
            "AFFAIRE BUCHS c. SUISSE - [Traduction française] par O. Bleicker",
            "FRE",
            "Buchs c. Suisse (déc.), n° 16730/15, 12 septembre 2017",
        ),
        (
            "CASE OF BRUN v. SWITZERLAND - [German Translation] summary by "
            "the Austrian Institute for Human Rights (ÖIM)",
            "GER",
            "Brun gegen Schweiz (Entsch.), Nr. 16730/15, 12. September 2017",
        ),
        (
            "CASE OF BRUN v. SWITZERLAND - [Italian Translation] by the "
            "Swiss Federal Office of Justice",
            "ITA",
            "Brun c. Svizzera (dec.), n. 16730/15, 12 settembre 2017",
        ),
    ],
)
def test_translations_are_cited_in_their_language(
    rows: dict[str, dict[str, Any]],
    docname: str,
    language: str,
    expected: str,
) -> None:
    record = record_from(
        rows, "001-177720", docname=docname, languageisocode=language
    )
    assert record.unofficial_translation
    assert format_citation(record, case_name(record)) == expected


# -- official reports ---------------------------------------------------------


@pytest.mark.parametrize(
    "raw, language, expected",
    [
        ("A188", "fr", "série A n° 188"),
        ("A287", "en", "Series A no. 287"),
        ("A305-A", "en", "Series A no. 305-A"),
        ("Série B, no 90", "fr", "série B n° 90"),
        ("Reports 1997-V", "en", "Reports of Judgments and Decisions 1997-V"),
        ("Reports1998-VI", "en", "Reports of Judgments and Decisions 1998-VI"),
        ("Recueil 1998-V", "fr", "Recueil des arrêts et décisions 1998-V"),
        ("Reports of Judgments and Decisions 2007-V", "en", "ECHR 2007-V"),
        ("Recueil des arrêts et décisions 2006- X", "fr", "CEDH 2006-X"),
        (
            "Reports of Judgments and Decisions 2015 (extracts)",
            "en",
            "ECHR 2015 (extracts)",
        ),
        (
            "Recueil des arrêts et décisions 2015 (extraits)",
            "fr",
            "CEDH 2015 (extraits)",
        ),
        ("D.R. 51, p. 283", "en", "DR 51, p. 283"),
        ("D.R. n° 91-B, p. 23", "fr", "DR 91-B, p. 23"),
        ("Decisions and Reports no. 23", "en", "DR 23"),
        ("", "en", ""),
        (" ", "fr", ""),
        ("something else", "en", ""),
    ],
)
def test_publication_reference(raw: str, language: str, expected: str) -> None:
    assert publication_reference(raw, language) == expected


@pytest.mark.parametrize(
    "docname, language, published, date, expected",
    [
        # Judgments before the 1998 reform: name, date, Series A / Reports,
        # without the application number.
        (
            "AFFAIRE SCHENK c. SUISSE",
            "FRE",
            "A140",
            "1988-07-12",
            "Schenk c. Suisse, 12 juillet 1988, série A n° 140",
        ),
        (
            "CASE OF X v. SWITZERLAND",
            "ENG",
            "Reports 1997-V",
            "1997-06-24",
            "X v. Switzerland, 24 June 1997, Reports of Judgments and "
            "Decisions 1997-V",
        ),
        # Later judgments keep the number; extracts are marked once.
        (
            "CASE OF X v. SWITZERLAND",
            "ENG",
            "Reports of Judgments and Decisions 2010 (extracts)",
            "2010-06-24",
            "X v. Switzerland, no. 16730/15, 24 June 2010, ECHR 2010 "
            "(extracts)",
        ),
        (
            "CASE OF X v. SWITZERLAND (EXTRACTS)",
            "ENG",
            "",
            "2010-06-24",
            "X v. Switzerland (extracts), no. 16730/15, 24 June 2010",
        ),
    ],
)
def test_citations_of_published_judgments(
    rows: dict[str, dict[str, Any]],
    docname: str,
    language: str,
    published: str,
    date: str,
    expected: str,
) -> None:
    record = record_from(
        rows,
        "001-177720",
        docname=docname,
        languageisocode=language,
        publishedby=published,
        kpdate=f"{date}T00:00:00",
        doctype="HEJUD",
        doctypebranch="CHAMBER",
        documentcollectionid2="CASELAW;JUDGMENTS;CHAMBER",
    )
    assert format_citation(record, case_name(record)) == expected


def test_commission_decision_cites_decisions_and_reports(
    rows: dict[str, dict[str, Any]],
) -> None:
    record = record_from(rows, "001-24341", publishedby="D.R. n° 65, p. 123")
    assert format_citation(record, case_name(record)) == (
        "P.S. c. Suisse, n° 12425/86, décision de la Commission du "
        "2 avril 1990, DR 65, p. 123"
    )


def test_commission_report(rows: dict[str, dict[str, Any]]) -> None:
    record = record_from(
        rows,
        "001-24341",
        doctype="HFREP",
        documentcollectionid2="CASELAW;REPORTS;FRE",
    )
    assert record.kind == "report"
    assert record.is_commission
    assert format_citation(record, case_name(record)) == (
        "P.S. c. Suisse, n° 12425/86, rapport de la Commission du 2 avril 1990"
    )
