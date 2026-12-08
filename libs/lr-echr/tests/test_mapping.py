# The tests quote French court texts verbatim (typographic apostrophes).
# ruff: noqa: RUF001
"""Tests for mapping HUDOC records to the case-law document schema."""

from __future__ import annotations

import dataclasses

from typing import Any, Callable

import pytest

from lr_echr.mapping import (
    CREDIT,
    conclusion_keywords,
    conclusion_outcomes,
    first_sentence,
    fit_items,
    map_record,
    split_conclusion,
    subject_line,
)
from lr_echr.records import HudocRecord
from lr_echr.text import html_to_text, pdf_to_text

# Fields read by ``lr_search.collectors`` plus the optional contract fields
# (docs/legal-research.md, "Case-law indexes").
CONTRACT_FIELDS = {
    "record_key",
    "document_text",
    "document",
    "collector_name",
    "decision_date",
    "decision_type",
    "procedure_type",
    "descriptors",
    "standards",
    "result",
    "summary",
    "language",
    "court",
    "canton",
    "citation",
    "url",
    "title",
}

ROUX_CONCLUSION = (
    "Violation de l'article 3 - Interdiction de la torture (Article 3 - "
    "Traitement dégradant;Traitement inhumain) (Volet matériel);Violation de "
    "l'article 3 - Interdiction de la torture (Article 3 - Enquête effective) "
    "(Volet procédural)"
)
ALONSO_CONCLUSION = (
    "Remainder inadmissible (Art. 35) Admissibility criteria;(Art. 35-3-a) "
    "Ratione materiae;Violation of Article 11 - Freedom of assembly and "
    "association (Article 11 - Positive obligations;Article 11-1 - Freedom of "
    "association;Freedom of peaceful assembly);Non-pecuniary damage - award "
    "(Article 41 - Non-pecuniary damage;Just satisfaction)"
)


def mapped(
    records: dict[str, HudocRecord],
    load_html: Callable[[str], str],
    itemid: str,
    fixture: str,
) -> dict[str, Any]:
    text = html_to_text(load_html(fixture))
    document = map_record(records[itemid], text)
    assert document is not None
    return document


def test_swiss_article_5_judgment_in_french(
    records: dict[str, HudocRecord], load_html: Callable[[str], str]
) -> None:
    document = mapped(
        records, load_html, "001-231077", "001-231077_il2_fre.html.txt"
    )
    assert CONTRACT_FIELDS <= set(document)
    assert document["document_text"].startswith("TROISIÈME SECTION")
    assert {
        key: value for key, value in document.items() if key != "document_text"
    } == {
        "record_key": "001-231077",
        "document": "",
        "collector_name": "echr",
        "decision_date": "2024-02-20",
        "decision_type": "36609/16",
        "procedure_type": "Arrêt (Chambre)",
        "descriptors": (
            "Interdiction de la torture; Traitement dégradant; Traitement "
            "inhumain; Droit à la liberté et à la sûreté; Privation de "
            "liberté; Arrestation ou détention régulières; Aliéné; Contrôle "
            "à bref délai"
        ),
        "standards": "art. 3 CEDH; art. 5 § 1 let. e CEDH; art. 5 § 4 CEDH",
        "result": (
            "Violation de l'article 3 - Interdiction de la torture; Violation "
            "de l'article 5 - Droit à la liberté et à la sûreté"
        ),
        "summary": (
            "Violation de l'article 3 - Interdiction de la torture (Article 3 "
            "- Traitement dégradant; Traitement inhumain) (Volet matériel); "
            "Violation de l'article 5 - Droit à la liberté et à la sûreté "
            "(Article 5-1 - Privation de liberté; Arrestation ou détention "
            "régulières; Article 5-1-e - Aliéné); Violation de l'article 5 - "
            "Droit à la liberté et à la sûreté (Article 5-4 - Contrôle à bref "
            "délai)"
        ),
        "language": "fr",
        "court": "Cour européenne des droits de l'homme",
        "canton": "",
        "citation": "I.L. c. Suisse (n° 2), n° 36609/16, 20 février 2024",
        "url": "https://hudoc.echr.coe.int/fre?i=001-231077",
        "title": (
            "L’affaire concerne la régularité de la détention du requérant "
            "dans le cadre d’une mesure thérapeutique institutionnelle qui "
            "avait été prononcée à son égard, les conditions dans lesquelles "
            "s’est déroulée cette détention, et la durée de l’examen de la "
            "demande de mise en liberté formée par l’intéressé."
        ),
        "ecli": "ECLI:CE:ECHR:2024:0220JUD003660916",
        "importance": 4,
        "grand_chamber": False,
        "articles": ["3", "5", "5-1", "5-1-e", "5-4"],
        "application_numbers": ["36609/16"],
        "respondents": ["CHE"],
        "ocr": False,
        "truncated": False,
        "extracts": False,
        "unofficial_translation": False,
        "credit": CREDIT,
    }


