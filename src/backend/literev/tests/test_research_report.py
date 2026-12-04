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
            "En bref",
            "Faits",
            "Questions juridiques",
            "Bases légales",
            "Jurisprudence",
            "Tribunaux fédéraux",
            "Tribunaux cantonaux",
            "Juridictions internationales",
            "Calcul des montants",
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

    def test_echr_decisions_carry_the_court_credit(self) -> None:
        paragraphs = [p.text for p in _document(MEMO).paragraphs]
        echr = next(
            i
            for i, text in enumerate(paragraphs)
            if "CEDH, X c. Suisse" in text
        )
        following = paragraphs[echr + 1 :]
        assert "© ECHR-CEDH" in following
        # Only once, and only for the ECHR decision (the last one listed).
        assert paragraphs.count("© ECHR-CEDH") == 1
        assert "© ECHR-CEDH" not in paragraphs[:echr]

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
        assert "Das Wichtigste in Kürze" in text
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
    assert (
        format_amount(
            {
                "amount": 200,
                "currency": "CHF",
                "unit": "per_day",
                "context": "tort moral",
                "days": 22,
                "basis": "art. 429 CPP",
            },
            {"per_day": "par jour", "days": "jours"},
        )
        == "CHF 200 par jour — tort moral (22 jours; art. 429 CPP)"
    )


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


MEMO_V2: dict[str, Any] = {
    **MEMO,
    "assessment": {
        "scenarios": [
            {
                "id": "A",
                "condition": "Acquittement ou classement\x07",
                "outcome": "Indemnité due [L1].",
                "amount_range": "CHF 13'700 - 20'550",
                "citations": ["L1", "S1"],
            },
            {
                "id": "B",
                "condition": "Condamnation",
                "outcome": "Imputation sur la peine.",
            },
        ],
        "chances": {"rating": "good", "reason": "Acquittement probable [S1]"},
        "next_action": {
            "action": "Chiffrer et justifier les prétentions",
            "deadline": "Avant la clôture des débats [L1]",
            "citations": ["L1"],
        },
    },
    "amounts": {
        "summary": "Barème de CHF 200 par jour [S1].",
        "items": [
            {
                "label": "Tort moral",
                "value": "CHF 27'400",
                "citations": ["S1"],
                "days": 137,
                "basis": "art. 429 al. 1 let. c CPP",
            }
        ],
        "comparables": [
            {
                "source_id": "S1",
                "court": "Tribunal fédéral",
                "year": 2017,
                "amount": 200,
                "currency": "CHF",
                "unit": "per_day",
                "days": 22,
                "daily_rate": 200,
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "tort moral\x0cpour détention",
            },
            {"source_id": "S9", "amount": 5000, "currency": "CHF"},
        ],
    },
    "case_law": [
        {
            **MEMO["case_law"][0],
            "points": [
                {
                    "rule": "Le barème de 200 francs par jour est indicatif",
                    "quote": "en principe 200 francs par jour",
                    "pinpoint": "consid. 3.1",
                    "quote_verified": False,
                }
            ],
            "cited": ["ATF 149 IV 289", "ATF 146 IV 231"],
            "amounts": [
                {
                    "amount": 200,
                    "currency": "CHF",
                    "unit": "per_day",
                    "context": "tort moral",
                    "days": 22,
                    "basis": "art. 429 al. 1 let. c CPP",
                }
            ],
        },
        *MEMO["case_law"][1:],
    ],
    "draft": {
        "title": "Requête en indemnisation (art. 429 CPP)",
        "outline": ["Faits\x00 et détention subie", "Droit [L1]"],
    },
    "gaps": ["Aucune décision cantonale vaudoise trouvée"],
}


