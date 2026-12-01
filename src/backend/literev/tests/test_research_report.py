"""Unit tests for the research memo Word export (``libs.research.report``).

DB- and request-free: the memo is a plain dict following the schema in
docs/legal-research.md. The produced ``.docx`` is re-opened with python-docx
to check what a lawyer would read.
"""

from __future__ import annotations

import datetime

from io import BytesIO
from typing import Any

from docx import Document

from literev.libs.research.report import (
    build_research_docx,
    format_amount,
    report_filename,
)

MEMO: dict[str, Any] = {
    "language": "fr",
    "title": "Indemnisation pour 4,5 mois de détention provisoire",
    "short_answer": "Une indemnité pour tort moral est due [L1]. Les "
    "tribunaux allouent **en principe** CHF 200 par jour [S1, S2].",
    "facts": {
        "summary": "La cliente a subi 135 jours de détention provisoire.",
        "assumptions": ["La procédure s'est terminée par un acquittement."],
        "missing_facts": ["Les conditions concrètes de détention."],
    },
    "issues": [
        {
            "id": "I1",
            "question": "Droit à une indemnité pour la détention subie",
            "analysis": "L'art. 429 CPP prévoit [L1] :\n\n- une indemnité\n"
            "- une réparation du tort moral [S1]",
            "conclusion": "Le droit est ouvert [L1].",
            "confidence": "high",
            "citations": ["L1", "S1"],
        }
    ],
    "legal_bases": [
        {
            "id": "L1",
            "label": "Art. 429 al. 1 let. c CPP",
            "sr": "312.0",
            "act": "CPP",
            "article": "429",
            "heading": "Prétentions",
            "text": "1 Si le prévenu est acquitté totalement ou en partie, il "
            "a droit à:\nc. une réparation du tort moral.",
            "url": "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
            "relevance": "Base de l'indemnisation.",
        }
    ],
    "case_law": [
        {
            "id": "S1",
            "source": "bundesgericht",
            "record_key": "CH_BGer_6B-1234-2020",
            "court": "Tribunal fédéral",
            "level": "federal",
            "citation": "6B_1234/2020",
            "decision_date": "2021-03-01",
            "holding": "CHF 200 par jour de détention injustifiée.",
            "relevance": "Fixe le barème usuel.",
            "pinpoint": "consid. 2.3",
            "quote": "un montant de 200 francs par jour",
            "quote_verified": True,
            "amounts": [
                {
                    "amount": 200,
                    "currency": "CHF",
                    "unit": "per_day",
                    "context": "tort moral",
                }
            ],
        },
        {
            "id": "S2",
            "source": "chambre_penale",
            "record_key": "ACPR-1-2021",
            "court": "Chambre pénale de recours",
            "level": "cantonal",
            "citation": "ACPR/1/2021",
            "quote": "citation inventée",
            "quote_verified": False,
        },
        {
            "id": "S3",
            "source": "echr",
            "record_key": "001-1",
            "court": "CourEDH",
            "level": "international",
            "citation": "CEDH, X c. Suisse",
        },
    ],
    "amounts": {
        "summary": "Entre CHF 100 et 200 par jour [S1].",
        "items": [
            {"label": "Tort moral", "value": "CHF 27'000", "citations": ["S1"]}
        ],
    },
    "arguments": {
        "for": [{"text": "Détention longue", "citations": ["S1"]}],
        "against": [
            {"text": "Faute de la prévenue [L1]", "citations": ["L1"]}
        ],
    },
    "procedure": [
        {
            "step": "Requête d'indemnisation",
            "details": "Devant l'autorité pénale.",
            "deadline": "Avec la décision finale",
            "citations": ["L1"],
        }
    ],
    "court_preparation": {
        "checklist": ["Calculer les jours de détention"],
        "evidence": ["Ordonnances de détention"],
        "client_questions": ["Revenus perdus ?"],
        "pleading_outline": ["Principe, montant, intérêts"],
    },
    "risks": ["Réduction pour comportement fautif [L1]"],
    "follow_up_questions": ["Le gain manqué est-il indemnisable ?"],
    "verification": {
        "citations_total": 14,
        "citations_verified": 14,
        "quotes_total": 6,
        "quotes_verified": 5,
        "unsupported_statements": ["Une phrase sans source."],
        "warnings": ["Dropped citation S9"],
    },
    "disclaimer": "Ne constitue pas un avis juridique.",
}


def _document(memo: dict[str, Any], **kwargs: Any) -> Any:
    return Document(BytesIO(build_research_docx(memo, **kwargs)))


def _text(document: Any) -> str:
    paragraphs = "\n".join(p.text for p in document.paragraphs)
    cells = "\n".join(
        cell.text
        for table in document.tables
        for row in table.rows
        for cell in row.cells
    )
    return f"{paragraphs}\n{cells}"