def test_english_committee_judgment(
    records: dict[str, HudocRecord], load_html: Callable[[str], str]
) -> None:
    document = mapped(
        records, load_html, "001-253455", "001-253455_roux_eng.html.txt"
    )
    assert document["language"] == "en"
    assert document["court"] == "European Court of Human Rights"
    assert document["procedure_type"] == "Judgment (Committee)"
    assert document["grand_chamber"] is False
    assert document["importance"] == 4
    assert document["citation"] == (
        "Roux v. Switzerland, no. 45008/22, 12 November 2026"
    )
    assert document["url"] == "https://hudoc.echr.coe.int/eng?i=001-253455"
    assert document["title"] == (
        "The applicant alleges that he was subjected to ill-treatment by the "
        "police and that the investigation into his allegations failed to "
        "comply with Article 3 of the Convention."
    )
    assert document["result"] == (
        "Violation of Article 3 - Prohibition of torture"
    )
    assert document["descriptors"] == (
        "Prohibition of torture; Degrading treatment; Inhuman treatment; "
        "Effective investigation"
    )
    assert document["standards"] == "Art. 3 ECHR"


def test_several_applications(
    records: dict[str, HudocRecord], load_html: Callable[[str], str]
) -> None:
    document = mapped(
        records,
        load_html,
        "001-253228",
        "001-253228_alonso_radesca_eng.html.txt",
    )
    assert document["decision_type"] == "38204/19, 30379/21, 30786/21"
    assert document["application_numbers"] == [
        "38204/19",
        "30379/21",
        "30786/21",
    ]
    assert document["citation"] == (
        "Alonso Radesca and Others v. Switzerland, nos. 38204/19 and "
        "2 others, 5 November 2026"
    )
    assert document["standards"] == (
        "Art. 35 § 3 (a) ECHR; Art. 11 § 1 ECHR; Art. 11 § 2 ECHR; "
        "Art. 41 ECHR"
    )
    assert document["result"] == (
        "Remainder inadmissible; Violation of Article 11 - Freedom of "
        "assembly and association; Non-pecuniary damage - award"
    )


def test_court_decision_uses_the_complaint_as_title(
    records: dict[str, HudocRecord], load_html: Callable[[str], str]
) -> None:
    document = mapped(
        records, load_html, "001-177720", "001-177720_clavien_fre.html.txt"
    )
    assert document["procedure_type"] == "Décision (Chambre)"
    assert document["citation"] == (
        "Clavien c. Suisse (déc.), n° 16730/15, 12 septembre 2017"
    )
    assert document["result"] == "Irrecevable"
    assert document["title"].startswith(
        "Invoquant l’article 6 § 1 de la Convention, le requérant se plaint "
        "d’avoir été privé de son droit d’accès à un tribunal"
    )
    assert len(document["title"]) <= 300
    assert document["title"].endswith("…")


def test_commission_decision(
    records: dict[str, HudocRecord], load_html: Callable[[str], str]
) -> None:
    document = mapped(
        records, load_html, "001-24341", "001-24341_ps_commission_fre.html.txt"
    )
    assert document["court"] == "Commission européenne des droits de l'homme"
    assert document["procedure_type"] == "Décision de la Commission"
    assert document["citation"] == (
        "P.S. c. Suisse, n° 12425/86, décision de la Commission du "
        "2 avril 1990"
    )
    # No summary paragraph: the outcome serves as title.
    assert document["title"] == "Recevable"
    assert document["decision_date"] == "1990-04-02"


