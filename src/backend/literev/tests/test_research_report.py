"""Unit tests for the research memo Word export (``libs.research.report``).

DB- and request-free: the memo is a plain dict following the schema in
docs/legal-research.md. The produced ``.docx`` is re-opened with python-docx
to check what a lawyer would read. The order and labels come from
``src/frontend/src/lib/memo-labels.json``, the table the web page reads too;
the memo of the frontend tests (``research-memo-v2.json``) is rendered here
as well, so both renderers are checked on the same memo.
"""

from __future__ import annotations

import copy
import datetime
import json
import re

from io import BytesIO
from pathlib import Path
from typing import Any

import pytest

from docx import Document

from literev.libs.research.report import (
    LABELS_FILE,
    annex_sections,
    body_comparables,
    build_research_docx,
    format_amount,
    format_number,
    label_table,
    memo_labels,
    memo_sections,
    normalize_memo,
    report_filename,
    verification_line,
)
from lr_research import i18n

LANGUAGES = ("fr", "de", "it", "en")

# Typography of the rendered memo (ruff flags them in literals).
DASH = "\u2013"
TIMES = "\u00d7"

V2_FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "frontend"
    / "src"
    / "test"
    / "fixtures"
    / "research-memo-v2.json"
)

# A memo stored before v2: no next steps, calculation, kinds, conclusions,
# search trace or limits.
MEMO: dict[str, Any] = {
    "language": "fr",
    "title": "Indemnisation pour 4,5 mois de détention provisoire",
    "short_answer": "Une indemnité pour tort moral est due [L1]. Les "
    "tribunaux allouent **en principe** CHF 200 par jour [S1] [S2].",
    "facts": {
        "summary": "La cliente a subi 135 jours de détention provisoire.",
        "assumptions": ["La procédure s'est terminée par un acquittement."],
        "missing_facts": ["Les conditions concrètes de détention."],
    },
    "issues": [
        {
            "id": "I1",
            "question": "1. Droit à une indemnité pour la détention subie",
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
        "for": [{"text": "Détention longue [S1]", "citations": ["S1"]}],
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


def _v2() -> dict[str, Any]:
    memo = json.loads(V2_FIXTURE.read_text(encoding="utf-8"))
    memo.pop("_comment", None)
    return memo


def _document(memo: dict[str, Any], **kwargs: Any) -> Any:
    return Document(BytesIO(build_research_docx(memo, **kwargs)))


def _text(document: Any) -> str:
    paragraphs = "\n".join(p.text for p in document.paragraphs)
    cells = "\n".join(
        " | ".join(cell.text for cell in row.cells)
        for table in document.tables
        for row in table.rows
    )
    return f"{paragraphs}\n{cells}"


def _headings(document: Any, level: int = 1) -> list[str]:
    return [
        p.text
        for p in document.paragraphs
        if p.style is not None and p.style.name == f"Heading {level}"
    ]


def _blocks(document: Any) -> list[tuple[str, str]]:
    """Paragraphs and table rows in document order: ``(style, text)``."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    blocks: list[tuple[str, str]] = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            style = paragraph.style.name if paragraph.style is not None else ""
            blocks.append((style, paragraph.text))
        elif tag == "tbl":
            for row in Table(child, document).rows:
                blocks.append(
                    ("row", " | ".join(cell.text for cell in row.cells))
                )
    return blocks


def _between(document: Any, start: str, end: str | None) -> str:
    """The text from the Heading 1 ``start`` to the Heading 1 ``end``."""
    lines: list[str] = []
    inside = False
    for style, text in _blocks(document):
        if style == "Heading 1" and text == start:
            inside = True
        elif style == "Heading 1" and inside and (end is None or text == end):
            break
        if inside:
            lines.append(text)
    return "\n".join(lines)


def _page_one(document: Any) -> str:
    labels = memo_labels("fr")
    return _between(document, labels["sections"]["essentials"], None)


def _body(document: Any, language: str = "fr") -> str:
    """Everything before the appendix."""
    annex = memo_labels(language)["sections"]["annex"]
    lines: list[str] = []
    for style, text in _blocks(document):
        if style == "Heading 1" and text == annex:
            break
        lines.append(text)
    return "\n".join(lines)


def _expected_headings(memo: dict[str, Any], language: str) -> list[str]:
    labels = memo_labels(language)
    document = _document({**memo, "language": language})
    present = set(_headings(document))
    # Conclusions beside a pleading outline are headed « Projet d'acte ».
    titles = {
        key: labels["sections"][
            "draft"
            if key == "conclusions" and labels["sections"]["draft"] in present
            else key
        ]
        for key in memo_sections()
    }
    body = [titles[key] for key in memo_sections() if titles[key] in present]
    annexes = [
        labels["annexSections"][key]
        for key in annex_sections()
        if any(
            heading.endswith(f". {labels['annexSections'][key]}")
            for heading in present
        )
    ]
    return [
        *body,
        labels["sections"]["annex"],
        *(
            f"{chr(65 + position)}. {title}"
            for position, title in enumerate(annexes)
        ),
        labels["sections"]["followUp"],
    ]


# ---------------------------------------------------------------------------
# Order and labels: the same as the web page
# ---------------------------------------------------------------------------


class TestOrder:
    def test_v2_memo_follows_the_reading_order(self) -> None:
        document = _document(_v2(), question="Indemnisation ?")
        assert _headings(document) == [
            "L'essentiel",
            "À demander au client",
            "Chiffrage",
            "Analyse",
            "Risques et arguments adverses",
            "Procédure et délais",
            "Pièces à réunir",
            "Limites de la recherche",
            # Conclusions and the pleading outline.
            "Projet d'acte",
            "Annexes",
            "A. Jurisprudence",
            "B. Textes légaux",
            "C. Tableau complet des montants",
            "D. Méthode et vérification",
            "Questions complémentaires",
        ]
        assert _headings(document, 2) == ["1. Montant du tort moral"]
        # The disclaimer closes the memo.
        assert document.paragraphs[-1].text.startswith("Document de travail")

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_every_language_uses_the_shared_order_and_labels(
        self, language: str
    ) -> None:
        memo = {**_v2(), "language": language}
        assert _headings(_document(memo)) == _expected_headings(memo, language)
        # Every body section and appendix of the fixture is there.
        assert len(_headings(_document(memo))) == (
            len(memo_sections()) + 1 + len(annex_sections()) + 1
        )

    def test_old_memo_has_every_field_in_place(self) -> None:
        document = _document(MEMO, question="Indemnisation ?")
        assert _headings(document) == [
            "L'essentiel",
            "À demander au client",
            "Chiffrage",
            "Analyse",
            "Risques et arguments adverses",
            "Procédure et délais",
            "Pièces à réunir",
            "Projet d'acte",
            "Annexes",
            "A. Jurisprudence",
            "B. Textes légaux",
            "C. Tableau complet des montants",
            "D. Méthode et vérification",
            "Questions complémentaires",
        ]
        text = _text(document)
        for content in (
            "Les conditions concrètes de détention.",
            "Revenus perdus ?",
            "La procédure s'est terminée par un acquittement.",
            "Ordonnances de détention",
            "Calculer les jours de détention",
            "Principe, montant, intérêts",
            "Une phrase sans source.",
            "Dropped citation S9",
            "Le gain manqué est-il indemnisable ?",
            "Ne constitue pas un avis juridique.",
        ):
            assert content in text, content

    def test_page_one_is_followed_by_a_page_break(self) -> None:
        document = _document(_v2())
        blocks = [p for p in document.paragraphs]
        client = next(
            i for i, p in enumerate(blocks) if p.text == "À demander au client"
        )
        assert 'w:type="page"' in blocks[client - 1]._p.xml


class TestLabelTable:
    def test_every_language_has_the_same_keys_and_placeholders(self) -> None:
        def shape(value: Any) -> Any:
            if isinstance(value, dict):
                return {key: shape(item) for key, item in value.items()}
            return sorted(re.findall(r"\{\w+\}", str(value)))

        table = label_table()["labels"]
        assert sorted(table) == sorted(LANGUAGES)
        reference = shape(table["fr"])
        for language in LANGUAGES:
            assert shape(table[language]) == reference, language

    @pytest.mark.parametrize(
        "group", ["verifierRemovals", "verifierUnverified"]
    )
    def test_verifier_messages_are_the_engines(self, group: str) -> None:
        checked = 0
        for messages in label_table()[group].values():
            for key, templates in messages.items():
                # A message newer than the installed engine is checked once
                # the engine writes it.
                if key not in i18n._MESSAGES:
                    continue
                checked += 1
                for language in LANGUAGES:
                    assert (
                        templates[language] == i18n._MESSAGES[key][language]
                    ), (key, language)
        assert checked

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_unverified_markers_are_the_engines(self, language: str) -> None:
        # Older memos carry these markers in their text; the engine may no
        # longer write the figure markers, never a different wording.
        markers = memo_labels(language)["unverifiedMarkers"]
        engine = {
            "amount": "figure.unverified",
            "duration": "figure.unverified_days",
            "deadline": "deadline.to_verify",
        }
        assert markers["deadline"] == i18n.t("deadline.to_verify", language)
        for kind, key in engine.items():
            if key in i18n._MESSAGES:
                assert markers[kind] == i18n.t(key, language)

    def test_every_canton_is_named_in_every_language(self) -> None:
        cantons = label_table()["cantons"]
        assert len(cantons) == 26
        for names in cantons.values():
            assert sorted(names) == sorted(LANGUAGES)


# ---------------------------------------------------------------------------
# Page 1
# ---------------------------------------------------------------------------


class TestPageOne:
    def test_answer_amount_todo_risk_chances_and_verification(self) -> None:
        document = _document(_v2())
        page = _page_one(document)
        assert f"Montant : CHF 13'700 {DASH} 27'400" in page
        assert "Intérêts : 5 % dès la date moyenne de la détention" in page
        # The step whose deadline forfeits a right comes first, marked.
        assert (
            "Chiffrer et documenter les prétentions | dans le délai fixé par "
            "le Ministère public — droit perdu si le délai est manqué"
        ) in page
        assert page.index("Chiffrer et documenter") < page.index(
            "Recourir contre une indemnité"
        )
        assert "Risque principal : Prétention perdue" in page
        assert "Appréciation : Bonnes chances" in page
        assert "Fiabilité de la recherche : moyenne" in page
        assert (
            "1 extrait retrouvé mot pour mot dans les décisions citées · "
            "Retirés car introuvables dans la source : 1 montant · "
            "détails en annexe"
        ) in page

    def test_header_gives_forum_date_and_law_as_of(self) -> None:
        document = _document(
            _v2(),
            question="Indemnisation ?",
            created_at=datetime.datetime(2026, 11, 30, 10, 0),
        )
        assert document.paragraphs[2].text == (
            "Canton du for : Genève · Recherche du 30 novembre 2026 · "
            "Droit en vigueur au 1 janvier 2024"
        )
        assert document.paragraphs[3].text == "Question : Indemnisation ?"

    def test_old_memo_falls_back_to_amount_items_and_procedure(self) -> None:
        page = _page_one(_document(MEMO))
        assert "Tort moral : CHF 27'000 (6B_1234/2020)" in page
        assert (
            "Requête d'indemnisation | Avec la décision finale | "
            "Art. 429 al. 1 let. c CPP"
        ) in page
        assert "Risque principal : Réduction pour comportement fautif" in page

    def test_verification_never_reads_all_clear_after_removals(self) -> None:
        memo = normalize_memo(_v2())
        state, parts = verification_line(memo)
        assert state == "attention"
        assert "Retirés car introuvables dans la source : 1 montant" in parts

        clean = _v2()
        clean["verification"] = {
            **clean["verification"],
            "removed": 0,
            "unverified": 0,
            "warnings": [],
            "unsupported_statements": [],
        }
        state, parts = verification_line(normalize_memo(clean))
        assert state == "verified"
        assert parts == [
            "1 extrait retrouvé mot pour mot dans les décisions citées"
        ]

    def test_figures_an_old_memo_marked_unverified_are_counted(self) -> None:
        memo = _v2()
        memo["verification"]["warnings"] = []
        del memo["verification"]["removed"], memo["verification"]["unverified"]
        marker = memo_labels("fr")["unverifiedMarkers"]["amount"]
        memo["short_answer"] += f" Environ CHF 30'000 {marker}."
        state, parts = verification_line(normalize_memo(memo))
        assert state == "attention"
        assert "À vérifier : 1 montant" in parts

    def test_the_engines_counts_are_used(self) -> None:
        unverified = label_table()["verifierUnverified"]
        figure = unverified["figure"]["warn.number_unsourced"]["fr"]
        memo = _v2()
        memo["verification"].update(
            removed=3,
            unverified=2,
            warnings=[
                *memo["verification"]["warnings"],
                figure.format(value="CHF 30'000"),
            ],
        )
        state, parts = verification_line(normalize_memo(memo))
        assert state == "attention"
        assert parts[1:] == [
            "Retirés car introuvables dans la source : 1 montant, "
            "2 autres éléments",
            "À vérifier : 1 chiffre sans source, 1 autre point",
        ]
        memo["verification"].update(removed=2, unverified=1, warnings=[])
        state, parts = verification_line(normalize_memo(memo))
        assert state == "attention"
        assert parts[1:] == [
            "Retirés car introuvables dans la source : 2 éléments",
            "À vérifier : 1 point non vérifié",
        ]

    def test_no_verification_report_says_so(self) -> None:
        memo = {**_v2(), "verification": None}
        state, parts = verification_line(normalize_memo(memo))
        assert state == "unavailable"
        assert parts[0].startswith("Rapport de vérification indisponible")
        # No report, no method appendix to point to.
        assert "détails en annexe" not in _page_one(_document(memo))

    def test_former_law_flag_carries_its_reason(self) -> None:
        document = _document(_v2())
        assert "ancien droit" not in _body(document)
        assert "ancien droit : art. 429 CPP, modifié le 1.1.2024" in _text(
            document
        )


# ---------------------------------------------------------------------------
# Text: references, numbering, lawyer language
# ---------------------------------------------------------------------------


class TestText:
    def test_markers_become_one_parenthesis_of_references(self) -> None:
        text = _text(_document(MEMO))
        assert "est due (Art. 429 al. 1 let. c CPP)." in text
        assert "par jour (6B_1234/2020; ACPR/1/2021)." in text
        assert "[L1]" not in text
        assert "[S1" not in text
        assert ") (" not in text

    def test_a_reference_the_sentence_names_is_not_repeated(self) -> None:
        memo = copy.deepcopy(MEMO)
        memo["short_answer"] = "Selon l'arrêt 6B_1234/2020 [S1], c'est dû."
        memo["arguments"]["for"] = [
            {"text": "Détention longue [S1]", "citations": ["S1"]}
        ]
        text = _text(_document(memo))
        assert "Selon l'arrêt 6B_1234/2020, c'est dû." in text
        assert text.count("Détention longue (6B_1234/2020)") == 1
        assert "Détention longue (6B_1234/2020) (6B_1234/2020)" not in text

    def test_extra_citations_follow_the_text_with_a_space(self) -> None:
        memo = copy.deepcopy(MEMO)
        memo["arguments"]["for"] = [
            {"text": "Détention longue.", "citations": ["S1"]}
        ]
        assert "Détention longue. (6B_1234/2020)" in _text(_document(memo))

    def test_numbering_is_never_doubled(self) -> None:
        memo = {
            **_v2(),
            "issues": [
                {"id": "I1", "question": "1. Montant", "analysis": "x"},
                {"id": "I2", "question": "2) Délai", "analysis": "y"},
            ],
            "conclusions": ["1. Allouer CHF 1'000.", "2. Frais à l'État."],
        }
        document = _document(memo)
        assert _headings(document, 2) == ["1. Montant", "2. Délai"]
        lines = [p.text for p in document.paragraphs]
        assert "1. Allouer CHF 1'000." in lines
        assert "2. Frais à l'État." in lines
        assert not any(re.match(r"^\d+\.\s+\d+[.)]\s", line) for line in lines)
        assert not any(
            p.style is not None and p.style.name == "List Number"
            for p in document.paragraphs
        )

    def test_each_numbered_list_starts_at_one(self) -> None:
        memo = {
            "issues": [
                {"question": "Q1", "analysis": "Étapes :\n1. a\n2. b"},
                {"question": "Q2", "analysis": "1. c\n2. d"},
            ],
        }
        lines = [p.text for p in _document(memo).paragraphs]
        assert lines.index("1. a") < lines.index("2. b") < lines.index("1. c")
        assert "2. d" in lines

    def test_no_source_keys_or_issue_ids_in_the_body(self) -> None:
        memo = copy.deepcopy(MEMO)
        memo["risks"] = ["Rien trouvé dans chambre_penale pour I1 [L1]."]
        body = _body(_document(memo))
        assert "chambre_penale" not in body
        assert not re.search(r"\bI1\b", body)
        assert "question 1" in body

    def test_courts_with_no_results_go_to_the_method_appendix(self) -> None:
        document = _document(_v2())
        limits = _between(document, "Limites de la recherche", "Projet d'acte")
        assert "La pratique genevoise récente" in limits
        assert "Aucune décision trouvée" not in limits
        method = _between(
            document,
            "D. Méthode et vérification",
            "Questions complémentaires",
        )
        assert "Aucune décision trouvée dans : " in method
        assert "vd_tc" not in method
        assert "chambre_penale" not in method

    def test_markdown_lists_and_emphasis_are_kept(self) -> None:
        document = _document(MEMO)
        bullets = [
            p.text
            for p in document.paragraphs
            if p.style is not None and p.style.name == "List Bullet"
        ]
        assert "une indemnité" in bullets
        assert "une réparation du tort moral (6B_1234/2020)" in bullets
        bold = [
            run.text for p in document.paragraphs for run in p.runs if run.bold
        ]
        assert "en principe" in bold

    def test_the_memo_language_names_every_label(self) -> None:
        text = _text(_document({**MEMO, "language": "de"}))
        for label in ("Das Wichtigste", "Antwort", "Rechtliche Würdigung"):
            assert label in text
        for french in ("L'essentiel", "Réponse", "Chiffrage", "Annexes"):
            assert french not in text


# ---------------------------------------------------------------------------
# Amounts
# ---------------------------------------------------------------------------


class TestCalculation:
    def test_one_row_per_head_of_claim_then_the_other_items(self) -> None:
        amounts = _between(_document(_v2()), "Chiffrage", "Analyse")
        assert (
            "Tort moral | art. 429 al. 1 let. c CPP | "
            f"137 jours {TIMES} CHF 100 {DASH} 200 par jour | CHF 13'700 | "
            "CHF 27'400"
        ) in amounts
        assert "Intérêts moratoires | art. 73 al. 1 CO | 5 % l'an" in amounts
        # The item the component covers is not listed twice.
        assert amounts.count("Tort moral |") == 1

    def test_an_undetermined_amount_is_never_a_figure(self) -> None:
        memo = _v2()
        memo["amounts"]["calculation"].update(
            determined=False,
            low=13700,
            high=27400,
            text="Montant non déterminé : le taux n'est pas établi.",
            reason="le taux n'est pas établi",
        )
        page = _page_one(_document(memo))
        assert (
            "Montant : Montant non déterminé : le taux n'est pas établi"
            in (page)
        )
        assert f"CHF 13'700 {DASH} 27'400" not in page
        rows = _between(_document(memo), "Chiffrage", "Analyse")
        assert "CHF 13'700 |" not in rows

    def test_without_a_reason_the_line_is_bare(self) -> None:
        memo = _v2()
        memo["amounts"]["calculation"].update(
            determined=False,
            text="Montant non déterminé : 137 jours, CHF 27'400.",
            reason="",
        )
        page = _page_one(_document(memo)).split("\n")
        line = next(line for line in page if line.startswith("Montant : "))
        # The label and the sources, never the calculation's text.
        assert line.startswith("Montant : Montant non déterminé (Art. 429")
        assert "27'400" not in line
        assert "137 jours" not in line

    @pytest.mark.parametrize(
        "flag", [{}, {"determined": "true"}, {"determined": 1}]
    )
    def test_only_an_explicit_true_shows_a_figure(
        self, flag: dict[str, Any]
    ) -> None:
        memo = {
            "language": "fr",
            "short_answer": "Réponse.",
            "amounts": {
                "calculation": {
                    "text": f"137 jours {TIMES} CHF 200 = CHF 27'400",
                    "days": 137,
                    "rate": {"amount": 200, "currency": "CHF"},
                    "low": 13700,
                    "high": 27400,
                    "currency": "CHF",
                    **flag,
                }
            },
        }
        text = _text(_document(memo))
        assert "Montant : Montant non déterminé" in text
        assert "27'400" not in text
        assert "13'700" not in text

    def test_a_calculation_on_one_line_has_its_row(self) -> None:
        memo = {
            "language": "fr",
            "short_answer": "Réponse.",
            "amounts": {
                "calculation": {
                    "text": "137 jours à CHF 100 à 200 par jour",
                    "days": 137,
                    "rate": {"amount": 200, "currency": "CHF"},
                    "low_rate": {"amount": 100, "currency": "CHF"},
                    "low": 13700,
                    "high": 27400,
                    "currency": "CHF",
                    "determined": True,
                }
            },
        }
        amounts = _between(_document(memo), "Chiffrage", None)
        assert (
            f"Montant | 137 jours {TIMES} CHF 100 {DASH} 200 par jour | "
            "CHF 13'700 | CHF 27'400"
        ) in amounts


class TestComparables:
    def test_body_shows_awarded_amounts_only(self) -> None:
        document = _document(_v2())
        amounts = _between(document, "Chiffrage", "Analyse")
        assert "Décisions comparables" in amounts
        assert "CHF 15'000 au total" in amounts
        assert "CHF 30'000" not in amounts  # claimed
        assert "CHF 2'500" not in amounts  # costs
        assert "3 autres montants en annexe" in amounts
        annex = _between(
            document,
            "C. Tableau complet des montants",
            "D. Méthode et vérification",
        )
        for row in (
            "| alloué |",
            "| demandé |",
            "| frais |",
            "CHF 30 par jour | autre (peine, restitution) |",
        ):
            assert row in annex

    def test_old_comparables_stay_in_the_appendix(self) -> None:
        memo = copy.deepcopy(MEMO)
        memo["amounts"]["comparables"] = [
            {
                "source_id": "S1",
                "amount": 200,
                "currency": "CHF",
                "unit": "per_day",
            },
            {"source_id": "S1", "amount": 5000, "currency": "EUR"},
        ]
        rows, unclassified, more = body_comparables(normalize_memo(memo))
        assert (rows, more) == ([], 0)
        assert unclassified == 2
        document = _document(memo)
        amounts = _between(document, "Chiffrage", "Analyse")
        assert "Décisions comparables" not in amounts
        assert "2 montants extraits des décisions" in amounts
        annex = _between(
            document,
            "C. Tableau complet des montants",
            "D. Méthode et vérification",
        )
        assert "EUR 5'000 au total | non précisé" in annex

    def test_indemnities_compare_in_months_of_salary(self) -> None:
        memo = _v2()
        memo["amounts"]["comparables"] = [
            {
                **memo["amounts"]["comparables"][0],
                "amount": 11200,
                "unit": "total",
                "days": None,
                "months": 2,
                "daily_rate": None,
            }
        ]
        amounts = _between(_document(memo), "Chiffrage", "Analyse")
        assert "| Mois |" in amounts
        assert "CHF 11'200 au total | 2 |" in amounts
        assert format_amount(
            {"amount": 5600, "currency": "CHF", "unit": "per_month"},
            memo_labels("de"),
            "de",
        ) == ("CHF 5'600 pro Monat")

    def test_format_amount_follows_the_memo_language(self) -> None:
        fr = memo_labels("fr")
        assert (
            format_amount(
                {"amount": 10000, "currency": "CHF", "unit": "total"},
                fr,
                "fr",
            )
            == "CHF 10'000 au total"
        )
        assert (
            format_amount(
                {"amount": 12.5, "currency": "", "unit": "percent"}, fr, "fr"
            )
            == "12,5 %"
        )
        assert (
            format_amount(
                {"amount": 2500.5, "currency": "CHF", "unit": "per_day"},
                memo_labels("de"),
                "de",
            )
            == "CHF 2'500.5 pro Tag"
        )
        assert format_number(13700, "en") == "13,700"


# ---------------------------------------------------------------------------
# Appendix
# ---------------------------------------------------------------------------


class TestAppendix:
    def test_cited_decisions_are_cards_the_others_a_table(self) -> None:
        document = _document(_v2())
        case_law = _between(document, "A. Jurisprudence", "B. Textes légaux")
        assert "Tribunal fédéral, 6B_1111/2022, 1 février 2023" in case_law
        assert "« un montant de 200 francs par jour » (consid. 2.1)" in (
            case_law
        )
        assert "Autres décisions consultées" in case_law
        assert "6B_3333/2019 | Tribunal fédéral | 10 septembre 2019" in (
            case_law
        )

    def test_unverified_quotes_are_not_shown(self) -> None:
        assert "citation inventée" not in _text(_document(MEMO))

    def test_echr_text_carries_the_court_credit_once(self) -> None:
        paragraphs = [p.text for p in _document(MEMO).paragraphs]
        assert paragraphs.count("© ECHR-CEDH") == 1

    def test_statutes_show_their_text_and_link(self) -> None:
        text = _text(_document(MEMO))
        assert "Art. 429 al. 1 let. c CPP · RS 312.0 — Prétentions" in text
        assert "c. une réparation du tort moral." in text
        assert "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429" in text

    def test_method_names_sources_and_lists_every_search(self) -> None:
        memo = _v2()
        memo["search_trace"]["queries"].append(
            {"level": "federal", "language": "fr", "query": "tort AND moral"}
        )
        document = _document(memo)
        method = _between(
            document,
            "D. Méthode et vérification",
            "Questions complémentaires",
        )
        assert "Décisions examinées : 28" in method
        assert "Jurisprudence fédérale | 20 | 2 | 2" in method
        assert "Tribunal fédéral" in method
        assert "Références : 9 sur 9" in method
        # One line each, with what it looked for and the issues it served.
        assert (
            "Requêtes (2)\n"
            "FR · Règle · indemnité détention provisoire injustifiée tort "
            "moral · question 1\n"
            "FR · tort AND moral\n"
            "Recherches sémantiques (1)\n"
            "FR · Sémantique · Indemnité pour 137 jours de détention "
            "provisoire après un acquittement\n"
            "Requêtes non lancées (plafond) (1)\n"
            "DE · For · Genugtuung Untersuchungshaft Tagessatz · question 1"
        ) in method

    def test_searches_alone_make_the_method_appendix(self) -> None:
        memo = {
            "language": "fr",
            "short_answer": "Réponse.",
            "search_trace": {
                "similar": [
                    {"language": "fr", "query": "q", "kind": "similar"}
                ]
            },
        }
        assert "A. Méthode et vérification" in _headings(_document(memo))


# ---------------------------------------------------------------------------
# Nothing the page shows is left out of the Word memo
# ---------------------------------------------------------------------------


class TestComplete:
    def test_the_pleading_outline_stands_beside_the_conclusions(self) -> None:
        section = _between(_document(_v2()), "Projet d'acte", "Annexes").split(
            "\n"
        )
        start = section.index("Projet de conclusions")
        assert section[start + 1].startswith("1. Allouer à la prévenue")
        pleading = section.index("Plan de plaidoirie")
        assert pleading > start
        assert section[pleading + 1].startswith(
            "Rappeler l'acquittement et la durée de la détention (Art. 429"
        )

    def test_conclusions_alone_keep_their_heading(self) -> None:
        memo = _v2()
        memo["court_preparation"]["pleading_outline"] = []
        headings = _headings(_document(memo))
        assert "Projet de conclusions" in headings
        assert "Projet d'acte" not in headings

    def test_every_point_of_a_decision_is_written(self) -> None:
        text = _between(
            _document(_v2()), "A. Jurisprudence", "B. Textes légaux"
        )
        assert "Autres passages" in text
        # The point that quotes the main passage keeps its rule.
        assert "CHF 200 par jour pour une courte détention. (consid. 2.1)" in (
            text
        )
        assert (
            "Le taux diminue pour une longue détention. (consid. 2.3)\n"
            "« le montant journalier peut être réduit » — Extrait non vérifié"
        ) in text
        assert text.count("« un montant de 200 francs par jour »") == 1

    def test_the_other_decisions_keep_outcome_facts_and_assessment(
        self,
    ) -> None:
        rows = _between(
            _document(_v2()), "A. Jurisprudence", "B. Textes légaux"
        ).split("\n")
        header = rows.index(
            "Décision | Tribunal | Date | Issue | Ce qui a été jugé | "
            "Appréciation"
        )
        row = "\n".join(rows[header + 1 : header + 3])
        assert row.startswith(
            "6B_3333/2019 | Tribunal fédéral | 10 septembre 2019 | "
            "recours rejeté | L'indemnité pour tort moral"
        )
        # The holding is whole, the facts under it.
        assert (
            "dans la presse locale.\n"
            "Faits : Dix jours de détention, procédure classée. | "
            "défavorable · ancien droit : art. 429 CPP, modifié le 1.1.2024"
        ) in row

    def test_appendix_b_has_the_whole_article_and_the_uncited_ones(
        self,
    ) -> None:
        statutes = _between(
            _document(_v2()),
            "B. Textes légaux",
            "C. Tableau complet des montants",
        )
        assert (
            "Texte complet de l'article\n1 Si le prévenu est acquitté"
        ) in statutes
        assert "b. une indemnité pour le dommage économique" in statutes
        assert (
            "Autres dispositions trouvées, non citées\n"
            "Art. 431 al. 2 CPP — Mesures de contrainte illicites — "
            "Non cité dans le mémo."
        ) in statutes

    def test_uncited_articles_alone_make_appendix_b(self) -> None:
        memo = {
            "language": "fr",
            "short_answer": "Réponse.",
            "legal_bases": [{"id": "L5", "label": "Art. 431 al. 2 CPP"}],
        }
        assert "A. Textes légaux" in _headings(_document(memo))

    def test_a_scenario_range_has_references_not_markers(self) -> None:
        memo = _v2()
        memo["assessment"]["scenarios"] = [
            {
                "id": "A",
                "condition": "Acquittement",
                "outcome": "Indemnité",
                "amount_range": f"CHF 13'700 {DASH} 27'400 [S1]",
            }
        ]
        page = _page_one(_document(memo))
        assert f"CHF 13'700 {DASH} 27'400 (6B_1111/2022)" in page
        assert "[S1]" not in page

    def test_a_forfeiting_step_without_deadline_says_so(self) -> None:
        memo = _v2()
        memo["next_steps"] = [{**memo["next_steps"][1], "deadline": ""}]
        page = _page_one(_document(memo))
        assert "droit perdu si le délai est manqué" in page

    def test_each_figure_an_old_memo_marked_is_counted_once(self) -> None:
        markers = memo_labels("fr")["unverifiedMarkers"]
        amount, duration = markers["amount"], markers["duration"]
        memo = {
            **_v2(),
            "short_answer": f"Perte de gain CHF 11'200 {amount} ; en sus "
            f"CHF 0{DASH}33'600 {amount}.",
            "risks": [
                f"CHF 5'600 {TIMES} deux = CHF 11'200 [S1] {amount}.",
                f"Plafond CHF 33'600 {amount}, puis CHF 0{DASH}33'600 {amount}.",
                f"Deux à trois jours {duration} ; deux à trois jours {duration}.",
            ],
            "verification": {
                "citations_total": 9,
                "citations_verified": 9,
                "quotes_total": 1,
                "quotes_verified": 1,
            },
        }
        _, parts = verification_line(normalize_memo(memo))
        assert "À vérifier : 3 montants, 1 durée" in parts

    def test_an_object_in_a_list_reads_as_its_values(self) -> None:
        memo = normalize_memo(
            {
                "risks": [{"text": "Risque A", "note": "grave"}, "B", 3, None],
                "gaps": [["x", "y"]],
            }
        )
        assert memo["risks"] == ["Risque A — grave", "B", "3"]
        assert memo["gaps"] == ["x, y"]
        text = _text(_document({"risks": [{"a": 1}, {"text": "x"}]}))
        assert "{" not in text

    def test_an_article_given_as_a_list_keeps_one_paragraph_per_line(
        self,
    ) -> None:
        memo = normalize_memo(
            {
                "legal_bases": [
                    {
                        "id": "L1",
                        "label": "art. 429 CPP",
                        "text": "1 Al. 1.\n2 Al. 2.",
                    },
                    {
                        "id": "L2",
                        "label": "art. 430 CPP",
                        "text": ["Al. 1", {"x": "Al. 2"}],
                    },
                ]
            }
        )
        assert memo["legal_bases"][0]["text"] == "1 Al. 1.\n2 Al. 2."
        assert memo["legal_bases"][1]["text"] == "Al. 1\nAl. 2"


class TestLabelFile:
    def test_the_table_ships_beside_the_backend(self) -> None:
        assert LABELS_FILE.is_file()
        assert label_table()["labels"]["fr"]["sections"]["essentials"]

    def test_a_missing_table_says_where_it_should_be(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        label_table.cache_clear()
        monkeypatch.setattr(
            "literev.libs.research.report.LABELS_FILE",
            tmp_path / "memo-labels.json",
        )
        try:
            with pytest.raises(RuntimeError, match=r"memo-labels\.json"):
                label_table()
        finally:
            label_table.cache_clear()


# ---------------------------------------------------------------------------
# Robustness
# ---------------------------------------------------------------------------


def test_minimal_memo_still_renders() -> None:
    text = _text(_document({}, question="Une question ?"))
    assert "Une question ?" in text
    assert "Document de travail généré automatiquement" in text


def test_malformed_fields_are_ignored() -> None:
    memo = {
        "title": "T",
        "issues": "not a list",
        "legal_bases": [None, "x"],
        "case_law": [{"level": "unknown", "citation": "X/1"}],
        "amounts": [],
        "assessment": {"scenarios": "x", "chances": [], "next_action": 1},
        "next_steps": "x",
        "conclusions": {"a": 1},
        "search_trace": 3,
        "verification": {"citations_total": "a"},
    }
    assert "X/1" in _text(_document(memo))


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
                "quote_verified": True,
            }
        ],
    }
    document = _document(memo, question="Indemnisation\x07 possible ?")
    text = _text(document)
    assert document.paragraphs[0].text == "Indemnisation"
    assert "Indemnisation possible ?" in text
    assert "« fin de page début de la suivante »" in text


def test_report_filename_is_ascii() -> None:
    assert (
        report_filename("Indemnisation pour détention : 4,5 mois")
        == "indemnisation-pour-detention-4-5-mois.docx"
    )
    assert report_filename("") == "literev-research.docx"
