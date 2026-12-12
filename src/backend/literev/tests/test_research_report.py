"""Unit tests for the research memo Word export (``libs.research.report``).

DB- and request-free: the memo is a plain dict following the schema in
docs/legal-research.md. The produced ``.docx`` is re-opened with python-docx
to check what a lawyer would read. The order and labels come from
``src/frontend/src/lib/memo-labels.json``, the table the web page reads too;
the memo of the frontend tests (``research-memo-v2.json``) is rendered here
as well, so both renderers are checked on the same memo. Most tests read
the full dossier (``mode="full"``, the export as it was before the note);
``TestNote`` and the tests after it read the note, and the PDF tests run
LibreOffice when it is installed.
"""

from __future__ import annotations

import copy
import datetime
import json
import re
import shutil
import time

from io import BytesIO
from pathlib import Path
from typing import Any

import pytest

from docx import Document
from pypdf import PdfReader

from literev.libs.research import report_pdf
from literev.libs.research.report import (
    LABELS_FILE,
    annex_sections,
    basis_match,
    basis_parts,
    body_comparables,
    build_research_docx,
    cited_provisions,
    covered_by_step,
    decision_path,
    format_amount,
    format_number,
    full_sections,
    issue_arguments,
    issue_for,
    label_table,
    memo_labels,
    memo_sections,
    normalize_memo,
    note_todo,
    report_filename,
    verification_line,
)
from literev.libs.research.report_pdf import (
    PdfConversionError,
    PdfConverterBusy,
    build_research_pdf,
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

# The comparables of rep1 (G1) beside fictitious decisions, shared with the
# page's tests: one row per decision, the client's basis and duration first.
COMPARABLES_FIXTURE = V2_FIXTURE.with_name("research-comparables.json")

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
    """The full dossier, unless ``mode`` says otherwise."""
    kwargs.setdefault("mode", "full")
    return Document(BytesIO(build_research_docx(memo, **kwargs)))


def _note(memo: dict[str, Any], **kwargs: Any) -> Any:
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
        for key in full_sections()
    }
    body = [titles[key] for key in full_sections() if titles[key] in present]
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
            len(full_sections()) + 1 + len(annex_sections()) + 1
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
        # The figure on its own line, right after the answer.
        assert f"Montant\nCHF 13'700 {DASH} 27'400\n" in page
        assert page.index("Montant") < page.index("À faire")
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
        assert document.paragraphs[1].text == "Dossier complet"
        assert document.paragraphs[3].text == (
            "Canton du for : Genève · Recherche du 30 novembre 2026 · "
            "Droit en vigueur au 1 janvier 2024"
        )
        assert document.paragraphs[4].text == "Question : Indemnisation ?"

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
            f"137 jours {TIMES} CHF 100 {DASH} 200 par jour | "
            f"CHF 13'700 {DASH} 27'400 |"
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
        assert "| CHF 13'700" not in rows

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
            f"CHF 13'700 {DASH} 27'400"
        ) in amounts

    def test_a_single_figure_is_not_shown_as_a_range(self) -> None:
        # A lawyer's review of the G1 dossier: « Bas » and « Haut » both at
        # CHF 27'400 read as a range where there is one figure.
        memo = _v2()
        memo["amounts"]["calculation"].update(low=27400, high=27400)
        component = memo["amounts"]["calculation"]["components"][0]
        component.update(low=27400, high=27400)
        amounts = _between(_document(memo), "Chiffrage", "Analyse")
        assert "Poste | Base | Calcul | Montant | Sources" in amounts
        assert "| CHF 27'400 |" in amounts
        assert "| Bas |" not in amounts and "| Haut |" not in amounts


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

    def test_one_row_per_decision_the_clients_basis_and_duration_first(
        self,
    ) -> None:
        # rep1 (G1): all five rows were ACPR/604/2022 (24 days, economic
        # loss, defence costs, art. 434 CPP), beside awards for 120 and 150
        # days; only 19 % of the G1 rows were within 68-274 days.
        memo = json.loads(COMPARABLES_FIXTURE.read_text(encoding="utf-8"))
        rows, unclassified, more = body_comparables(normalize_memo(memo))
        assert [[row["source_id"], row["amount"]] for row in rows] == memo[
            "_expected"
        ]
        assert (unclassified, more) == (0, 10 - 5)
        amounts = _between(_document(memo), "Chiffrage", "Annexes")
        assert amounts.count("ACPR/604/2022") == 1
        for other in ("29'409", "8'100", "1'931"):
            assert other not in amounts

    def test_a_basis_is_its_article_paragraph_and_letter(self) -> None:
        assert basis_parts("Art. 429 Abs. 1 lit. c StPO") == ("429", "1", "c")
        assert basis_parts("art. 429 cpv. 1 lett. c CPP") == ("429", "1", "c")
        assert basis_parts("art. 336c CO") == ("336c", "", "")
        assert basis_parts("tort moral") is None
        line = "art. 429 al. 1 let. c CPP"
        assert basis_match("Art. 429 Abs. 1 lit. c StPO", line) == 0
        assert basis_match("art. 429 CPP", line) == 1
        assert basis_match("", line) == 1
        assert basis_match("art. 429 al. 1 let. a CPP", line) == 2
        assert basis_match("art. 434 CPP", line) == 2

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

    def test_searches_after_reading_carry_their_kind(self) -> None:
        memo = _v2()
        memo["search_trace"]["queries"].append(
            {
                "language": "fr",
                "query": "429 CPP activité lucrative salaire hypothétique",
                "kind": "after_reading",
                "issues": ["I1"],
            }
        )
        assert (
            "FR · Après lecture · 429 CPP activité lucrative salaire "
            "hypothétique · question 1"
        ) in _text(_document(memo))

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

    @pytest.mark.parametrize(
        ("ceiling", "headline"),
        [(True, "CHF 27'400 avant réduction"), (False, "CHF 27'400")],
    )
    def test_a_single_figure_leads_the_amount(
        self, ceiling: bool, headline: str
    ) -> None:
        memo = _v2()
        calculation = memo["amounts"]["calculation"]
        calculation.update(low=27400, high=27400, ceiling=ceiling)
        page = _page_one(_document(memo))
        assert f"Montant\n{headline}\n" in page

    def test_a_scenario_range_shows_no_sources(self) -> None:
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
        # Page 1's tables are a summary: the answer and the body cite.
        assert (
            f"A. Acquittement | Indemnité | CHF 13'700 {DASH} 27'400\n" in page
        )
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