def test_scanned_commission_decision_on_article_5_5(
    records: dict[str, HudocRecord], load_pdf: Callable[[str], bytes]
) -> None:
    text = pdf_to_text(load_pdf("001-87911_kw_commission_scan_fre.pdf"))
    document = map_record(records["001-87911"], text, ocr=True)
    assert document is not None
    assert document["ocr"] is True
    assert document["court"] == "Commission européenne des droits de l'homme"
    assert document["citation"] == (
        "K.W. c. Suisse, n° 26382/95, décision de la Commission du "
        "3 décembre 1997"
    )
    assert document["standards"] == (
        "art. 5 § 1 CEDH; art. 5 § 5 CEDH; art. 13 CEDH; art. 41 CEDH; "
        "art. 46 § 2 CEDH"
    )
    assert "5-5" in document["articles"]
    assert document["result"] == "Irrecevable"
    assert "indemnite de 130 000 francs suisses" in document["document_text"]


def test_html_documents_are_not_flagged_as_ocr(
    records: dict[str, HudocRecord],
) -> None:
    document = map_record(records["001-253455"], "Text.")
    assert document is not None
    assert document["ocr"] is False
    assert document["truncated"] is False


ENGLISH_DECISION = (
    "THE FACTS\n\nThe applicant complains of the length of the proceedings "
    "and of the violation of his right to a fair trial. He submits that the "
    "authorities did not give him the opportunity to defend himself within "
    "the time-limit and that the decision of the court was arbitrary. The "
    "Commission considers that the application is inadmissible. It is of "
    "the opinion that the applicant has not exhausted the remedies that "
    "were available to him in the domestic courts of the State."
)


def test_scan_filed_under_the_wrong_language_is_relabelled(
    records: dict[str, HudocRecord],
) -> None:
    # HUDOC files the English text of a bilingual D&R scan as French too.
    document = map_record(records["001-24341"], ENGLISH_DECISION, ocr=True)
    assert document is not None
    assert document["language"] == "en"
    assert document["court"] == "European Commission of Human Rights"
    assert document["citation"] == (
        "P.S. v. Switzerland, no. 12425/86, Commission decision of "
        "2 April 1990"
    )


def test_scan_that_stops_mid_sentence_is_flagged_truncated(
    records: dict[str, HudocRecord],
) -> None:
    text = ENGLISH_DECISION + (
        "\n\nAt the beginning of June 1981 the applicant underwent an "
        "operation in hospital. Y. arrived in Switzerland on 12 June 1981 and "
        "telephoned Mrs. Schenk on"
    )
    document = map_record(records["001-24341"], text, ocr=True)
    assert document is not None
    assert document["truncated"] is True


def test_missing_application_number_is_read_from_the_header(
    records: dict[str, HudocRecord],
) -> None:
    # 001-5657, 001-24916 and 001-25894 have no ``appno`` on HUDOC.
    record = dataclasses.replace(
        records["001-24341"],
        application_numbers=(),
        extracted_application_numbers=("23549/94", "5310/71"),
    )
    header = "SUR LA RECEVABILITÉ de la requête N° 23548/94\n\nEN FAIT"
    document = map_record(record, header)
    assert document is not None
    assert document["application_numbers"] == ["23548/94"]
    assert document["decision_type"] == "23548/94"
    assert "n° 23548/94" in document["citation"]
    # Without a header, the first number HUDOC extracted from the text.
    document = map_record(record, "EN FAIT\n\nLe requérant.")
    assert document is not None
    assert document["application_numbers"] == ["23549/94"]
    # A number cited further down is not taken for the document's own.
    late = "EN FAIT\n\n" + "x " * 400 + "la requête n° 11111/11"
    document = map_record(
        dataclasses.replace(record, extracted_application_numbers=()), late
    )
    assert document is not None
    assert document["application_numbers"] == []


