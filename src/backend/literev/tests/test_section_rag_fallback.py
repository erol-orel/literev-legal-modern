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

from literev.libs import section_rag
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
    """Answers with the first chunk of the reasoning."""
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
    index = ExportOnlyIndex()
    with (
        mock.patch.object(
            section_rag, "embed_section_query", return_value=[0.0]
        ),
        mock.patch.object(
            section_rag, "get_best_section_chunks_es", side_effect=index.chunks
        ),
        mock.patch.object(section_rag, "llm_answer", side_effect=fake_answer),
        mock.patch.object(section_rag, "faithfulness", return_value=1.0),
        mock.patch.object(
            section_rag, "_json_reply", return_value='{"summary": "s"}'
        ),
    ):
        section_rag.SectionRun(
            project_rag.id, [export.id, added.id], "chambre_penale"
        ).run()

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
    document = Document(record_key=NEW_KEY, raw_document_text=CAPTIONED_TEXT)
    with mock.patch.object(
        section_rag,
        "get_best_section_chunks_es",
        side_effect=ExportOnlyIndex().chunks,
    ):
        blocks = section_rag.section_chunks(
            document, QUESTION, [0.0], "chambre_penale"
        )

    assert blocks["Majeure"] == []
    assert "célérité" in blocks["Mineure-Subsommation"][0]


def test_a_decision_without_text_has_an_empty_answer() -> None:
    with mock.patch.object(
        section_rag,
        "get_best_section_chunks_es",
        side_effect=ExportOnlyIndex().chunks,
    ):
        answer = section_rag.answer_sections(
            Document(record_key=NEW_KEY, raw_document_text=""),
            QUESTION,
            [0.0],
            "chambre_penale",
        )
    assert (answer.valid, answer.failed) == (False, False)
    assert set(json.loads(answer.text).values()) == {""}