def _links(document: Any) -> list[tuple[str, str]]:
    """Every hyperlink of a document: ``(text, target)``, in order."""
    from docx.oxml.ns import qn

    rels = document.part.rels
    return [
        (
            "".join(t.text or "" for t in link.iter(qn("w:t"))),
            rels[link.get(qn("r:id"))].target_ref,
        )
        for link in document.element.body.iter(qn("w:hyperlink"))
    ]


APP = "https://literev.example/"
S1_PAGE = (
    "https://literev.example/decision/bundesgericht/FIXTURE_V2_6B-1111-2022/"
)


class TestDecisionLinks:
    """Each decision links to its page in the app (6-F8)."""

    def test_the_path_is_encoded_as_the_page_encodes_it(self) -> None:
        decision = {"source": "bundesgericht", "record_key": "CH/6B 1?x"}
        assert decision_path(decision) == (
            "/decision/bundesgericht/CH%2F6B%201%3Fx/"
        )
        assert decision_path({"source": "echr", "record_key": ""}) == ""

    def test_the_note_links_each_decision_of_appendix_a(self) -> None:
        links = _links(_note(_v2(), app_url=APP))
        assert ("6B_1111/2022", S1_PAGE) in links
        assert (
            "AARP/222/2021",
            "https://literev.example/decision/chambre_penale/"
            "FIXTURE_V2_AARP-222-2021/",
        ) in links
        # The comparables link their decision too.
        assert [text for text, _ in links].count("6B_1111/2022") == 2
        # The link is the citation: the row's text is unchanged.
        case_law = _between(
            _note(_v2(), app_url=APP), "A. Jurisprudence", "B. Textes légaux"
        )
        assert "6B_1111/2022\nTribunal fédéral, 1 février 2023" in case_law

    def test_the_full_dossier_links_its_cards_and_tables(self) -> None:
        links = _links(_document(_v2(), app_url=APP))
        texts = dict(links)
        assert (
            "Tribunal fédéral, 6B_1111/2022, 1 février 2023, consid. 2.1"
            in texts
        )
        # The decisions consulted and not cited, in their table.
        assert texts["6B_3333/2019"].endswith(
            "/decision/bundesgericht/FIXTURE_V2_6B-3333-2019/"
        )
        assert all(url.startswith(APP) for _, url in links)

    def test_no_link_without_the_app_url_or_a_record_key(self) -> None:
        def decisions(links: list[tuple[str, str]]) -> list[tuple[str, str]]:
            # Appendix B links each article to Fedlex.
            return [link for link in links if "fedlex" not in link[1]]

        assert decisions(_links(_note(_v2()))) == []
        memo = _v2()
        for decision in memo["case_law"]:
            decision.pop("record_key")
        assert decisions(_links(_note(memo, app_url=APP))) == []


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


# ---------------------------------------------------------------------------
# The note (« The note and the full dossier » in docs/legal-research.md)
# ---------------------------------------------------------------------------


def _cells(document: Any) -> list[str]:
    return [
        cell.text
        for table in document.tables
        for row in table.rows
        for cell in row.cells
    ]


def _step(action: str, **fields: Any) -> dict[str, Any]:
    return {
        "action": action,
        "deadline": fields.pop("deadline", ""),
        "trigger": fields.pop("trigger", ""),
        "authority": fields.pop("authority", ""),
        "citations": fields.pop("citations", []),
        "forfeiture": fields.pop("forfeiture", False),
        **fields,
    }


