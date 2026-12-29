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
    ANNEX_COMPARABLES,
    CASE_LAW_GROUPS,
    LABELS_FILE,
    annex_comparables,
    annex_sections,
    basis_match,
    basis_parts,
    body_comparables,
    build_research_docx,
    case_law_groups,
    citation_is_redundant,
    cited_provisions,
    classified_number,
    covered_by_step,
    decision_path,
    economic_heads,
    format_amount,
    format_date,
    format_number,
    full_sections,
    interest_by_head,
    issue_arguments,
    issue_for,
    label_table,
    memo_labels,
    memo_sections,
    normalize_memo,
    note_todo,
    register_rows,
    report_filename,
    reserve_figures,
    transposition_limits,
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

# A memo the size of G1's (fictitious decisions): « Length of the exports »
# in docs/legal-research.md.
G1_FIXTURE = (
    Path(__file__).resolve().parent
    / "data"
    / "research"
    / "g1-reference-memo.json"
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
        labels["annexSections"]["comparables" if key == "amounts" else key]
        for key in [*annex_sections(), "register"]
        if any(
            heading.endswith(
                ". "
                + labels["annexSections"][
                    "comparables" if key == "amounts" else key
                ]
            )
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
            # The comparable amounts only; every amount stays in the app.
            "C. Montants comparables",
            # Which passage of which decision supports each statement.
            "D. Registre de traçabilité",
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
        # Every body section and appendix of the fixture is there, but the
        # method appendix, which stays in the app; the register is Word's.
        assert len(_headings(_document(memo))) == (
            len(full_sections()) + 1 + len(annex_sections()) - 1 + 1 + 1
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
            "C. Registre de traçabilité",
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
            "Le gain manqué est-il indemnisable ?",
            "Ne constitue pas un avis juridique.",
        ):
            assert content in text, content
        # The verifier's remarks and the sentences without a source stay in
        # the app, never in an export.
        for removed in ("Une phrase sans source.", "Dropped citation S9"):
            assert removed not in text

    @pytest.mark.parametrize("mode", ["note", "full"])
    def test_the_body_and_the_appendix_open_their_page(
        self, mode: str
    ) -> None:
        """The heading after page 1 and « Annexes » start a page, without
        an empty paragraph holding a break (an empty page when the page
        before it was full)."""
        document = _document(_v2(), mode=mode)
        breaks = [
            p.text
            for p in document.paragraphs
            if p.paragraph_format.page_break_before
        ]
        second = _headings(document)[1]
        assert breaks == [second, "Annexes"]
        assert not any(
            'w:type="page"' in p._p.xml for p in document.paragraphs
        )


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
        "group",
        ["verifierRemovals", "verifierUnverified", "verifierTechnical"],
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
        # A step whose deadline forfeits a right is marked; the order is the
        # memo's, which the engine set.
        assert (
            "Chiffrer et documenter les prétentions | dans le délai fixé par "
            "le Ministère public — droit pouvant être perdu si le délai est manqué"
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
            "détails dans l\u2019application"
        ) in page

    def test_header_gives_forum_date_and_law_as_of(self) -> None:
        document = _document(
            _v2(),
            question="Indemnisation ?",
            created_at=datetime.datetime(2026, 11, 30, 10, 0),
        )
        # The subtitle beside the app's name.
        assert document.paragraphs[1].text == (
            "Dossier complet · LiteRev \u2014 Recherche juridique"
        )
        assert document.paragraphs[2].text == (
            "Canton du for : Genève · Recherche du 30 novembre 2026 · "
            "Droit en vigueur au 1er janvier 2024"
        )
        assert document.paragraphs[3].text == "Question : Indemnisation ?"

    def test_the_date_is_the_swiss_day(self) -> None:
        # 23:30 UTC: half past midnight in Switzerland.
        document = _document(
            _v2(),
            created_at=datetime.datetime(
                2026, 11, 30, 23, 30, tzinfo=datetime.timezone.utc
            ),
        )
        assert "Recherche du 1er décembre 2026" in document.paragraphs[2].text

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
        # No report, no details to point to.
        assert "détails dans" not in _page_one(_document(memo))

    def test_a_rate_the_decision_did_not_award_is_to_verify(self) -> None:
        """AARP/167/2024 awarded CHF 60 a day; the G1 dossier's table read
        CHF 120 (review of 12 December 2026)."""
        memo = _v2()
        memo["short_answer"] += " AARP/222/2021 [S2] : CHF 150 par jour."
        document = _document(memo)
        assert "À vérifier : 1 taux attribué à une décision" in _page_one(
            document
        )
        amounts = _between(document, "Chiffrage", "Analyse")
        assert (
            "Taux journalier à vérifier : CHF 150 par jour est attribué à "
            "AARP/222/2021 [S2], qui a alloué CHF 100 par jour"
        ) in amounts
        # The awarded rate is no warning.
        assert "Taux journalier à vérifier" not in _text(_document(_v2()))

    def test_former_law_flag_carries_its_reason(self) -> None:
        document = _document(_v2())
        flagged = "ancien droit : art. 429 CPP, modifié le 1.1.2024"
        # The comparable AARP/222/2021 is flagged where it is compared.
        body = _body(document)
        assert body.count("ancien droit") == body.count(flagged) == 1
        assert flagged in _text(document)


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

    @pytest.mark.parametrize("mode", ["note", "full"])
    def test_courts_with_no_results_stay_in_the_app(self, mode: str) -> None:
        document = _document(_v2(), mode=mode)
        limits = _between(document, "Limites de la recherche", "Projet d'acte")
        assert "La pratique genevoise récente" in limits
        # The method (sources searched, without results) is the app's.
        text = _text(document)
        assert "Aucune décision trouvée" not in text
        assert "vd_tc" not in text
        assert "chambre_penale" not in text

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

    def test_a_head_in_a_missing_base_is_written_in_its_units(self) -> None:
        # No salary in the question: « 2 - 4 mois de salaire », no figure.
        memo = _v2()
        memo["amounts"]["calculation"].update(
            determined=False,
            low=None,
            high=None,
            text="Montant non déterminé : la question ne donne pas le "
            "montant de base (salaire) sur lequel il se calcule.",
            reason="la question ne donne pas le montant de base (salaire) "
            "sur lequel il se calcule",
            missing_bases=["salaire"],
            components=[
                {
                    "label": "Indemnité pour congé abusif",
                    "basis": "art. 336a CO",
                    "quantity": 2,
                    "quantity_high": 4,
                    "unit": "month",
                    "base": "salaire",
                    "rate": None,
                    "low_rate": None,
                    "low": None,
                    "high": None,
                    "citations": ["S1"],
                }
            ],
        )
        rows = _between(_document(memo), "Chiffrage", "Analyse")
        assert (
            f"Indemnité pour congé abusif | art. 336a CO | 2 {DASH} 4 mois "
            "de salaire |"
        ) in rows
        # What the decisions read awarded on the same basis, the forum's
        # courts apart.
        memo["amounts"]["calculation"]["components"][0]["practice"] = {
            "low": 1,
            "high": 6,
            "median": 4,
            "decisions": 3,
            "citations": ["S2", "S1"],
            "forum": {
                "low": 6,
                "high": 6,
                "median": None,
                "decisions": 1,
                "citations": ["S1"],
                "canton": "GE",
            },
        }
        rows = _between(_document(memo), "Chiffrage", "Analyse")
        assert (
            f"2 {DASH} 4 mois de salaire (pratique des décisions lues : "
            f"1 {DASH} 6 mois, médiane 4 ; GE : 6 mois) |"
        ) in rows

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
        assert "1 montant comparable : annexe C." in amounts
        assert (
            "5 montants relevés dans les décisions : tableau complet dans "
            "l\u2019application."
        ) in amounts

    def test_appendix_c_holds_the_comparable_amounts_only(self) -> None:
        """Awarded on the basis of a calculation line, for a duration from
        half to twice its own: the 150 days of AARP/222/2021 for the
        client's 137, not the 30 days of 6B_1111/2022, nor what was claimed,
        the costs or a penalty."""
        document = _document(_v2())
        annex = _between(
            document, "C. Montants comparables", "D. Registre de traçabilité"
        )
        assert (
            "AARP/222/2021 | Chambre pénale d'appel et de révision (GE) "
            "\u2014 ancien droit : art. 429 CPP, modifié le 1.1.2024 | "
            "2021 | CHF 15'000 au total | 150 | art. 429 al. 1 let. c CPP"
        ) in annex
        for other in ("6B_1111/2022", "CHF 30'000", "CHF 2'500", "CHF 30 "):
            assert other not in annex
        assert memo_labels("fr")["comparableAmountsRule"] in annex
        rows = annex_comparables(normalize_memo(_v2()))
        assert [(row["source_id"], row["amount"]) for row in rows] == [
            ("S2", 15000)
        ]

    def test_the_register_traces_each_statement_to_its_passage(
        self,
    ) -> None:
        """The external review of research 218 asked to see, statement by
        statement, the passage of the decision behind it and its check."""
        memo = normalize_memo(_v2())
        rows = register_rows(memo)
        assert rows
        decisions = {d["id"]: d for d in memo["case_law"]}
        for row in rows:
            assert "[S" not in row["proposition"]
            decision = decisions[row["source_id"]]
            assert row["verified"] == bool(
                decision["quote"] and decision["quote_verified"]
            )
        issue = memo["issues"][0]
        cited = {
            source
            for source in re.findall(r"S\d+", issue["analysis"])
            if source in decisions
        }
        assert {r["source_id"] for r in rows} == cited
        register = _between(
            _document(_v2()),
            "D. Registre de traçabilité",
            "Questions complémentaires",
        )
        assert memo_labels("fr")["registerRule"] in register
        # The note has none.
        assert "Registre de traçabilité" not in _text(
            _document(_v2(), mode="note")
        )

    def test_a_comparable_of_another_canton_says_so(self) -> None:
        """CPEN.2011.24, a Neuchâtel award of CHF 200 a day under the
        former law, is no Geneva tariff (review of the G1 dossier, 12
        December 2026)."""
        memo = _v2()
        decision = next(d for d in memo["case_law"] if d["id"] == "S2")
        decision["canton"] = "NE"
        for row in memo["amounts"]["comparables"]:
            if row.get("source_id") == "S2":
                row["canton"] = "NE"
        amounts = _between(_document(memo), "Chiffrage", "Analyse")
        assert (
            "\u2014 autre canton, ancien droit : art. 429 CPP, modifié le "
            "1.1.2024 |"
        ) in amounts
        # A federal court is no other canton.
        assert "Tribunal fédéral \u2014" not in amounts

    def test_appendix_c_is_capped_and_ranked_like_the_body(self) -> None:
        memo = normalize_memo(json.loads(G1_FIXTURE.read_text("utf-8")))
        rows = annex_comparables(memo)
        # 20 of the 179 amounts: three « reduced » daily rates of S2, S3 and
        # S14 contradict the totals they award (CHF 30'000 for 150 days is
        # 200 a day, not 100) and are no awards (calculation steps).
        assert len(rows) == 20
        assert all(
            row["kind"] == "awarded"
            and row["unit"] != "percent"
            and 68.5 <= row["days"] <= 274
            and basis_match(row["basis"], "art. 429 al. 1 let. c CPP") < 2
            for row in rows
        )
        # The forum canton's decisions first, the closest duration first.
        assert [row["source_id"] for row in rows[:6]] == [
            *("S14", "S14", "S3", "S3", "S7", "S7")
        ]
        many = _v2()
        award = many["amounts"]["comparables"][1]
        assert award["source_id"] == "S2" and award["kind"] == "awarded"
        many["amounts"]["comparables"] = [
            {**award, "amount": 10000 + step} for step in range(40)
        ]
        assert len(annex_comparables(normalize_memo(many))) == (
            ANNEX_COMPARABLES
        )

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

    def test_a_rate_the_court_lowered_before_its_award_is_no_comparable(
        self,
    ) -> None:
        # A G1 dossier showed AARP/167/2024 at CHF 120 a day in its table
        # where the text said CHF 60: the court lowered 200 to 120, halved
        # it to 60 and awarded 425 x 60 = CHF 25'500. A memo stored before
        # the engine classified such steps is shown right too.
        memo = _v2()
        comparables = memo["amounts"]["comparables"]
        award = comparables[1]
        assert award["source_id"] == "S2" and award["amount"] == 15000
        step = {**award, "amount": 180, "unit": "per_day", "daily_rate": 180}
        comparables.insert(1, step)
        normalized = normalize_memo(memo)
        rows, _, _ = body_comparables(normalized)
        assert [r["amount"] for r in rows if r["source_id"] == "S2"] == [15000]
        assert 180 not in [r["amount"] for r in annex_comparables(normalized)]
        amounts = _between(_document(memo), "Chiffrage", "Analyse")
        assert "CHF 15'000 au total" in amounts
        assert "CHF 180" not in amounts

    def test_without_a_calculation_comparables_are_the_heads_awards(
        self,
    ) -> None:
        # Research 218 (a dismissal, no calculation; items on art. 336a, 49
        # and 97 CO) showed ATF 131 III 535's CHF 584,016.70, of unknown
        # basis, beside its CHF 29,750 for an abusive dismissal.
        memo = _v2()
        memo["amounts"]["calculation"] = None
        memo["amounts"]["items"] = [
            {
                "label": "Indemnité pour congé abusif",
                "value": "À déterminer",
                "citations": [],
                "days": None,
                "basis": "Art. 336a CO",
            },
            {
                "label": "Tort moral",
                "value": "À déterminer",
                "citations": [],
                "days": None,
                "basis": "Art. 49 CO",
            },
        ]
        award = memo["amounts"]["comparables"][1]
        memo["amounts"]["comparables"] = [
            {**award, "source_id": "S1", "amount": 584016.7, "basis": ""},
            {
                **award,
                "source_id": "S1",
                "amount": 29750,
                "basis": "art. 336a CO",
            },
            {
                **award,
                "source_id": "S2",
                "amount": 15000,
                "basis": "art. 49 al. 1 CO",
            },
            {
                **award,
                "source_id": "S2",
                "amount": 5000,
                "basis": "art. 337c CO",
            },
        ]
        normalized = normalize_memo(memo)
        rows, _, _ = body_comparables(normalized)
        assert [(r["source_id"], r["amount"]) for r in rows] == [
            ("S1", 29750),
            ("S2", 15000),
        ]
        assert [r["amount"] for r in annex_comparables(normalized)] == [
            29750,
            15000,
        ]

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

    def test_old_comparables_stay_in_the_app(self) -> None:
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
        # Neither comparable nor not: the app's table has them.
        assert "2 montants relevés dans les décisions" in amounts
        assert "C. Montants comparables" not in _headings(document)
        assert "EUR 5'000" not in _text(document)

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
    def test_cited_decisions_are_cards_the_others_counted(self) -> None:
        document = _document(_v2())
        case_law = _between(document, "A. Jurisprudence", "B. Textes légaux")
        assert (
            "Directement comparables\n"
            "6B_1111/2022 — Tribunal fédéral, 1er février 2023 · recours "
            "partiellement admis · question 1\n"
            "Ce qui a été jugé : CHF 200 par jour pour une courte détention"
        ) in case_law
        assert "« un montant de 200 francs par jour » (consid. 2.1)" in (
            case_law
        )
        assert "Montant : CHF 200 par jour (30 jours)" in case_law
        assert "Apport pour le client : Fixe le taux journalier." in case_law
        # What the page and the method keep: facts, other passages, the
        # assistant's stance, the decisions not cited.
        for kept in (
            "Faits :",
            "Autres passages",
            "favorable",
            "Appréciation de l'assistant",
            "6B_3333/2019",
        ):
            assert kept not in case_law, kept
        assert (
            "1 autre décision consultée, non citée : détail dans "
            "l\u2019application."
        ) in case_law

    def test_the_groups_of_appendix_a(self) -> None:
        """Comparable (high relevance or an amount in appendix C), useful
        for a principle, then adverse (or mixed and not comparable)."""
        memo = normalize_memo(json.loads(G1_FIXTURE.read_text("utf-8")))
        cited = [d for d in memo["case_law"] if d["cited_in_body"]]
        groups = dict(case_law_groups(memo, cited))
        assert list(groups) == list(CASE_LAW_GROUPS)
        ids = {key: [d["id"] for d in group] for key, group in groups.items()}
        # S1: high relevance; S3: mixed but high; S9: an award of 110 days.
        assert {"S1", "S3", "S9"} <= set(ids["comparable"])
        # S4 adverse; S11 mixed, not comparable; S8 adverse though 260 days.
        assert {"S4", "S8", "S11"} <= set(ids["adverse"])
        assert "S12" in ids["principle"]
        grouped = [i for group in ids.values() for i in group]
        assert sorted(grouped) == sorted(d["id"] for d in cited)

    def test_the_limits_of_a_decision_come_from_its_reading(self) -> None:
        memo = normalize_memo(json.loads(G1_FIXTURE.read_text("utf-8")))
        decisions = {d["id"]: d for d in memo["case_law"]}
        # Decided under the former law, for 30 days against the client's 137.
        assert transposition_limits(decisions["S6"], memo) == [
            "ancien droit : art. 429 CPP, modifié le 1.1.2024",
            "durée différente : 30 jours contre 137 dans le dossier",
        ]
        # Vaud, not the forum; a low relevance.
        assert transposition_limits(decisions["S20"], memo) == [
            "durée différente : 300 jours contre 137 dans le dossier",
            "autre canton : Vaud",
            "pertinence faible",
        ]
        # The costs of the defence: another provision than the calculation's.
        assert transposition_limits(decisions["S5"], memo) == [
            "autre base légale : art. 429 al. 1 let. a CPP",
        ]
        unread = {**decisions["S1"], "stance": None, "relevance_level": None}
        assert transposition_limits(unread, memo)[-1] == (
            "connue par son résumé seulement, non lue en détail"
        )

    def test_an_adverse_decision_opens_its_limits_with_its_reading(
        self,
    ) -> None:
        memo = _v2()
        decision = memo["case_law"][0]
        decision.update(stance="adverse", relevance="Réduit le taux.")
        case_law = _between(
            _document(memo), "A. Jurisprudence", "B. Textes légaux"
        )
        assert "Défavorables ou limites\n6B_1111/2022" in case_law
        assert (
            "Limites de transposition : Réduit le taux. ; durée différente : "
            "30 jours contre 137 dans le dossier"
        ) in case_law
        assert "Apport pour le client : Réduit le taux." not in case_law

    def test_unverified_quotes_are_not_shown(self) -> None:
        assert "citation inventée" not in _text(_document(MEMO))

    @pytest.mark.parametrize("mode", ["note", "full"])
    def test_echr_text_carries_the_court_credit_once(self, mode: str) -> None:
        memo = copy.deepcopy(MEMO)
        # Consulted, not cited: the app gives it, with the credit.
        assert "© ECHR-CEDH" not in _text(_document(memo, mode=mode))
        memo["risks"].append("Voir l'arrêt de Strasbourg [S3].")
        paragraphs = [p.text for p in _document(memo, mode=mode).paragraphs]
        assert paragraphs.count("© ECHR-CEDH") == 1

    def test_statutes_show_their_cited_paragraph_and_link(self) -> None:
        document = _document(MEMO)
        text = _text(document)
        assert "Art. 429 al. 1 let. c CPP — RS 312.0 · Prétentions" in text
        assert "c. une réparation du tort moral." in text
        assert (
            "Art. 429 al. 1 let. c CPP",
            "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
        ) in _links(document)

    @pytest.mark.parametrize("mode", ["note", "full"])
    def test_no_export_has_the_method_or_the_verifiers_remarks(
        self, mode: str
    ) -> None:
        """The method stays in the app: a removed reference listed there
        read as a contradiction of the same reference cited in the body."""
        memo = _v2()
        memo["verification"]["warnings"].append(
            "Phrase supprimée : « ACPR/312/2020 » ne correspond à aucune "
            "source récupérée."
        )
        memo["verification"]["unsupported_statements"] = ["Sans source."]
        document = _document(memo, mode=mode)
        text = _text(document)
        assert not any("Méthode" in h for h in _headings(document))
        for gone in (
            "ACPR/312/2020",
            "Sans source.",
            "Requêtes",
            "Décisions examinées",
            "indemnité détention provisoire injustifiée tort moral",
        ):
            assert gone not in text, gone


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

    def test_a_card_quotes_its_verified_passage_once(self) -> None:
        text = _between(
            _document(_v2()), "A. Jurisprudence", "B. Textes légaux"
        )
        assert text.count("« un montant de 200 francs par jour »") == 1
        # The other passages, verified or not, are the page's.
        assert "Autres passages" not in text
        assert "le montant journalier peut être réduit" not in text

    def test_appendix_b_quotes_the_cited_paragraph_once(self) -> None:
        statutes = _between(
            _document(_v2()), "B. Textes légaux", "C. Montants comparables"
        )
        assert (
            "1 Si le prévenu est acquitté totalement ou en partie ou s'il "
            "bénéficie d'une ordonnance de classement, il a droit à: […] c. "
            "une réparation du tort moral"
        ) in statutes
        # Never the whole article a second time.
        assert "Texte complet de l'article" not in statutes
        assert "b. une indemnité pour le dommage économique" not in statutes
        assert "Art. 431 al. 2 CPP" not in statutes
        assert (
            "1 autre disposition trouvée, non citée : texte dans "
            "l\u2019application."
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

    def test_the_figure_is_a_conditional_hypothesis(self) -> None:
        page = _page_one(_document(_v2()))
        assert (
            f"Montant\nCHF 13'700 {DASH} 27'400\nHypothèse conditionnelle, "
            f"non un montant prévisible : 137 jours {TIMES} CHF 100"
        ) in page

    def test_the_interest_sources_stay_on_the_interest_line(self) -> None:
        # The writer cites art. 73 CO (L3) for the calculation, and the
        # interest line marks it: it never follows the text's last
        # sentence (a reduction).
        memo = _v2()
        calculation = memo["amounts"]["calculation"]
        calculation["citations"] = [*calculation["citations"], "L3"]
        page = _page_one(_document(memo))
        line = next(
            row
            for row in page.split("\n")
            if row.startswith("Hypothèse conditionnelle")
        )
        assert "réduction pour une longue détention" in line
        assert "Art. 73" not in line
        interest = next(
            row for row in page.split("\n") if row.startswith("Intérêts")
        )
        assert "Art. 73 al. 1 CO" in interest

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
        forfeiting = next(s for s in memo["next_steps"] if s["forfeiture"])
        memo["next_steps"] = [{**forfeiting, "deadline": ""}]
        page = _page_one(_document(memo))
        assert "droit pouvant être perdu si le délai est manqué" in page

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
        assert "6B_1111/2022 — Tribunal fédéral, 1er février 2023" in case_law

    def test_the_full_dossier_links_its_cards_and_tables(self) -> None:
        links = [
            link
            for link in _links(_document(_v2(), app_url=APP))
            if "fedlex" not in link[1]
        ]
        assert ("6B_1111/2022", S1_PAGE) in links
        # Its card, the comparables of « Chiffrage » and appendix C.
        assert [text for text, _ in links].count("AARP/222/2021") == 3
        # The decisions consulted and not cited are the app's.
        assert "6B_3333/2019" not in dict(links)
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
    # Cited by none, counted in appendix A.
    assert "1 autre décision consultée" in _text(_document(memo))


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
        assert document.paragraphs[1].text == (
            "Note de recherche · LiteRev \u2014 Recherche juridique"
        )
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
            # No table of every amount, no method: the app keeps them.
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

    @pytest.mark.parametrize("mode", ["note", "full"])
    def test_an_issue_opens_with_its_conclusion_and_confidence(
        self, mode: str
    ) -> None:
        analysis = _between(_document(_v2(), mode=mode), "Analyse", "Risques")
        lines = analysis.split("\n")
        assert lines[2].startswith(
            "Conclusion (degré de confiance : moyen) : CHF 13'700"
        )
        assert "Degré de confiance :" not in analysis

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
        # One line each, no sources on page 1: the body cites them.
        assert todo.startswith(
            "Recourir — 10 jours — droit pouvant être perdu si le délai est manqué\n"
            "Annoncer l'appel — dans les dix jours — "
            "droit pouvant être perdu si le délai est manqué\n"
            "Réunir les pièces — sans délai\n"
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
        procedure = _between(document, "Procédure et délais", "Limites")
        # A list, the short deadline first, then the deadline in full.
        assert (
            "Autres actions\n"
            "Recourir — 10 jours : Recours écrit motivé dans les dix jours "
            "dès la notification (art. 396 al. 1 CPP) — droit pouvant être "
            "perdu si le délai est manqué · Point de départ : notification · Autorité : "
            "Chambre pénale de recours (Art. 396 al. 1 CPP)\n"
            "Annoncer l'appel — dans les dix jours — "
            "droit pouvant être perdu si le délai est manqué\n"
            "Réunir les pièces — sans délai\n"
            "Consulter le dossier — sans délai : dès que possible · Point de "
            "départ : ouverture de l'instruction · Autorité : Ministère public"
        ) in procedure
        assert "Point de départ" not in " ".join(_cells(document))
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

    def test_a_longer_page_number_is_another_decision(self) -> None:
        target = {
            "kind": "decision",
            "label": "ATF 142 IV 24",
            "article": "",
            "act": "",
        }
        assert citation_is_redundant(target, "selon l'ATF 142 IV 24")
        assert not citation_is_redundant(target, "selon l'ATF 142 IV 245")

    def test_a_scenario_shows_the_chances_it_gives(self) -> None:
        memo = _v2()
        memo["assessment"]["scenarios"] = [
            {"id": "A", "outcome": "Indemnité due", "rating": "poor"},
            {"id": "B", "outcome": "Rien à attendre", "rating": "sûr"},
        ]
        for document in (_note(memo), _document(memo)):
            page = _page_one(document)
            assert "Faibles chances : Indemnité due" in page
            assert "chances : Rien" not in page

    def test_the_first_of_a_month_in_french(self) -> None:
        assert format_date("2026-10-01", "fr") == "1er octobre 2026"
        assert format_date("2026-10-11", "fr") == "11 octobre 2026"
        assert format_date("2026-10-01", "de") == "1. Oktober 2026"

    def test_a_next_step_with_another_time_limit_stays_listed(self) -> None:
        memo = _v2()
        memo["procedure"] = [
            {
                "step": "Déposer un recours",
                "details": "contre l'ordonnance de classement",
                "deadline": "dix jours",
                "citations": [],
            }
        ]
        action = "Déposer le recours contre l'ordonnance de classement"
        memo["next_steps"] = [
            _step(action, deadline="10 jours"),
            _step(action, deadline="trente jours"),
            _step(action, deadline="10 jours", authority="Chambre pénale"),
        ]
        others = note_todo(normalize_memo(memo))[1]
        assert [(row["deadline"], row["authority"]) for row in others] == [
            ("trente jours", ""),
            ("10 jours", "Chambre pénale"),
        ]

    def test_a_forfeiture_off_page_one_stays_listed(self) -> None:
        memo = _v2()
        memo["procedure"] = [
            {
                "step": f"Étape numéro {word}",
                "details": "",
                "deadline": "",
                "citations": [],
            }
            for word in ("première", "deuxième", "troisième", "quatrième")
        ]
        memo["next_steps"] = [
            _step(step["step"], forfeiture=True) for step in memo["procedure"]
        ]
        others = note_todo(normalize_memo(memo))[1]
        assert [row["action"] for row in others] == ["Étape numéro quatrième"]

    def test_the_next_steps_alone_make_the_procedure_section(self) -> None:
        memo = {**_v2(), "procedure": []}
        document = _note(memo)
        assert "Tous les délais" in _page_one(document)
        procedure = _between(document, "Procédure et délais", "Limites")
        assert procedure.startswith(
            "Procédure et délais\nAutres actions\n"
            "Chiffrer et documenter les prétentions — "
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
        procedure = _between(document, "Procédure et délais", "Limites")
        assert (
            "1. Chiffrer et documenter les prétentions — délai fixé par "
            "l'autorité : dans le délai fixé par le Ministère public · "
        ) in procedure
        assert (
            "2. Recours au Tribunal fédéral — 30 jours dès notification : "
            "Selon l'art. 100 al. 1 LTF, 30 jours dès la notification de "
            "l'expédition complète, sous réserve des règles de suspension "
            "applicables\n"
        ) in procedure
        # The step and its short deadline lead, in bold.
        paragraph = next(
            p for p in document.paragraphs if p.text.startswith("2. Recours")
        )
        bold = [run.text for run in paragraph.runs if run.bold]
        assert bold == [
            "Recours au Tribunal fédéral",
            "30 jours dès notification",
        ]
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
            "Chiffrer et documenter les prétentions — dans le délai fixé par "
            "le Ministère public — droit pouvant être perdu si le délai est manqué"
        ) in page
        procedure = _between(
            _note(memo), "Procédure et délais", "Limites de la recherche"
        )
        assert (
            "1. Chiffrer et documenter les prétentions — dans le délai fixé "
            "par le Ministère public · Point de départ"
        ) in procedure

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

    def test_appendix_a_is_one_line_per_decision_in_its_group(self) -> None:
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
        document = _note(memo)
        case_law = _between(document, "A. Jurisprudence", "B. Textes légaux")
        assert case_law.split("\n")[1:4] == [
            "Directement comparables",
            "6B_1111/2022 — Tribunal fédéral, 1er février 2023 · recours "
            "partiellement admis · question 1",
            "AARP/222/2021 — Chambre pénale d'appel et de révision (GE), "
            "1er juin 2021 · appel rejeté · question 1",
        ]
        # No holding, quote, facts nor other passage; the others are
        # counted, never listed: the app gives them.
        for left_out in (
            "Ce qui a été jugé",
            "CHF 200 par jour pour une courte détention",
            "Lorsque la détention",
            "Faits :",
            "6B_3333/2019",
        ):
            assert left_out not in case_law, left_out
        assert (
            "1 autre décision consultée, non citée : détail dans "
            "l\u2019application."
        ) in case_law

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
            "l\u2019application."
        ) in statutes

    @pytest.mark.parametrize("mode", ["note", "full"])
    def test_page_one_points_to_the_app_for_the_verification(
        self, mode: str
    ) -> None:
        document = _document(_v2(), mode=mode)
        line = _page_one(document).rstrip().split("\n")[-1]
        assert line.endswith("détails dans l\u2019application")
        # A quote found verbatim is no legal review of its reading.
        assert line.startswith(
            "Contrôle automatique, non une validation juridique : "
        )

    def test_the_amounts_table_is_counted_in_chiffrage(self) -> None:
        document = _note(_v2())
        amounts = _between(document, "Chiffrage", "Procédure et délais")
        assert "Décisions comparables" in amounts
        assert (
            "5 montants relevés dans les décisions : tableau complet dans "
            "l\u2019application."
        ) in amounts
        # The note has no appendix C: no pointer to it.
        assert "annexe" not in amounts
        assert "Montants comparables" not in _text(document)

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
            # Without a conclusion, its confidence alone.
            "Degré de confiance : moyen",
            "Selon (Art. 429 CPP) et (6B_1/2020).",
            "Textes cités : Art. 429 CPP",
            "Pour",
            "Acquittement (6B_1/2020).",
            "2. Montant",
            # The conclusion first, its confidence beside it: the answer,
            # then its reasons.
            "Conclusion (degré de confiance : moyen) : CHF 200 par jour "
            "(6B_2/2020).",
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
            "Conclusion (degré de confiance : moyen) : Recourir dans les dix "
            "jours (Art. 396 al. 1 CPP).\n"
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


@pytest.mark.parametrize("mode", ["note", "full"])
def test_the_lawyer_s_answers_are_listed_with_the_facts(mode: str) -> None:
    """« Préciser les faits »: the answers given before the run, under the
    question in the full dossier, with what is established in the note
    (its page 1 is the answer alone)."""
    document = _document(
        _v2(),
        question="Indemnisation après une détention provisoire ?",
        facts=[
            {"question": "Issue de la procédure ?", "answer": "Acquittement"},
            {"question": "Revenus ?", "answer": ""},
            {"question": "", "answer": "Détenue à Champ-Dollon"},
        ],
        mode=mode,
    )
    lines = [p.text for p in document.paragraphs]
    start = lines.index("Faits précisés")
    assert lines[start + 1 : start + 3] == [
        "Issue de la procédure ? — Acquittement",
        "Détenue à Champ-Dollon",
    ]
    assert "Revenus ?" not in lines
    facts = _between(document, "Faits : établi et à démontrer", "Analyse")
    page_one = _page_one(document)
    if mode == "note":
        assert "Faits précisés" not in "\n".join(
            lines[: lines.index("L'essentiel")]
        )
        assert facts.index("Établi (selon la question)") < facts.index(
            "Faits précisés"
        )
    else:
        assert start < lines.index("L'essentiel")
        assert "Faits précisés" not in facts
    assert "Faits précisés" not in page_one


def _g1() -> dict[str, Any]:
    memo = json.loads(G1_FIXTURE.read_text(encoding="utf-8"))
    memo.pop("_comment", None)
    return memo


def _runs(paragraph: Any) -> list[tuple[str, bool]]:
    return [(run.text, bool(run.bold)) for run in paragraph.runs]


def test_the_note_lists_the_scenarios_and_the_steps_on_page_one() -> None:
    """The note's page 1 gives scenarios and steps as short bullets, the
    condition and the action in bold, a forfeiture after them."""
    document = _note(_g1(), question="Indemnisation ?")
    start = next(
        index
        for index, p in enumerate(document.paragraphs)
        if p.text == "L'essentiel"
    )
    page = document.paragraphs[start:]
    labels = [p.text for p in page]
    scenarios = page[labels.index("Scénarios") + 1 : labels.index("À faire")]
    assert [p.style.name for p in scenarios] == ["List Bullet"] * 3
    assert [p.text.split(" — ")[0] for p in scenarios] == [
        "A. Classement ou acquittement total",
        "B. Condamnation partielle à une peine plus courte que la détention",
        "C. Comportement fautif ayant provoqué la procédure",
    ]
    assert _runs(scenarios[0])[0] == (
        "A. Classement ou acquittement total",
        True,
    )
    todo = page[labels.index("À faire") + 1]
    assert todo.style.name == "List Bullet"
    assert [text for text, bold in _runs(todo) if bold] == [
        "Chiffrer et documenter les prétentions (tort moral, perte de gain,"
        " frais de défense)",
        "droit pouvant être perdu si le délai est manqué",
    ]
    # No table on the note's page 1.
    assert "Scénario | Condition" not in _text(document)


class TestDraftAct:
    """« Projet d'acte »: a working basis, each head separately, the figure
    reserved, the interest per head with its starting point."""

    def test_the_draft_is_a_working_basis_with_the_figures_reserved(
        self,
    ) -> None:
        draft = _between(_note(_g1()), "Projet d'acte", "Annexes")
        lines = draft.split("\n")
        assert lines[1].startswith(
            "Base de travail, à adapter : chaque poste est conclu séparément"
            " et son chiffrage est réservé jusqu\u2019à réception des pièces"
        )
        assert "« Chiffrage »" in lines[1]
        assert lines[3].startswith(
            "1. Allouer à la requérante [chiffrage réservé ; base de travail"
            f" : CHF 13'700 {DASH} 27'400] à titre de réparation du tort moral"
        )
        assert "CHF 27'400 à titre" not in draft
        # The other heads keep their own conclusion.
        assert lines[4].startswith(
            "2. Lui allouer une indemnité pour la perte de gain"
        )
        start = lines.index("Intérêts par poste")
        assert lines[start + 1].startswith(
            "Tort moral : 5 % l'an dès la date moyenne de la détention"
        )

    def test_no_working_basis_without_a_calculation(self) -> None:
        memo = _g1()
        memo["amounts"]["calculation"] = None
        draft = _between(_note(memo), "Projet d'acte", "Annexes")
        assert "Base de travail" not in draft
        assert "chiffrage réservé" not in draft
        assert "Intérêts par poste" not in draft
        assert "CHF 27'400 à titre" in draft

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (
                "Allouer CHF 27'400.- à titre de tort moral.",
                "Allouer [chiffrage réservé ; base de travail : CHF 13'700"
                f" {DASH} 27'400] à titre de tort moral.",
            ),
            (
                "Allouer de CHF 13'700 à 27'400 avec intérêts.",
                "Allouer de [chiffrage réservé ; base de travail : CHF 13'700"
                f" {DASH} 27'400] avec intérêts.",
            ),
            (
                "Allouer 27\u2019400 fr. au titre du tort moral.",
                "Allouer [chiffrage réservé ; base de travail : CHF 13'700"
                f" {DASH} 27'400] au titre du tort moral.",
            ),
            # Not a figure of the calculation: unchanged.
            (
                "Allouer CHF 5'000 pour les frais de défense.",
                "Allouer CHF 5'000 pour les frais de défense.",
            ),
            ("Intérêts à 5 % dès le 15 mars 2024.", None),
            # A main and a subsidiary prayer on the two ends of the line
            # keep each its own figure, not the same range twice.
            (
                "Allouer CHF 27'400 pour la détention injustifiée ; "
                "subsidiairement, CHF 13'700 pour la détention excessive.",
                "Allouer [chiffrage réservé ; base de travail : CHF 27'400]"
                " pour la détention injustifiée ; subsidiairement, "
                "[chiffrage réservé ; base de travail : CHF 13'700] pour la"
                " détention excessive.",
            ),
            # The same range written twice: its working basis once.
            (
                "Allouer CHF 13'700 à 27'400 ; subsidiairement, "
                "CHF 13'700 à 27'400.",
                "Allouer [chiffrage réservé ; base de travail : CHF 13'700"
                f" {DASH} 27'400] ; subsidiairement, [chiffrage réservé].",
            ),
        ],
    )
    def test_reserve_figures(self, text: str, expected: str | None) -> None:
        memo = normalize_memo(_g1())
        assert reserve_figures(text, memo) == (expected or text)

    def test_an_undetermined_calculation_reserves_nothing(self) -> None:
        memo = normalize_memo(_g1())
        assert memo["amounts"]["calculation"] is not None
        memo["amounts"]["calculation"]["determined"] = False
        text = "Allouer CHF 27'400 à titre de tort moral."
        assert reserve_figures(text, memo) == text

    def test_interest_is_split_per_head_markers_kept(self) -> None:
        memo = normalize_memo(_g1())
        calc = memo["amounts"]["calculation"]
        assert calc is not None
        calc["interest"] = (
            "Tort moral : 5 % l'an dès la date moyenne de la détention [L10];"
            " perte de gain : 5 % l'an dès chaque échéance de revenu [L3; S5];"
        )
        assert interest_by_head(memo) == [
            "Tort moral : 5 % l'an dès la date moyenne de la détention [L10]",
            "perte de gain : 5 % l'an dès chaque échéance de revenu [L3; S5]",
        ]

    def test_an_interest_without_its_head_goes_under_the_single_line(
        self,
    ) -> None:
        memo = normalize_memo(_g1())
        assert interest_by_head(memo) == [
            "Tort moral : 5 % l'an dès la date moyenne de la détention, à"
            " demander expressément [L10] [S1]"
        ]
        assert memo["amounts"]["calculation"] is not None
        memo["amounts"]["calculation"]["interest"] = ""
        assert interest_by_head(memo) == []


class TestEconomicInfo:
    """« Dommage économique : informations à réunir », after the quantum."""

    def test_a_lost_income_head_adds_the_table(self) -> None:
        amounts = _between(_note(_g1()), "Chiffrage", "Procédure et délais")
        assert "Dommage économique : informations à réunir" in amounts
        assert "Postes concernés : Perte de gain" in amounts
        assert "Élément | À réunir" in amounts
        assert (
            "Période | Du début de l\u2019empêchement à la reprise effective"
            " de l\u2019activité (137 jours selon le calcul)"
        ) in amounts
        assert amounts.index("Dommage économique") < amounts.index(
            "Décisions comparables"
        )

    def test_no_table_without_an_economic_loss(self) -> None:
        assert "Dommage économique" not in _text(_note(_v2()))
        assert economic_heads(normalize_memo(_v2())) is None

    def test_a_question_on_lost_income_adds_the_table(self) -> None:
        memo = normalize_memo(_v2())
        assert economic_heads(memo, "Et sa perte de gain ?") == ([], None)
        amounts = _between(
            _note(_v2(), question="Et sa perte de gain ?"),
            "Chiffrage",
            "Procédure et délais",
        )
        assert "Dommage économique : informations à réunir" in amounts
        assert "Postes concernés" not in amounts
        assert "selon le calcul" not in amounts

    def test_the_basis_names_the_head(self) -> None:
        memo = normalize_memo(_g1())
        memo["amounts"]["items"][0]["label"] = "Indemnité"
        assert economic_heads(memo) == (["Indemnité"], 137)


# « Length of the exports » (docs/legal-research.md): the reference memo,
# asked as G1 was, and the caps of each export.
G1_QUESTION = (
    "Éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de "
    "détention préventive à Genève : sur quelles bases, pour quels montants,"
    " avec quels risques et dans quels délais ?"
)
G1_FACTS = [
    {
        "question": "Comment la procédure pénale s'est-elle terminée ?",
        "answer": "Pas encore : la cliente a été libérée, l'instruction "
        "continue.",
    },
    {
        "question": "La cliente déclarait-elle ses revenus ?",
        "answer": "En partie seulement.",
    },
]
MAX_PAGES = {"note": 10, "full": 30}

# The page estimate: the average width of a glyph and the height of a line
# in em of the template's font, the padding of a table cell and the indent
# of a list item in points. Calibrated on LibreOffice with the reference
# memo: it counts a page more than LibreOffice for the full dossier, as
# many for the note.
CHAR_EM = 0.45
LINE_EM = 1.2
CELL_PADDING_PT = 11.0
LIST_INDENT_PT = 18.0
TABLE_FONT_PT = 11.0


def _g1_export(mode: str) -> bytes:
    return build_research_docx(
        _g1(),
        question=G1_QUESTION,
        facts=G1_FACTS,
        created_at=datetime.datetime(2026, 12, 1, 10, 0),
        mode=mode,
        app_url="https://literev.example/",
    )


def _inherited(style: Any, read: Any) -> Any:
    """A style's own value, else its base style's."""
    while style is not None:
        value = read(style)
        if value is not None:
            return value
        style = style.base_style
    return None


def _line_count(text: str, chars: float) -> int:
    """Lines of ``text`` wrapped at ``chars`` characters, word by word."""
    total = 0
    for line in text.split("\n"):
        count, used = 1, 0
        for word in line.split():
            if used and used + 1 + len(word) > chars:
                count, used = count + 1, len(word)
            else:
                used += len(word) + (1 if used else 0)
        total += count
    return total


def _paragraph_height(paragraph: Any, width: float) -> float:
    """Points a paragraph takes: its lines and the space around it."""
    from docx.shared import Length

    style = paragraph.style
    name = style.name if style is not None else ""
    size = _inherited(style, lambda s: s.font.size)
    sizes = [run.font.size.pt for run in paragraph.runs if run.font.size]
    font = max([*sizes, size.pt if size else 11.0])
    fmt = paragraph.paragraph_format

    def spacing(attribute: str) -> float:
        value = getattr(fmt, attribute)
        if value is None:
            value = _inherited(
                style, lambda s: getattr(s.paragraph_format, attribute)
            )
        return value.pt if value is not None else 0.0

    listed = name.startswith("List")
    if isinstance(fmt.line_spacing, Length):
        lines = fmt.line_spacing.pt
    else:
        chars = (width - (LIST_INDENT_PT if listed else 0.0)) / (
            font * CHAR_EM
        )
        lines = _line_count(paragraph.text, chars) * font * LINE_EM
    # List items share their spacing (contextualSpacing).
    after = 0.0 if listed else spacing("space_after")
    return lines + spacing("space_before") + after


def _estimate_pages(
    content: bytes,
) -> tuple[int, dict[str, tuple[int, int, float]]]:
    """Lay the export out on its pages, paragraph by paragraph and row by
    row, without LibreOffice.

    Parameters
    ----------
    content
        The ``.docx`` file.

    Returns
    -------
    tuple[int, dict[str, tuple[int, int, float]]]
        The page count, and for each Heading 1 its first and last page and
        the height of its content in pages.
    """
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(BytesIO(content))
    section = document.sections[0]
    width = (
        section.page_width - section.left_margin - section.right_margin
    ) / 12700
    height = (
        section.page_height - section.top_margin - section.bottom_margin
    ) / 12700
    blocks: list[tuple[str, float, bool]] = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            heading = (
                paragraph.text
                if paragraph.style is not None
                and paragraph.style.name == "Heading 1"
                else ""
            )
            blocks.append(
                (
                    heading,
                    _paragraph_height(paragraph, width),
                    bool(paragraph.paragraph_format.page_break_before),
                )
            )
        elif tag == "tbl":
            table = Table(child, document)
            columns = [column.width or 0 for column in table.columns]
            if not all(columns):
                columns = [1] * len(columns)
            shares = [share / sum(columns) * width for share in columns]
            for row in table.rows:
                lines = max(
                    _line_count(
                        cell.text,
                        (share - CELL_PADDING_PT) / (TABLE_FONT_PT * CHAR_EM),
                    )
                    for cell, share in zip(row.cells, shares)
                )
                blocks.append(("", lines * TABLE_FONT_PT * LINE_EM + 2, False))
    page, used = 1, 0.0
    sections: dict[str, tuple[int, int, float]] = {}
    current = ""
    for heading, size, new_page in blocks:
        if used and (new_page or used + size > height):
            page, used = page + 1, 0.0
        if heading:
            current = heading
            sections[current] = (page, page, 0.0)
        if current:
            first, _, total = sections[current]
            sections[current] = (first, page, total + size / height)
        used += size
    return page, sections


class TestLength:
    """The page caps of « Length of the exports » on the reference memo: a
    note of at most 10 pages answering on page 1, a full dossier of at most
    30. The estimate runs everywhere; LibreOffice, where it is installed,
    gives the real count."""

    @pytest.mark.parametrize("mode", ["note", "full"])
    def test_the_estimate_keeps_each_export_under_its_cap(
        self, mode: str
    ) -> None:
        pages, _ = _estimate_pages(_g1_export(mode))
        assert pages <= MAX_PAGES[mode]

    def test_the_note_answers_on_page_one(self) -> None:
        _, sections = _estimate_pages(_g1_export("note"))
        first, last, _ = sections["L'essentiel"]
        assert (first, last) == (1, 1)
        # The facts open page 2.
        assert sections["Faits : établi et à démontrer"][0] == 2

    def test_the_note_sections_keep_their_length(self) -> None:
        _, sections = _estimate_pages(_g1_export("note"))
        assert sections["Procédure et délais"][2] <= 1
        assert sections["Analyse"][2] <= 3

    def test_appendix_c_takes_at_most_two_pages(self) -> None:
        _, sections = _estimate_pages(_g1_export("full"))
        assert sections["C. Montants comparables"][2] <= 2
        assert "D. Méthode et vérification" not in sections

    @pytest.mark.skipif(
        shutil.which("soffice") is None, reason="LibreOffice is not installed"
    )
    @pytest.mark.parametrize("mode", ["note", "full"])
    def test_libreoffice_keeps_each_export_under_its_cap(
        self, mode: str
    ) -> None:
        content = _g1_export(mode)
        reader = PdfReader(
            BytesIO(report_pdf.docx_to_pdf(content, timeout=180))
        )
        assert len(reader.pages) <= MAX_PAGES[mode]
        first = " ".join(reader.pages[0].extract_text().split())
        assert "L'essentiel" in first
        assert "Réponse" in first
        if mode == "note":
            # Page 1 holds all of « L'essentiel », its verification last.
            assert "détails dans l\u2019application" in first
            assert "Faits : établi et à démontrer" not in first


def test_a_statute_number_names_its_collection() -> None:
    labels = memo_labels("fr")
    assert classified_number({"sr": "312.0", "canton": ""}, labels) == (
        "RS 312.0"
    )
    assert classified_number({"sr": "E 5 10", "canton": "GE"}, labels) == (
        "rsGE E 5 10"
    )
    # Another canton's number names it already: never « RS BE 161.1 ».
    assert classified_number({"sr": "BE 161.1", "canton": "BE"}, labels) == (
        "BE 161.1"
    )
