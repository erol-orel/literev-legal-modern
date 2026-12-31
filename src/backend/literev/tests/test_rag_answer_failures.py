"""A project RAG run whose model calls fail.

A failed call is never cached (the next run asks again) and marks the run
incomplete, so an identical question is not answered by the broken run; a
cached answer belongs to the model that wrote it.
"""

from __future__ import annotations

import json

from pathlib import Path
from unittest import mock

import pytest

from literev.libs import rag_pdf
from literev.libs.file_cache import FileCache
from literev.libs.rag_runs import ANSWER_ERROR, run_is_incomplete
from literev.models import Document, Project, ProjectDocumentRAG, ProjectRAG

QUESTION = "Quel délai de résiliation ?"


@pytest.fixture
def answer_cache(tmp_path: Path):
    cache = FileCache(target_dir=tmp_path)
    with mock.patch.object(rag_pdf, "DOCUMENT_CACHE", cache):
        yield cache


@pytest.fixture
def run(db) -> ProjectRAG:
    project = Project.objects.create(name="RAG", query='"bail"')
    return ProjectRAG.objects.create(project=project, query=QUESTION)


def _manager(run: ProjectRAG) -> rag_pdf.RagAnswersManager:
    manager = rag_pdf.RagAnswersManager.__new__(rag_pdf.RagAnswersManager)
    manager.project_rag = run
    manager.documents_ids = []
    manager.incomplete = False
    manager.answer_generator = mock.MagicMock()
    return manager


def _classified(document: Document, **_kwargs: object) -> dict:
    return {
        "results": [{"majeures": [], "mineures": ["Le délai est d'un mois."]}]
    }


@pytest.mark.django_db
def test_a_failed_answer_is_not_cached_and_marks_the_run(
    run: ProjectRAG, answer_cache: FileCache
) -> None:
    document = Document.objects.create(project=run.project)
    manager = _manager(run)
    manager.answer_generator.get_answer.side_effect = TimeoutError
    with mock.patch.object(
        rag_pdf.RAGClassificationBuilder,
        "load_or_classify_document",
        side_effect=_classified,
    ):
        manager.get_and_save_answers_from_documents([document])

    assert manager.incomplete is True
    saved = ProjectDocumentRAG.objects.get(project_rag=run)
    assert saved.answer == ANSWER_ERROR
    key = rag_pdf.answer_cache_key(QUESTION, document.id)
    assert answer_cache.load(key) is None

    # The next run asks the model again and caches its answer.
    manager = _manager(run)
    manager.answer_generator.get_answer.return_value = {
        "answer": "Un mois.",
        "citation": "Le délai est d'un mois.",
        "citation_context": [],
    }
    with mock.patch.object(
        rag_pdf.RAGClassificationBuilder,
        "load_or_classify_document",
        side_effect=_classified,
    ):
        manager.get_and_save_answers_from_documents([document])
    assert manager.incomplete is False
    assert answer_cache.load(key)["answer"] == "Un mois."


@pytest.mark.django_db
def test_a_failed_classification_is_an_error_answer_not_cached(
    run: ProjectRAG, answer_cache: FileCache
) -> None:
    document = Document.objects.create(project=run.project)
    manager = _manager(run)
    with mock.patch.object(
        rag_pdf.RAGClassificationBuilder,
        "load_or_classify_document",
        side_effect=ConnectionError,
    ):
        manager.get_and_save_answers_from_documents([document])
    assert manager.incomplete is True
    assert (
        ProjectDocumentRAG.objects.get(project_rag=run).answer == ANSWER_ERROR
    )
    assert (
        answer_cache.load(rag_pdf.answer_cache_key(QUESTION, document.id))
        is None
    )
    manager.answer_generator.get_answer.assert_not_called()


def test_another_model_does_not_reuse_a_cached_answer(settings) -> None:
    settings.USE_HACTAR_LLM = False
    settings.CHAT_MODEL = "model-a"
    first = rag_pdf.answer_cache_key(QUESTION, 7)
    settings.CHAT_MODEL = "model-b"
    assert rag_pdf.answer_cache_key(QUESTION, 7) != first


@pytest.mark.django_db
def test_a_failed_summary_marks_the_run_incomplete(run: ProjectRAG) -> None:
    generator = rag_pdf.OpenAISummaryGenerator("key")
    with mock.patch.object(rag_pdf, "get_rag_generator") as factory:
        factory.return_value.generate.side_effect = TimeoutError
        summary = generator.get_summary(QUESTION, ["Un mois."], True)
    run.summary_answer = json.dumps(summary)
    run.status = "completed"
    run.save()
    assert run_is_incomplete(run) is True


@pytest.mark.django_db
def test_a_section_run_with_a_failed_summary_is_incomplete(
    run: ProjectRAG,
) -> None:
    document = Document.objects.create(project=run.project, record_key="K1")
    generator = rag_pdf.CustomRagAnswersGenerator.__new__(
        rag_pdf.CustomRagAnswersGenerator
    )
    generator.project_rag = run
    generator.documents_ids = [document.id]
    generator.chambre_name = "chambre_civile"
    answer = json.dumps(
        {
            "Examen des faits": [],
            "Analyse juridique (subsomption)": ["Un mois."],
            "Décision finale": [],
        }
    )
    with (
        mock.patch.object(rag_pdf, "embed_section_query", return_value=[0.0]),
        mock.patch.object(
            rag_pdf,
            "get_answer_document_worker",
            return_value=(
                document.id,
                {"Majeure": [], "Mineure-Subsommation": ["Un mois."]},
                answer,
                False,
            ),
        ),
        mock.patch.object(
            rag_pdf, "compute_faithfulness_scores", return_value={}
        ),
        mock.patch.object(
            rag_pdf.CustomRagAnswersGenerator,
            "create_table_summary",
            return_value="[ERROR]",
        ),
    ):
        generator.get_and_save_answers_from_documents()
    run.refresh_from_db()
    assert run.status == "completed"
    assert json.loads(run.summary_answer)["incomplete"] is True
    assert run_is_incomplete(run) is True