class TestMemoV2:
    """Optional keys of the memo contract and the lawyer's reading order."""

    def test_sections_follow_the_reading_order(self) -> None:
        document = _document(MEMO_V2, question="Indemnisation ?")
        top_level = [
            p.text for p in document.paragraphs if p.style.name == "Heading 1"
        ]
        assert top_level == [
            "Question",
            "En bref",
            "Scénarios",
            "Faits",
            "Calcul des montants",
            "Questions juridiques",
            "Arguments",
            "Procédure et délais",
            "Préparation de l'audience",
            "Projet d'acte",
            "Bases légales",
            "Jurisprudence",
            "Risques",
            "Lacunes de la recherche",
            "Questions complémentaires",
            "Vérification",
        ]
        second_level = [
            p.text for p in document.paragraphs if p.style.name == "Heading 2"
        ]
        assert second_level.index("Plan de plaidoirie") < second_level.index(
            "Liste de contrôle"
        )

    def test_bottom_line_has_chances_and_next_action(self) -> None:
        text = _text(_document(MEMO_V2))
        assert (
            "Chances de succès : bonnes — Acquittement probable "
            "[6B_1234/2020] (estimation indicative, non garantie)"
        ) in text
        assert (
            "Prochaine démarche : Chiffrer et justifier les prétentions"
            in text
        )
        assert (
            "Délai : Avant la clôture des débats [Art. 429 al. 1 let. c CPP]"
        ) in text

    def test_scenarios_branch_on_open_facts(self) -> None:
        document = _document(MEMO_V2)
        headings = [p.text for p in document.paragraphs]
        assert "A — Acquittement ou classement" in headings
        assert "B — Condamnation" in headings
        assert "Fourchette : CHF 13'700 - 20'550" in _text(document)

    def test_comparables_are_a_real_table(self) -> None:
        document = _document(MEMO_V2)
        tables = [
            [[cell.text for cell in row.cells] for row in table.rows]
            for table in document.tables
        ]
        items, comparables = tables
        assert items[0] == [
            "Poste",
            "Montant",
            "Jours",
            "Base légale",
            "Sources",
        ]
        assert items[1] == [
            "Tort moral",
            "CHF 27'400",
            "137",
            "art. 429 al. 1 let. c CPP",
            "6B_1234/2020",
        ]
        assert comparables[0] == [
            "Arrêt",
            "Tribunal",
            "Année",
            "Montant",
            "Jours",
            "Par jour",
            "Base légale",
            "Contexte",
        ]
        assert comparables[1] == [
            "6B_1234/2020",
            "Tribunal fédéral",
            "2017",
            "CHF 200 par jour",
            "22",
            "CHF 200",
            "art. 429 al. 1 let. c CPP",
            "tort moral pour détention",
        ]
        assert comparables[2] == ["S9", "", "", "CHF 5'000", "", "", "", ""]

    def test_decision_points_cited_cases_and_amount_details(self) -> None:
        document = _document(MEMO_V2)
        text = _text(document)
        bullets = [
            p.text
            for p in document.paragraphs
            if p.style.name == "List Bullet"
        ]
        assert "Le barème de 200 francs par jour est indicatif" in bullets
        assert (
            "« en principe 200 francs par jour » (consid. 3.1) "
            "[citation non retrouvée dans le texte]"
        ) in text
        assert "Jurisprudence citée : ATF 149 IV 289; ATF 146 IV 231" in text
        assert (
            "CHF 200 par jour — tort moral (22 jours; art. 429 al. 1 let. c "
            "CPP)"
        ) in bullets

    def test_draft_outline_is_numbered(self) -> None:
        lines = [p.text for p in _document(MEMO_V2).paragraphs]
        title = lines.index("Requête en indemnisation (art. 429 CPP)")
        assert lines[title + 1 : title + 3] == [
            "1. Faits et détention subie",
            "2. Droit [Art. 429 al. 1 let. c CPP]",
        ]

    def test_gaps_are_listed(self) -> None:
        assert "Aucune décision cantonale vaudoise trouvée" in _text(
            _document(MEMO_V2)
        )

    def test_new_sections_follow_the_memo_language(self) -> None:
        text = _text(_document({**MEMO_V2, "language": "it"}))
        for label in (
            "In breve",
            "Probabilità di successo",
            "Scenari",
            "Decisioni comparabili",
            "Bozza dell'atto",
            "Lacune della ricerca",
            "Giurisprudenza citata",
        ):
            assert label in text, label

    def test_memo_without_the_new_keys_has_none_of_their_sections(
        self,
    ) -> None:
        text = _text(_document(MEMO))
        for label in (
            "Scénarios",
            "Chances de succès",
            "Décisions comparables",
            "Projet d'acte",
            "Lacunes de la recherche",
            "Jurisprudence citée",
        ):
            assert label not in text, label

    def test_malformed_new_keys_are_ignored(self) -> None:
        memo = {
            "title": "T",
            "assessment": {"scenarios": "x", "chances": [], "next_action": 1},
            "amounts": {"comparables": [None, 3]},
            "draft": "not an object",
            "gaps": "not a list",
            "case_law": [{"citation": "X/1", "points": "x", "cited": 4}],
        }
        text = _text(_document(memo))
        assert "X/1" in text
        assert "Scénarios" not in text


ASSESSED_MEMO: dict[str, Any] = {
    **MEMO,
    "issues": [
        {"id": "I1", "question": "Droit à une indemnité"},
        {"id": "I2", "question": "Montant"},
    ],
    "case_law": [
        {
            **MEMO["case_law"][0],
            "stance": "adverse",
            "relevance_level": "high",
            "issues": ["I2", "I1", "I9"],
            "leading": True,
            "former_law": True,
        },
        {**MEMO["case_law"][1], "issues": [], "leading": False},
    ],
}


class TestDecisionAssessment:
    """One line per decision with the reading stage's assessment."""

    def test_each_decision_carries_its_assessment(self) -> None:
        paragraphs = [p.text for p in _document(ASSESSED_MEMO).paragraphs]
        heading = paragraphs.index(
            "6B_1234/2020 — Tribunal fédéral, 01.03.2021"
        )
        assert paragraphs[heading + 1] == (
            "Appréciation de l'assistant : défavorable · pertinence élevée · "
            "questions 1, 2 · arrêt de principe · ancien droit"
        )
        # Nothing recorded, nothing to say: no empty line.
        assert sum("Appréciation" in text for text in paragraphs) == 1

    def test_issue_headings_are_numbered_like_the_assessment(self) -> None:
        headings = [
            p.text
            for p in _document(ASSESSED_MEMO).paragraphs
            if p.style.name == "Heading 2"
        ]
        assert "1. Droit à une indemnité" in headings
        assert "2. Montant" in headings

    def test_assessment_follows_the_memo_language(self) -> None:
        text = _text(_document({**ASSESSED_MEMO, "language": "de"}))
        assert (
            "Einschätzung des Assistenten: ungünstig · hohe Bedeutung · "
            "Rechtsfragen 1, 2 · Leitentscheid · altes Recht"
        ) in text

    def test_memo_without_assessments_has_no_assessment_line(self) -> None:
        assert "Appréciation" not in _text(_document(MEMO))

    def test_unknown_values_are_ignored(self) -> None:
        memo = {
            "case_law": [
                {
                    "citation": "X/1",
                    "stance": "hostile",
                    "relevance_level": 3,
                    "issues": "I1",
                    "leading": "yes",
                }
            ]
        }
        assert "Appréciation" not in _text(_document(memo))