class TestBuildResearchDocx:
    def test_renders_every_section_of_the_memo(self) -> None:
        document = _document(
            MEMO,
            question="Indemnisation d'une prostituée ?",
            created_at=datetime.datetime(2026, 11, 30, 10, 0),
        )
        text = _text(document)
        headings = [
            p.text
            for p in document.paragraphs
            if p.style.name.startswith("Heading")
        ]

        assert document.paragraphs[0].text == MEMO["title"]
        assert "LiteRev — Recherche juridique · Établi le 30.11.2026" in text
        for heading in (
            "Question",
            "Réponse courte",
            "Faits",
            "Questions juridiques",
            "Bases légales",
            "Jurisprudence",
            "Tribunaux fédéraux",
            "Tribunaux cantonaux",
            "Juridictions internationales",
            "Montants",
            "Arguments",
            "Procédure et délais",
            "Préparation de l'audience",
            "Risques",
            "Questions complémentaires",
            "Vérification",
        ):
            assert heading in headings, heading
        assert "Indemnisation d'une prostituée ?" in text
        assert "c. une réparation du tort moral." in text
        assert "« un montant de 200 francs par jour » (consid. 2.3)" in text
        assert "6B_1234/2020 — Tribunal fédéral, 01.03.2021" in headings
        assert "CHF 200 par jour — tort moral" in text
        assert "CHF 27'000" in text
        assert "Degré de confiance : élevé" in text
        assert "Références vérifiées : 14/14" in text
        assert "Citations retrouvées dans les décisions : 5/6" in text
        assert "Dropped citation S9" in text
        assert "Ne constitue pas un avis juridique." in text

    def test_citation_markers_become_references(self) -> None:
        text = _text(_document(MEMO))
        assert "est due [Art. 429 al. 1 let. c CPP]." in text
        assert "par jour [6B_1234/2020; ACPR/1/2021]." in text
        assert "[L1]" not in text
        assert "[S1" not in text
        assert "Sources : Art. 429 al. 1 let. c CPP; 6B_1234/2020" in text

    def test_markdown_lists_and_emphasis_are_kept(self) -> None:
        document = _document(MEMO)
        bullets = [
            p.text
            for p in document.paragraphs
            if p.style.name == "List Bullet"
        ]
        assert "une indemnité" in bullets
        assert "une réparation du tort moral [6B_1234/2020]" in bullets
        bold = [
            run.text for p in document.paragraphs for run in p.runs if run.bold
        ]
        assert "en principe" in bold

    def test_unverified_quote_is_flagged(self) -> None:
        text = _text(_document(MEMO))
        assert (
            "« citation inventée » [citation non retrouvée dans le texte]"
            in text
        )

    def test_argument_citations_are_not_repeated(self) -> None:
        text = _text(_document(MEMO))
        assert "Détention longue [6B_1234/2020]" in text
        assert "Faute de la prévenue [Art. 429 al. 1 let. c CPP]\n" in text

    def test_headings_follow_the_memo_language(self) -> None:
        text = _text(
            _document(
                {**MEMO, "language": "de", "disclaimer": ""},
                question="Entschädigung?",
            )
        )
        assert "Kurzantwort" in text
        assert "Rechtsgrundlagen" in text
        assert "Bundesgerichte" in text
        assert "Automatisch aus den zitierten Quellen" in text

    def test_minimal_memo_still_renders(self) -> None:
        text = _text(_document({}, question="Une question ?"))
        assert "Une question ?" in text
        assert "Document de travail généré automatiquement" in text

    def test_malformed_fields_are_ignored(self) -> None:
        memo = {
            "title": "T",
            "issues": "not a list",
            "legal_bases": [None, "x"],
            "case_law": [{"level": "unknown", "citation": "X/1"}],
            "amounts": [],
            "verification": {"citations_total": "a"},
        }
        text = _text(_document(memo))
        assert "Autres décisions" in text
        assert "X/1" in text


def test_format_amount_variants() -> None:
    labels = {"per_day": "par jour"}
    assert (
        format_amount(
            {"amount": 10000, "currency": "CHF", "unit": "total"}, labels
        )
        == "CHF 10'000"
    )
    assert (
        format_amount(
            {"amount": 12.5, "unit": "percent", "context": "x"}, labels
        )
        == "12.50 % — x"
    )
    assert format_amount({"context": "à préciser"}, labels) == "à préciser"


def test_control_characters_are_cleaned_not_fatal() -> None:
    memo = {
        **MEMO,
        "title": "Indemnisation\x00",
        "case_law": [
            {
                "id": "S1",
                "level": "federal",
                "citation": "6B_1/2020",
                "quote": "fin de page\x0cdébut de la suivante\x1b",
            }
        ],
    }
    document = _document(memo, question="Indemnisation\x07 possible ?")
    text = _text(document)
    assert document.paragraphs[0].text == "Indemnisation"
    assert "Indemnisation possible ?" in text
    assert "« fin de page début de la suivante »" in text


def test_each_numbered_list_starts_at_one() -> None:
    memo = {
        "issues": [
            {"question": "Q1", "analysis": "Étapes :\n1. a\n2. b"},
            {"question": "Q2", "analysis": "1. c\n2. d"},
        ],
        "procedure": [
            {"step": "Requête", "details": "1. Rédiger\n2. Déposer"},
            {"step": "Audience"},
        ],
    }
    lines = [p.text for p in _document(memo).paragraphs]
    assert lines.index("1. a") < lines.index("2. b") < lines.index("1. c")
    assert "2. d" in lines
    assert lines.index("1. Requête") < lines.index("1. Rédiger")
    assert lines.index("2. Déposer") < lines.index("2. Audience")
    assert not any(
        p.style.name == "List Number" for p in _document(memo).paragraphs
    )


def test_report_filename_is_ascii() -> None:
    assert (
        report_filename("Indemnisation pour détention : 4,5 mois")
        == "indemnisation-pour-detention-4-5-mois.docx"
    )
    assert report_filename("") == "literev-research.docx"