@pytest.mark.parametrize(
    "docname, language, credit_line",
    [
        (
            "AFFAIRE BUCHS c. SUISSE - [Traduction française] par O. Bleicker",
            "FRE",
            "Traduction non officielle: O. Bleicker",
        ),
        (
            "CASE OF BRUN v. SWITZERLAND - [German Translation] summary by "
            "the Austrian Institute for Human Rights (ÖIM)",
            "GER",
            "Nichtamtliche Übersetzung (Zusammenfassung): Austrian Institute "
            "for Human Rights (ÖIM)",
        ),
        (
            "CASE OF BRUN v. SWITZERLAND - [Italian Translation]",
            "ITA",
            "Traduzione non ufficiale",
        ),
    ],
)
def test_third_party_translations_credit_their_author(
    rows: dict[str, dict[str, Any]],
    docname: str,
    language: str,
    credit_line: str,
) -> None:
    record = HudocRecord.from_columns(
        {
            **rows["001-177720"],
            "docname": docname,
            "languageisocode": language,
        }
    )
    document = map_record(record, "Text.")
    assert document is not None
    assert document["unofficial_translation"] is True
    assert document["credit"] == credit_line


def test_extracts_are_flagged(rows: dict[str, dict[str, Any]]) -> None:
    record = HudocRecord.from_columns(
        {
            **rows["001-99817"],
            "publishedby": "Reports of Judgments and Decisions 2010 (extracts)",
        }
    )
    document = map_record(record, "JUDGMENT\n\nThe facts.")
    assert document is not None
    assert document["extracts"] is True
    assert document["citation"].endswith("ECHR 2010 (extracts)")


def test_commission_report_procedure_type(
    rows: dict[str, dict[str, Any]],
) -> None:
    record = HudocRecord.from_columns(
        {
            **rows["001-24341"],
            "doctype": "HFREP",
            "documentcollectionid2": "CASELAW;REPORTS;FRE",
        }
    )
    document = map_record(record, "EN FAIT\n\nLe requérant se plaint.")
    assert document is not None
    assert document["court"] == "Commission européenne des droits de l'homme"
    assert "Rapport" in document["procedure_type"]


def test_grand_chamber_judgment_without_text_summary(
    records: dict[str, HudocRecord],
) -> None:
    document = map_record(records["001-99817"], "JUDGMENT\n\nThe facts.")
    assert document is not None
    assert document["procedure_type"] == "Judgment (Grand Chamber)"
    assert document["citation"] == (
        "Neulinger and Shuruk v. Switzerland [GC], no. 41615/07, 6 July 2010"
    )
    assert document["importance"] == 1
    assert document["grand_chamber"] is True
    assert document["respondents"] == ["CHE"]
    assert document["summary"] == (
        "Violation of Art. 8 (in case of enforcement of the Federal Court's "
        "judgment)"
    )
    assert document["title"] == "Violation of Art. 8"


def test_document_without_text_is_not_mapped(
    records: dict[str, HudocRecord],
) -> None:
    # 001-253732 (Roux c. Suisse) had no published text when recorded.
    assert map_record(records["001-253732"], "") is None
    assert map_record(records["001-253732"], " \n\n ") is None


def test_title_falls_back_to_the_case_name(
    records: dict[str, HudocRecord],
) -> None:
    record = dataclasses.replace(records["001-253455"], conclusion="")
    document = map_record(record, "Some text.")
    assert document is not None
    assert document["title"] == "Roux v. Switzerland"
    assert document["result"] == ""
    assert document["summary"] == ""
    assert document["descriptors"] == ""


def test_collector_name_and_missing_date(
    records: dict[str, HudocRecord],
) -> None:
    record = dataclasses.replace(records["001-253455"], decision_date=None)
    document = map_record(record, "Text.", collector_name="echr_test")
    assert document is not None
    assert document["collector_name"] == "echr_test"
    assert document["decision_date"] is None


