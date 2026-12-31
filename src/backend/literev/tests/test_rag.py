"""« Interroger » with the real model.

No test may call an LLM by default (AGENTS.md): these run only when
``LITEREV_LIVE_LLM_TESTS=1`` asks for them, beside a key.
"""

from __future__ import annotations

import json
import os

from pathlib import Path

import pytest

from literev.libs import rag_answers
from literev.models import Document, ProjectRAG

pytestmark = [
    pytest.mark.skipif(
        os.getenv("LITEREV_LIVE_LLM_TESTS") != "1"
        or not os.getenv("OPENAI_API_KEY"),
        reason="Live OpenAI test; set LITEREV_LIVE_LLM_TESTS=1 and "
        "OPENAI_API_KEY.",
    ),
    pytest.mark.django_db(transaction=True),
]
DECISION = Path(__file__).parent / "data" / "doc2_raw_document_text.txt"


@pytest.mark.parametrize(
    "question",
    [
        "minimum vital en France",
        "a combien se monte le minimum vital en France dans le cas d'un "
        "divorce avec enfant?",
    ],
)
def test_a_decision_answers(question: str) -> None:
    answer = rag_answers.answer_decision(
        question, Document(pk=1, raw_document_text=DECISION.read_text())
    )
    assert answer.valid
    assert answer.citation


def test_a_run_ends_with_a_summary(project) -> None:
    document = Document.objects.create(
        project=project, raw_document_text=DECISION.read_text()
    )
    run = ProjectRAG.objects.create(
        project=project, query="Quels critères fixent le minimum vital ?"
    )
    rag_answers.WholeDecisionRun(run.pk, [document.pk]).run()
    run.refresh_from_db()
    summary = json.loads(run.summary_answer or "{}")
    assert summary["summary"]
    assert summary["considerations"]
