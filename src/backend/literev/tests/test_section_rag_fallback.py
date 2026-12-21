"""A decision without indexed sections still gets a section answer.

The chambers' section indexes (``<source>_sections``) were built from
the court's export; the decisions ``update_geneva_chambers`` adds from
entscheidsuche are not in them. The section pipeline then cuts the
decision's own text into sections (``lr_legal.question_section_chunks``)
instead of storing an empty answer. No model is called: the answer step is a
fake that answers from the context it is given.
"""

from __future__ import annotations

import json

from pathlib import Path
from unittest import mock

import pytest

from django.test import override_settings

from literev.libs import rag_pdf
from literev.libs.es_section_retrieval import SECTION_NAMES
from literev.models import Document, ProjectDocumentRAG, ProjectRAG
from lr_legal import question_section_chunks

GENEVA = json.loads(
    (
        Path(__file__).parent
        / "data"
        / "entscheidsuche"
        / "geneva_records.json"
    ).read_text()
)
NEW_KEY = (
    "GE_CJ_011_P-19546-2024_2025-10-07"  # gitleaks:allow (a decision key)
)
NEW_TEXT = GENEVA[NEW_KEY]["attachment"]["content"]
EXPORT_KEY = "3300001"
EXPORT_CHUNK = "La Chambre retient que la suspension était justifiée."
QUESTION = (
    "La suspension de l'instruction viole-t-elle le principe de célérité ?"
)


class ExportOnlyIndex:
    """A section index built from the export: one record has chunks."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def chunks(
        self,
        record_key: str,
        question: str,
        query_vector: list[float],
        source: str,
    ) -> dict[str, list[str]]:
        """Stands for ``get_best_section_chunks_es``."""
        self.asked.append(record_key)
        blocks: dict[str, list[str]] = {
            section: [] for section in SECTION_NAMES
        }
        if record_key == EXPORT_KEY:
            blocks["Mineure-Subsommation"] = [EXPORT_CHUNK]
        return blocks


def fake_answer(question: str, blocks: dict[str, list[str]]) -> str:
    """Answers like ``llm_answer``: nothing without context outside the
    Majeure, else the first chunk of the reasoning."""
    if not rag_pdf.has_section_context(blocks):
        return "No relevant context was found for this document."
    return json.dumps(
        {
            "Examen des faits": "",
            "Analyse juridique (subsomption)": blocks["Mineure-Subsommation"][
                0
            ][:80],
            "Décision finale": "",
        }
    )


@pytest.mark.django_db
@override_settings(RAG_MAX_WORKERS=2)
def test_an_added_decision_is_answered_from_its_own_text(project) -> None:
    export = Document.objects.create(
        project=project,
        chamber="pcpr",
        record_key=EXPORT_KEY,
        raw_document_text="Texte de l'export.",
    )
    added = Document.objects.create(
        project=project,
        chamber="pcpr",
        record_key=NEW_KEY,
        raw_document_text=NEW_TEXT,
    )
    project_rag = ProjectRAG.objects.create(project=project, query=QUESTION)
    generator = rag_pdf.CustomRagAnswersGenerator.__new__(
        rag_pdf.CustomRagAnswersGenerator
    )
    generator.project_rag = project_rag
    generator.documents_ids = [export.id, added.id]
    generator.chambre_name = "chambre_penale"
    index = ExportOnlyIndex()
    summary = json.dumps(
        {"summary": "s", "key_elements": [], "law_articles": []}
    )
    with (
        mock.patch.object(rag_pdf, "embed_section_query", return_value=[0.0]),
        mock.patch.object(
            rag_pdf, "get_best_section_chunks_es", side_effect=index.chunks
        ),
        mock.patch.object(rag_pdf, "llm_answer", side_effect=fake_answer),
        mock.patch.object(
            rag_pdf, "compute_faithfulness_scores", return_value={}
        ),
        mock.patch.object(
            rag_pdf.CustomRagAnswersGenerator,
            "create_table_summary",
            return_value=summary,
        ),
    ):
        generator.get_and_save_answers_from_documents()

    assert sorted(index.asked) == sorted([EXPORT_KEY, NEW_KEY])
    answers = {
        rag.document.record_key: rag
        for rag in ProjectDocumentRAG.objects.filter(project_rag=project_rag)
    }
    reasoning = "Analyse juridique (subsomption)"
    assert json.loads(answers[EXPORT_KEY].answer)[reasoning] == EXPORT_CHUNK
    own = answers[NEW_KEY]
    assert json.loads(own.answer)[reasoning]
    # The context is the decision's own text, cut into sections.
    assert (
        own.citation_context["Mineure-Subsommation"]
        == (
            question_section_chunks(NEW_TEXT, QUESTION, top_k=8)[
                "Mineure-Subsommation"
            ]
        )
    )
    assert "P/19546/2024" in own.citation_context["Mineure-Subsommation"][0]
    project_rag.refresh_from_db()
    assert project_rag.valid_answer_count == 2
    assert project_rag.status == "completed"


CAPTIONED_TEXT = """Siégeant : Madame Alessandra CAMBI FAVRE-BULLE, présidente ; Madame
Corinne CHAPPUIS BUGNON et Monsieur Pierre BUNGENER, juges ; A______,
recourant, représenté par Me B______, avocat.