class TestNote:
    def test_the_note_follows_the_page_order(self) -> None:
        document = _note(_v2(), question="Indemnisation ?")
        assert document.paragraphs[1].text == "Note de recherche"
        assert _headings(document) == [
            "L'essentiel",
            # What is established and what remains to prove, before the
            # analysis (a lawyer's review of the G1 dossier).
            "Faits : établi et à démontrer",
            "Analyse",
            "Chiffrage",
            # The risks and the arguments against are under the issue they
            # concern: nothing is left for « Risques et arguments adverses ».
            "Procédure et délais",
            "Limites de la recherche",
            "Projet d'acte",
            "Annexes",
            "A. Jurisprudence",
            "B. Textes légaux",
            # No table of every amount, no method: page 1 points to the
            # page and the full dossier.
            "Questions complémentaires",
        ]
        assert document.paragraphs[-1].text.startswith("Document de travail")

    def test_the_note_is_the_default(self) -> None:
        memo = _v2()
        assert _blocks(_note(memo)) == _blocks(_note(memo, mode="note"))
        assert _blocks(_note(memo)) != _blocks(_document(memo))
        with pytest.raises(ValueError):
            build_research_docx(memo, mode="compact")

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_every_language_has_the_note_labels(self, language: str) -> None:
        labels = memo_labels(language)
        document = _note({**_v2(), "language": language})
        headings = _headings(document)
        sections = [
            labels["sections"][key]
            for key in memo_sections()
            if labels["sections"][key] in headings
        ]
        assert headings[: len(sections)] == sections
        assert labels["sections"]["toComplete"] in headings
        text = _text(document)
        for key in ("exportNote", "issueFor", "issueAgainst"):
            assert labels[key] in text, key
        assert labels["exportFull"] not in text

    def test_each_issue_names_its_statutes_never_their_text(self) -> None:
        document = _note(_v2())
        body = _body(document)
        # Appendix B gives no text: no pointer to it.
        assert (
            "Textes cités : Art. 429 al. 1 let. c CPP · Art. 73 al. 1 CO\n"
        ) in body
        assert "« 1 Si le prévenu est acquitté" not in body
        # The full dossier points to its appendix B, which quotes them once.
        full_document = _document(_v2())
        full = _body(full_document)
        assert (
            "Textes cités : Art. 429 al. 1 let. c CPP · Art. 73 al. 1 CO"
            " (texte en annexe B)\n"
        ) in full
        assert "« 1 Si le prévenu est acquitté" not in full
        assert "1 Si le prévenu est acquitté" in _between(
            full_document, "B. Textes légaux", None
        )
        # The statutes named are not repeated among the sources.
        assert "Sources : Art. 429" not in full
        assert "Sources :" not in body

    def test_a_full_dossier_issue_opens_with_its_conclusion(self) -> None:
        analysis = _between(_document(_v2()), "Analyse", "Risques")
        assert analysis.index("Conclusion :") < analysis.index(
            "Degré de confiance :"
        )

    def test_arguments_and_risks_go_under_their_issue(self) -> None:
        analysis = _between(_note(_v2()), "Analyse", "Chiffrage").split("\n")
        start = analysis.index("Pour")
        assert analysis[start : start + 5] == [
            "Pour",
            "Détention longue et acquittement complet. "
            "(Art. 429 al. 1 let. c CPP)",
            "Contre",
            # The argument against, then the second risk.
            "Le taux journalier est réduit pour une longue détention. "
            "(6B_1111/2022)",
            "Réduction du taux pour une longue détention (6B_1111/2022).",
        ]
        # The first risk is page 1's main risk only.
        assert "Prétention perdue" not in "\n".join(analysis)
        assert "Arguments en faveur" not in analysis

    def test_page_one_does_three_things_and_points_to_the_procedure(
        self,
    ) -> None:
        memo = _v2()
        memo["next_steps"] = [
            _step(
                "Recourir",
                deadline="Recours écrit motivé dans les dix jours dès la "
                "notification (art. 396 al. 1 CPP)",
                deadline_short="10 jours",
                trigger="notification",
                authority="Chambre pénale de recours",
                forfeiture=True,
                citations=["L4"],
            ),
            _step(
                "Annoncer l'appel",
                deadline="dans les dix jours",
                forfeiture=True,
            ),
            _step("Réunir les pièces", deadline="sans délai"),
            # The procedure step's words: listed there already.
            _step(
                "1. Chiffrer et documenter les prétentions",
                deadline="dans le délai fixé",
            ),
            _step(
                "Consulter le dossier",
                deadline="dès que possible",
                deadline_short="sans délai",
                trigger="ouverture de l'instruction",
                authority="Ministère public",
            ),
        ]
        document = _note(memo)
        page = _page_one(document)
        todo = page.split("À faire\n", 1)[1]
        # No sources on page 1: the body cites them.
        assert todo.startswith(
            "Action | Délai\n"
            "Recourir | 10 jours — droit perdu si le délai est manqué\n"
            "Annoncer l'appel | dans les dix jours — droit perdu si le délai "
            "est manqué\n"
            "Réunir les pièces | sans délai\n"
        )
        assert "Recours écrit motivé" not in page
        assert "Point de départ" not in page
        assert "Consulter le dossier" not in page
        assert (
            "Tous les délais, autorités et points de départ : voir "
            "« Procédure et délais »."
        ) in page
        # Every next step, page 1's included, with trigger and authority;
        # the one a procedure step already is, once.
        procedure = _between(document, "Procédure et délais", "À compléter")
        # The short deadline leads, the deadline in full under it.
        assert (
            "Autres actions\n"
            "Action | Délai | Point de départ | Autorité | Base\n"
            "Recourir | 10 jours — droit perdu si le délai est manqué\n"
            "Recours écrit motivé dans les dix jours dès la notification "
            "(art. 396 al. 1 CPP) | "
            "notification | Chambre pénale de recours | Art. 396 al. 1 CPP\n"
            "Annoncer l'appel | dans les dix jours — droit perdu si le délai "
            "est manqué |  |  | \n"
            "Réunir les pièces | sans délai |  |  | \n"
            "Consulter le dossier | sans délai\ndès que possible | "
            "ouverture de l'instruction | Ministère public | "
        ) in procedure
        assert procedure.count("Chiffrer et documenter") == 1

        rows, others = note_todo(normalize_memo(memo))
        assert [row["action"] for row in rows] == [
            "Recourir",
            "Annoncer l'appel",
            "Réunir les pièces",
        ]
        assert [row["action"] for row in others] == [
            "Recourir",
            "Annoncer l'appel",
            "Réunir les pièces",
            "Consulter le dossier",
        ]

    def test_a_next_step_a_procedure_step_says_is_listed_once(self) -> None:
        # G1 research 13: page 1's first action under the first step.
        memo = _v2()
        memo["procedure"] = [
            {
                "step": "Contrôler le stade et les notifications",
                "details": "Obtenir les actes et identifier si une décision "
                "sujette à recours a été communiquée.",
                "deadline": "Art. 396 al. 1 CPP : dix jours dès la "
                "notification pour le recours [L4]",
                "citations": ["L4"],
            }
        ]
        memo["next_steps"] = [
            _step(
                "Obtenir immédiatement les décisions et leurs notifications",
                deadline="Recours dans les dix jours dès la notification, "
                "art. 396 al. 1 CPP [L4]",
            ),
            _step(
                "Réunir les preuves du revenu et des frais de défense",
                deadline="avant le délai de justification",
            ),
        ]
        normalized = normalize_memo(memo)
        assert covered_by_step(
            normalized["next_steps"][0], normalized["procedure"]
        )
        rows, others = note_todo(normalized)
        assert [row["action"] for row in rows] == [
            "Obtenir immédiatement les décisions et leurs notifications",
            "Réunir les preuves du revenu et des frais de défense",
        ]
        assert [row["action"] for row in others] == [
            "Réunir les preuves du revenu et des frais de défense"
        ]

    def test_the_next_steps_alone_make_the_procedure_section(self) -> None:
        memo = {**_v2(), "procedure": []}
        document = _note(memo)
        assert "Tous les délais" in _page_one(document)
        procedure = _between(document, "Procédure et délais", "À compléter")
        assert procedure.startswith(
            "Procédure et délais\nAutres actions\n"
            "Action | Délai | Point de départ | Autorité | Base\n"
            "Chiffrer et documenter les prétentions |"
        )

    def test_without_steps_page_one_points_nowhere(self) -> None:
        memo = {**_v2(), "procedure": [], "next_steps": []}
        document = _note(memo)
        assert "Tous les délais" not in _page_one(document)
        assert "Procédure et délais" not in _headings(document)

    def test_the_procedure_leads_with_the_short_deadline_then_the_full(
        self,
    ) -> None:
        # rep28: « 30 jours dès notification » alone lost « de l'expédition
        # complète » and the suspension caveat of art. 100 al. 1 LTF.
        memo = _v2()
        memo["procedure"][0]["deadline_short"] = "délai fixé par l'autorité"
        memo["procedure"].append(
            {
                "step": "Recours au Tribunal fédéral",
                "deadline": "Selon l'art. 100 al. 1 LTF, 30 jours dès la "
                "notification de l'expédition complète, sous réserve des "
                "règles de suspension applicables",
                "deadline_short": "30 jours dès notification",
            }
        )
        document = _note(memo)
        procedure = _between(document, "Procédure et délais", "À compléter")
        assert (
            "| délai fixé par l'autorité\n"
            "dans le délai fixé par le Ministère public |"
        ) in procedure
        assert (
            "| 30 jours dès notification\nSelon l'art. 100 al. 1 LTF, 30 "
            "jours dès la notification de l'expédition complète, sous "
            "réserve des règles de suspension applicables |"
        ) in procedure
        # The short deadline leads, in bold.
        cell = next(
            cell
            for table in document.tables
            for row in table.rows
            for cell in row.cells
            if cell.text.startswith("30 jours dès notification")
        )
        runs = cell.paragraphs[0].runs
        assert runs[0].text == "30 jours dès notification"
        assert runs[0].bold
        assert not any(run.bold for run in runs[1:] if "Selon" in run.text)
        # The full dossier keeps the deadline as written.
        full = _between(
            _document(memo), "Procédure et délais", "Pièces à réunir"
        )
        assert "| dans le délai fixé par le Ministère public |" in full
        assert "délai fixé par l'autorité" not in full

    def test_without_a_short_deadline_the_deadline_shows(self) -> None:
        memo = _v2()
        page = _page_one(_note(memo))
        assert (
            "Chiffrer et documenter les prétentions | dans le délai fixé par "
            "le Ministère public — droit perdu si le délai est manqué"
        ) in page
        procedure = _between(
            _note(memo), "Procédure et délais", "Limites de la recherche"
        )
        assert "| dans le délai fixé par le Ministère public |" in procedure

    def test_to_complete_merges_the_client_questions_and_documents(
        self,
    ) -> None:
        section = _between(
            _note(_v2(), question="Indemnisation ?"),
            "Faits : établi et à démontrer",
            "Analyse",
        )
        assert section.split("\n") == [
            "Faits : établi et à démontrer",
            "Questions au client",
            "Les dates exactes d'arrestation et de libération.",
            "Quelles sont les dates exactes d'arrestation et de libération ?",
            "Pièces",
            "☐ Décisions de mise en détention et de libération",
            "☐ Réunir l'ordonnance d'acquittement",
            "Hypothèses retenues : La détention n'a pas été imputée sur une "
            "autre peine.",
            "Faits retenus : La cliente a été détenue 137 jours puis "
            "acquittée.",
        ]

    def test_to_complete_by_theme(self) -> None:
        memo = _v2()
        memo["to_complete"] = [
            {
                "theme": "Détention",
                "questions": ["Quelles sont les dates exactes ?"],
                "documents": ["ordres de détention", "décision de libération"],
            },
            {"theme": "Revenus", "questions": [], "documents": ["relevés"]},
            {"theme": "", "questions": [], "documents": []},
            "pas un thème",
        ]
        section = _between(
            _note(memo, question="Indemnisation ?"),
            "Faits : établi et à démontrer",
            "Analyse",
        )
        assert section.split("\n")[:6] == [
            "Faits : établi et à démontrer",
            "Détention",
            "Quelles sont les dates exactes ?",
            "Pièces : ordres de détention; décision de libération",
            "Revenus",
            "Pièces : relevés",
        ]
        assert "Questions au client" not in section
        assert "Réunir l'ordonnance" not in section
        assert "Hypothèses retenues" in section
        # The full dossier shows the lists the themes come from.
        headings = _headings(_document(memo))
        assert "À demander au client" in headings
        assert "Faits : établi et à démontrer" not in headings

    def test_established_facts_come_before_what_to_prove(self) -> None:
        """A lawyer's review of the G1 dossier: what the question
        establishes apart from what remains to be proven, each theme with
        the claim it decides."""
        memo = _v2()
        memo["facts"]["established"] = [
            "La cliente a fait 4,5 mois de détention préventive à Genève."
        ]
        memo["to_complete"] = [
            {
                "theme": "Revenus",
                "stakes": "perte de gain",
                "questions": ["Quels étaient ses revenus déclarés ?"],
                "documents": ["avis de taxation"],
            }
        ]
        section = _between(
            _note(memo, question="Indemnisation ?"),
            "Faits : établi et à démontrer",
            "Analyse",
        )
        assert section.split("\n")[:7] == [
            "Faits : établi et à démontrer",
            "Établi (selon la question)",
            "La cliente a fait 4,5 mois de détention préventive à Genève.",
            "À démontrer",
            "Revenus",
            "Enjeu : perte de gain",
            "Quels étaient ses revenus déclarés ?",
        ]
        client = _between(
            _document(memo, question="Indemnisation ?"),
            "À demander au client",
            "Chiffrage",
        )
        assert client.split("\n")[1:3] == [
            "Établi (selon la question)",
            "La cliente a fait 4,5 mois de détention préventive à Genève.",
        ]

    def test_appendix_a_is_a_table_and_counts_the_others(self) -> None:
        document = _note(_v2())
        case_law = _between(document, "A. Jurisprudence", "B. Textes légaux")
        assert "Décision | Ce qui a été jugé" in case_law
        assert (
            "6B_1111/2022\nTribunal fédéral, 1 février 2023\n"
            "recours partiellement admis\nquestion 1 | CHF 200 par jour"
        ) in case_law
        # One line per decision: no quote; the others are counted, never
        # listed (the page and the full dossier give them).
        assert "Extrait vérifié" not in case_law
        assert "6B_3333/2019" not in case_law
        assert (
            "1 autre décision consultée, non citée : détail dans "
            "l'application et le dossier complet."
        ) in case_law

    def test_appendix_a_rows_give_the_holding_only(self) -> None:
        memo = _v2()
        memo["case_law"][0]["points"].append(
            {
                "rule": "Le montant journalier est réduit pour plusieurs mois.",
                "quote": "Lorsque la détention injustifiée dure plusieurs "
                "mois, le montant journalier doit en règle générale être "
                "réduit",
                "pinpoint": "consid. 3.1",
                "quote_verified": True,
            }
        )
        case_law = _between(
            _note(memo), "A. Jurisprudence", "B. Textes légaux"
        )
        assert (
            "| CHF 200 par jour pour une courte détention ; le taux diminue "
            "pour une longue détention.\n"
        ) in case_law
        for left_out in ("Faits :", "Autres passages", "Extrait vérifié"):
            assert left_out not in case_law
        # The full dossier keeps every point.
        full = _text(_document(memo))
        for point in memo["case_law"][0]["points"]:
            assert point["rule"] in full

    def test_an_unverified_quote_is_not_shown(self) -> None:
        text = _text(_note(MEMO))
        assert "citation inventée" not in text
        assert "ACPR/1/2021" in text

    def test_appendix_b_names_each_cited_article_once(self) -> None:
        statutes = _between(
            _note(_v2()), "B. Textes légaux", "Questions complémentaires"
        )
        assert "Art. 429 al. 1 let. c CPP — Prétentions" in statutes
        # No text: the page and the full dossier give it.
        assert "c. une réparation du tort moral" not in statutes
        assert "Art. 431 al. 2 CPP" not in statutes
        assert (
            "1 autre disposition trouvée, non citée : texte dans "
            "l'application et le dossier complet."
        ) in statutes

    def test_the_note_has_no_method_appendix(self) -> None:
        document = _note(_v2())
        assert not any("Méthode" in h for h in _headings(document))
        line = _page_one(document).rstrip().split("\n")[-1]
        assert line.endswith(
            "détails dans l'application et le dossier complet"
        )
        # A quote found verbatim is no legal review of its reading.
        assert line.startswith(
            "Contrôle automatique, non une validation juridique : "
        )
        full = _text(_document(_v2()))
        assert "Méthode et vérification" in full
        assert "Références : 9 sur 9" in full

    def test_the_amounts_table_is_counted_in_chiffrage(self) -> None:
        document = _note(_v2())
        amounts = _between(document, "Chiffrage", "Procédure et délais")
        assert "Décisions comparables" in amounts
        assert "5 montants relevés dans les décisions : voir le dossier " in (
            amounts
        )
        assert "en annexe" not in amounts
        assert "Tableau complet des montants" not in _text(document)

    def test_old_amounts_alone_make_chiffrage(self) -> None:
        memo = {
            "language": "fr",
            "short_answer": "Réponse.",
            "case_law": [
                {
                    "id": "S1",
                    "citation": "6B_1/2020",
                    "amounts": [{"amount": 200, "unit": "per_day"}],
                }
            ],
        }
        amounts = _between(_note(memo), "Chiffrage", None)
        assert "1 montant relevé dans les décisions" in amounts