def test_fields_fit_the_document_model_columns(
    records: dict[str, HudocRecord],
) -> None:
    record = dataclasses.replace(
        records["001-253228"],
        application_numbers=tuple(f"{n}/20" for n in range(10000, 10060)),
        articles=tuple(f"{n}-1-a" for n in range(1, 60)),
        conclusion=";".join(
            f"Violation of Article {n} - Right" for n in range(60)
        ),
    )
    document = map_record(record, "Text.")
    assert document is not None
    assert len(document["decision_type"]) <= 256
    assert document["decision_type"].endswith(", …")
    assert len(document["result"]) <= 256
    assert len(document["standards"]) <= 512
    assert len(document["procedure_type"]) <= 256
    assert len(document["record_key"]) <= 256


# -- helpers ----------------------------------------------------------------


def test_split_conclusion_respects_brackets() -> None:
    assert split_conclusion(ROUX_CONCLUSION) == [
        "Violation de l'article 3 - Interdiction de la torture (Article 3 - "
        "Traitement dégradant; Traitement inhumain) (Volet matériel)",
        "Violation de l'article 3 - Interdiction de la torture (Article 3 - "
        "Enquête effective) (Volet procédural)",
    ]
    assert split_conclusion(ALONSO_CONCLUSION)[0] == (
        "Remainder inadmissible (Art. 35) Admissibility criteria "
        "(Art. 35-3-a) Ratione materiae"
    )
    assert split_conclusion("irrecevable") == ["Irrecevable"]
    # HUDOC thesaurus qualifiers are dropped.
    assert split_conclusion(
        "No violation of Article 10 - Freedom of expression -{General} "
        "(Article 10-1 - Freedom of expression -{General})"
    ) == [
        "No violation of Article 10 - Freedom of expression "
        "(Article 10-1 - Freedom of expression)"
    ]
    assert split_conclusion(
        "Violation de l'article 10 - Liberté d'expression-{général}"
    ) == ["Violation de l'article 10 - Liberté d'expression"]
    assert split_conclusion("") == []
    assert split_conclusion("Partly admissible;;Partly inadmissible") == [
        "Partly admissible",
        "Partly inadmissible",
    ]


def test_conclusion_outcomes_and_keywords() -> None:
    items = split_conclusion(ALONSO_CONCLUSION)
    assert conclusion_outcomes(items) == [
        "Remainder inadmissible",
        "Violation of Article 11 - Freedom of assembly and association",
        "Non-pecuniary damage - award",
    ]
    assert conclusion_keywords(items) == [
        "Freedom of assembly and association",
        "Positive obligations",
        "Freedom of association",
        "Freedom of peaceful assembly",
        "Non-pecuniary damage",
        "Just satisfaction",
    ]
    assert conclusion_outcomes(["(only details)"]) == ["only details"]


@pytest.mark.parametrize(
    "paragraph, expected",
    [
        (
            "The case concerns no. 12345/19. It was lodged by Mr. X.",
            "The case concerns no. 12345/19.",
        ),
        (
            "La requête concerne M. X. et la détention. Elle a été jugée.",
            "La requête concerne M. X. et la détention.",
        ),
        (
            "Le requérant se plaint « d’un traitement inhumain. » Il invoque",
            "Le requérant se plaint « d’un traitement inhumain. »",
        ),
        ("No full stop at all", "No full stop at all"),
    ],
)
def test_first_sentence(paragraph: str, expected: str) -> None:
    assert first_sentence(paragraph) == expected


def test_first_sentence_is_shortened() -> None:
    sentence = first_sentence("word " * 200, limit=40)
    assert len(sentence) <= 40
    assert sentence.endswith("word…")


def test_subject_line_from_summary_page() -> None:
    text = (
        "SUMMARY[1]\n\nJudgment delivered by a Chamber\n\n"
        "Switzerland – criminal sanction on heirs for tax evasion. More.\n\n"
        "I. ARTICLE 6 § 2"
    )
    assert subject_line(text) == (
        "Switzerland – criminal sanction on heirs for tax evasion."
    )
    assert subject_line("EN FAIT\n\n1. Le requérant est né en 1950.") == ""


def test_fit_items() -> None:
    assert fit_items(["a", "b"], 10) == "a; b"
    assert fit_items(["aaaa", "bbbb", "cccc"], 12) == "aaaa; …"
    assert fit_items(["word " * 10], 12) == "word word…"
    assert fit_items([], 5) == ""