Sachverhalt:

A. Le Ministère public a suspendu l'instruction le 3 mars 2025, dans
l'attente d'une expertise psychiatrique du prévenu.

Erwägungen:

1. La suspension de l'instruction ne viole pas le principe de célérité,
la cause attendant une expertise que le prévenu a lui-même demandée. Le
principe de célérité n'est violé que lorsque l'autorité reste inactive
sans justification pendant une période déraisonnable.

2. En l'espèce, l'expertise a été ordonnée sans délai et l'expert a été
relancé à deux reprises ; la durée de la suspension, de quelques mois,
reste dans les limites admises par la jurisprudence pour une expertise
psychiatrique, de sorte que le grief doit être rejeté.

Demnach erkennt die Kammer:

1. Der Rekurs wird abgewiesen.
"""


def test_the_caption_is_never_given_as_the_legal_rule() -> None:
    """Before the facts, a cantonal decision has its caption (bench,
    parties, counsel), which the project summary would read as the rule."""
    assert question_section_chunks(CAPTIONED_TEXT, QUESTION, top_k=8)[
        "Majeure"
    ]
    payload = {"id": 1, "record_key": NEW_KEY, "text": CAPTIONED_TEXT}
    with (
        mock.patch.object(rag_pdf, "llm_answer", side_effect=fake_answer),
        mock.patch.object(
            rag_pdf,
            "get_best_section_chunks_es",
            side_effect=ExportOnlyIndex().chunks,
        ),
    ):
        _, blocks, answer, _failed = rag_pdf.get_answer_document_worker(
            payload, QUESTION, [0.0], "chambre_penale"
        )

    assert blocks["Majeure"] == []
    assert "célérité" in blocks["Mineure-Subsommation"][0]
    assert json.loads(answer)["Analyse juridique (subsomption)"]


def test_a_decision_without_text_keeps_the_empty_answer() -> None:
    with mock.patch.object(
        rag_pdf,
        "get_best_section_chunks_es",
        side_effect=ExportOnlyIndex().chunks,
    ):
        _, blocks, answer, _failed = rag_pdf.get_answer_document_worker(
            {"id": 1, "record_key": NEW_KEY, "text": ""},
            QUESTION,
            [0.0],
            "chambre_penale",
        )
    assert not rag_pdf.has_section_context(blocks)
    assert json.loads(answer) == {
        "Examen des faits": [],
        "Analyse juridique (subsomption)": [],
        "Décision finale": [],
    }