class TestNoteRules:
    def test_the_issue_sharing_the_most_sources_wins(self) -> None:
        issues = [["L1", "S1"], ["S1", "S2", "L2"], ["S3"]]
        assert issue_for(["S1", "S2"], issues) == 1
        # A tie goes to the first issue in memo order.
        assert issue_for(["S1"], issues) == 0
        assert issue_for(["L1", "S3"], issues) == 0
        # No shared source, no issue.
        assert issue_for(["S9"], issues) is None
        assert issue_for([], issues) is None

    def _memo(self) -> dict[str, Any]:
        return {
            "language": "fr",
            "legal_bases": [
                {"id": "L1", "label": "Art. 429 CPP"},
                {"id": "L2", "label": "Art. 430 CPP"},
            ],
            "case_law": [
                {"id": key, "citation": f"6B_{key[1:]}/2020"}
                for key in ("S1", "S2", "S7")
            ],
            "issues": [
                {
                    "id": "I1",
                    "question": "Droit à l'indemnité",
                    "analysis": "Selon [L1] et [S1].",
                    "citations": [],
                },
                {
                    "id": "I2",
                    "question": "Montant",
                    "analysis": "Voir [S1].",
                    "conclusion": "CHF 200 par jour [S2].",
                    "citations": ["L2"],
                },
            ],
            "arguments": {
                "for": [
                    {"text": "Acquittement [S1].", "citations": []},
                    {"text": "Sans source.", "citations": []},
                ],
                "against": [
                    {"text": "Taux réduit.", "citations": ["S2"]},
                    {"text": "Faute de la prévenue.", "citations": ["S7"]},
                    {"text": "Taux réduit [S2].", "citations": ["S1"]},
                ],
            },
            "risks": [
                "Prétention perdue [S2].",
                "Taux réduit [L2].",
                "Frais du recours.",
            ],
        }

    def test_arguments_and_risks_are_placed_once(self) -> None:
        placed = issue_arguments(normalize_memo(self._memo()))
        texts = [
            {kind: [i["text"] for i in group[kind]] for kind in group}
            for group in placed["issues"]
        ]
        assert texts == [
            # S1 is shared by both issues: the first one wins.
            {"for": ["Acquittement [S1]."], "against": []},
            {
                # Against first, then the risks; the repeated words once.
                "for": [],
                "against": ["Taux réduit."],
            },
        ]
        assert [i["text"] for i in placed["for"]] == ["Sans source."]
        # The first risk is page 1's; the rest under no issue stays apart.
        assert [i["text"] for i in placed["risks"]] == [
            "Frais du recours.",
            "Faute de la prévenue.",
        ]

    def test_the_document_writes_them_where_they_were_placed(self) -> None:
        document = _note(self._memo())
        analysis = _between(
            document, "Analyse", "Risques et arguments adverses"
        )
        assert analysis.split("\n") == [
            "Analyse",
            "1. Droit à l'indemnité",
            "Degré de confiance : moyen",
            "Selon (Art. 429 CPP) et (6B_1/2020).",
            "Textes cités : Art. 429 CPP",
            "Pour",
            "Acquittement (6B_1/2020).",
            "2. Montant",
            # The conclusion first: the answer, then its reasons.
            "Conclusion : CHF 200 par jour (6B_2/2020).",
            "Degré de confiance : moyen",
            "Voir (6B_1/2020).",
            "Textes cités : Art. 430 CPP",
            "Contre",
            "Taux réduit. (6B_2/2020)",
            "Arguments en faveur",
            "Sans source.",
        ]
        risks = _between(document, "Risques et arguments adverses", None)
        assert risks.split("\n")[1:3] == [
            "Frais du recours.",
            "Faute de la prévenue. (6B_7/2020)",
        ]

    def test_an_issue_on_procedure_keeps_its_analysis(self) -> None:
        # rep26 (G1): the issue on the procedure cited the same sources as
        # « Procédure et délais » and lost its analysis to « voir Procédure
        # et délais »: the waiver risk, the restoration of art. 94 CPP within
        # 30 days, « dès la notification de l'expédition complète ». rep1
        # (G7): the substantive answer under art. 26 LPD went the same way.
        memo = _v2()
        memo["issues"].append(
            {
                "id": "I2",
                "question": "Délais",
                "analysis": "Le recours se fait dans les dix jours [L4]; "
                "une renonciation tacite est un risque, la restitution "
                "(art. 94 CPP) se demande dans les 30 jours.",
                "conclusion": "Recourir dans les dix jours [L4].",
                "citations": ["L2"],
            }
        )
        analysis = _between(_note(memo), "Analyse", "Chiffrage")
        part = analysis.split("2. Délais\n", 1)[1]
        assert part.startswith(
            "Conclusion : Recourir dans les dix jours (Art. 396 al. 1 CPP).\n"
            "Degré de confiance : moyen\n"
            "Le recours se fait dans les dix jours (Art. 396 al. 1 CPP); une "
            "renonciation tacite est un risque, la restitution (art. 94 CPP) "
            "se demande dans les 30 jours.\n"
        )
        assert "voir « Procédure et délais »" not in analysis

    def test_cited_provisions_follow_the_legal_bases(self) -> None:
        memo = {
            "legal_bases": [
                {"id": "L1", "label": "Art. 1 CO"},
                {"id": "L2", "label": "Art. 2 CO"},
                {"id": "L3", "label": "Art. 3 CO"},
            ],
            "issues": [
                {
                    "id": "I1",
                    "analysis": "[L3] puis [L1]",
                    "citations": ["S1"],
                },
                {"id": "I2", "analysis": "Sans texte légal [S1]."},
            ],
        }
        cited = cited_provisions(normalize_memo(memo))
        assert [[basis["id"] for basis in group] for group in cited] == [
            ["L1", "L3"],
            [],
        ]

    def test_new_fields_are_read_tolerantly(self) -> None:
        memo = normalize_memo(_v2())
        assert memo["to_complete"] == []
        assert memo["next_steps"][0]["deadline_short"] == ""
        assert memo["procedure"][0]["deadline_short"] == ""
        odd = normalize_memo(
            {
                "to_complete": [
                    {"theme": 3, "questions": "x", "documents": [None, "a"]}
                ],
                "next_steps": [
                    {"action": "A", "deadline_short": ["10 jours"]}
                ],
            }
        )
        assert odd["to_complete"] == [
            {"theme": "3", "stakes": "", "questions": [], "documents": ["a"]}
        ]
        assert memo["facts"]["established"] == []
        assert odd["next_steps"][0]["deadline_short"] == "10 jours"
        assert normalize_memo({"to_complete": "x"})["to_complete"] == []


def test_report_filename_names_the_full_dossier() -> None:
    title = "Indemnisation pour détention"
    assert report_filename(title) == "indemnisation-pour-detention.docx"
    assert (
        report_filename(title, mode="full", language="fr")
        == "indemnisation-pour-detention-dossier-complet.docx"
    )
    assert (
        report_filename(title, mode="full", language="de", extension="pdf")
        == "indemnisation-pour-detention-vollstandiges-dossier.pdf"
    )
    assert report_filename(title, extension="pdf").endswith("detention.pdf")


def _converter(path: Path, body: str) -> str:
    """A fake ``soffice``: a shell script running ``body``."""
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return str(path)


class TestPdf:
    """``docx_to_pdf``: LibreOffice in a fresh directory, or a fixed error."""

    @pytest.fixture(autouse=True)
    def _own_slots(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Never share the conversion slots with another test run.
        monkeypatch.setattr(report_pdf, "SLOT_DIR", tmp_path / "slots")

    def test_the_converter_gets_its_own_profile_and_folder(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        record = tmp_path / "arguments"
        script = (
            f'printf "%s\\n" "$@" > {record}\n'
            'out=""; previous=""\n'
            'for argument in "$@"; do\n'
            '  [ "$previous" = "--outdir" ] && out="$argument"\n'
            '  previous="$argument"\n'
            "done\n"
            f'cp "$out/memo.docx" {tmp_path}/received.docx\n'
            'printf "%%PDF-1.4 converted" > "$out/memo.pdf"'
        )
        soffice = _converter(tmp_path / "soffice", script)
        monkeypatch.setattr(report_pdf, "SOFFICE", soffice)

        assert report_pdf.docx_to_pdf(b"PK word") == b"%PDF-1.4 converted"

        arguments = record.read_text().splitlines()
        folder = Path(arguments[arguments.index("--outdir") + 1])
        assert arguments[:3] == ["--headless", "--norestore", "--nologo"]
        assert arguments[3] == (
            f"-env:UserInstallation={(folder / 'profile').as_uri()}"
        )
        assert arguments[4:6] == ["--convert-to", "pdf"]
        assert arguments[-1] == str(folder / "memo.docx")
        assert (tmp_path / "received.docx").read_bytes() == b"PK word"
        # Nothing of the memo stays on disk.
        assert not folder.exists()

    def test_a_missing_converter_is_an_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(report_pdf, "SOFFICE", str(tmp_path / "none"))
        with pytest.raises(PdfConversionError, match="not installed"):
            report_pdf.docx_to_pdf(b"PK")

    def test_a_failed_conversion_is_an_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for body in ("exit 3", "exit 0"):  # an error, or no PDF written
            soffice = _converter(tmp_path / "soffice", body)
            monkeypatch.setattr(report_pdf, "SOFFICE", soffice)
            with pytest.raises(PdfConversionError, match="failed"):
                report_pdf.docx_to_pdf(b"PK")

    def test_a_slow_conversion_is_stopped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        soffice = _converter(tmp_path / "soffice", "sleep 30 & wait")
        monkeypatch.setattr(report_pdf, "SOFFICE", soffice)
        started = time.monotonic()
        with pytest.raises(PdfConversionError, match="too long"):
            report_pdf.docx_to_pdf(b"PK", timeout=0.5)
        assert time.monotonic() - started < 10

    def test_a_conversion_beyond_the_cap_is_refused_at_once(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # X5: a conversion holds a gunicorn sync worker up to 60 s; two at
        # once (a double click) held every worker, progress polling too.
        import fcntl
        import os

        ran = tmp_path / "ran"
        soffice = _converter(
            tmp_path / "soffice",
            f'touch {ran}\nout=""; previous=""\n'
            'for argument in "$@"; do\n'
            '  [ "$previous" = "--outdir" ] && out="$argument"\n'
            '  previous="$argument"\n'
            "done\n"
            'printf "%%PDF-1.4" > "$out/memo.pdf"',
        )
        monkeypatch.setattr(report_pdf, "SOFFICE", soffice)
        (tmp_path / "slots").mkdir()
        # Another worker holds the only slot.
        held = os.open(
            tmp_path / "slots" / "slot-0.lock", os.O_CREAT | os.O_RDWR
        )
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            started = time.monotonic()
            with pytest.raises(PdfConverterBusy):
                report_pdf.docx_to_pdf(b"PK")
            assert time.monotonic() - started < 1
            assert not ran.exists()
        finally:
            os.close(held)
        # Once it is free, the next conversion runs, and frees it after.
        assert report_pdf.docx_to_pdf(b"PK") == b"%PDF-1.4"
        assert ran.exists()
        assert report_pdf.docx_to_pdf(b"PK") == b"%PDF-1.4"

    def test_a_failed_conversion_frees_its_slot(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        soffice = _converter(tmp_path / "soffice", "exit 3")
        monkeypatch.setattr(report_pdf, "SOFFICE", soffice)
        for _ in range(2):
            with pytest.raises(PdfConversionError, match="failed"):
                report_pdf.docx_to_pdf(b"PK")

    @pytest.mark.skipif(
        shutil.which("soffice") is None, reason="LibreOffice is not installed"
    )
    def test_libreoffice_converts_the_note(self) -> None:
        pdf = build_research_pdf(_v2(), question="Une question ?")
        assert pdf.startswith(b"%PDF")
        reader = PdfReader(BytesIO(pdf))
        assert len(reader.pages) >= 1
        first = reader.pages[0].extract_text()
        assert "Note de recherche" in first


def test_the_lawyer_s_answers_are_listed_under_the_question() -> None:
    """« Préciser les faits »: the answers given before the run."""
    document = _note(
        _v2(),
        question="Indemnisation après une détention provisoire ?",
        facts=[
            {"question": "Issue de la procédure ?", "answer": "Acquittement"},
            {"question": "Revenus ?", "answer": ""},
            {"question": "", "answer": "Détenue à Champ-Dollon"},
        ],
    )
    lines = [p.text for p in document.paragraphs]
    start = lines.index("Faits précisés")
    assert lines[start + 1 : start + 3] == [
        "Issue de la procédure ? — Acquittement",
        "Détenue à Champ-Dollon",
    ]
    assert "Revenus ?" not in lines
