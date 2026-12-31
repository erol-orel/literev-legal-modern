"""Tests for the RAG implementation."""

from __future__ import annotations

import os

from pathlib import Path

import pytest

from django.conf import settings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pydantic import ValidationError

from literev.libs.rag_classes import OpenAIChatGen
from literev.libs.rag_pdf import (
    OpenAIAnswerClient,
    RAGAnswer,
    RagAnswersManager,
    SummaryGeneralAnswer,
    build_consideration_model,
)
from literev.models import (
    Document,
    ProjectDocumentRAG,
    ProjectRAG,
)

# These tests exercise the real OpenAI backend (live completions / embeddings)
# and assert on the model's actual output, so they can't be faithfully mocked.
# No test may call an LLM by default (AGENTS.md): a key in the environment is
# not enough, they run only when LITEREV_LIVE_LLM_TESTS=1 asks for them.
requires_openai = pytest.mark.skipif(
    os.getenv("LITEREV_LIVE_LLM_TESTS") != "1"
    or not os.getenv("OPENAI_API_KEY"),
    reason="Live OpenAI test; set LITEREV_LIVE_LLM_TESTS=1 and OPENAI_API_KEY.",
)


@pytest.fixture
def project_rag(project) -> ProjectRAG:
    query = (
        "Quelles sont les conditions nécessaires pour qu'une victime puisse "
        "obtenir une réparation morale selon l'art. 22 LAVI?"
    )
    project_rag = ProjectRAG(
        project=project,
        query=query,
        status="completed",
    )
    project_rag.save()
    return project_rag


@pytest.fixture
def doc2_txt() -> str:
    txt_path = Path(__file__).parent / "data" / "doc2_raw_document_text.txt"
    with open(txt_path) as f:
        return f.read()


@pytest.fixture
def doc2_txt_chunks(doc2_txt) -> list[str]:
    """Split text into smaller chunks for processing."""
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000, chunk_overlap=200
    )
    return text_splitter.split_text(doc2_txt)


@requires_openai
@pytest.mark.flaky(reruns=3, rerun_except="AssertionError")
def test_rag(project_rag: ProjectRAG, document_real: Document) -> None:
    docs_rag = RagAnswersManager(project_rag.id, [document_real.id])
    docs_rag.run_pipeline()
    assert docs_rag.project_rag.documents.first().answer


@requires_openai
@pytest.mark.flaky(reruns=3, rerun_except="AssertionError")
def test_generation_from_a_text(doc2_txt) -> None:
    template_prompt = (
        "Based on the given context, answer to this question: `{query}`. "
        "If no information is available in the context, "
        "return `Réponse non disponible`, "
        "otherwise, give your answer in only one sentence in french with "
        "the most relevant information. Context: `{context}`"
    )
    query = "minimum vital en France"

    generation = OpenAIChatGen(
        api_key=settings.OPENAI_API_KEY,
        model_name=settings.CHAT_MODEL,
        prompt_template=template_prompt,
        temperature=0,
        output_max_length=16384,
        structured_output=RAGAnswer,
    )
    result = generation.generate(query, context=[doc2_txt])
    assert "réponse non disponible" not in result.answer.lower()


@requires_openai
@pytest.mark.flaky(reruns=3, rerun_except="AssertionError")
@pytest.mark.parametrize(
    "question",
    [
        "minimum vital en France",
        "a combien se monte le minimum vital en France dans le cas d'un "
        "divorce avec enfant?",
        "montant minimum vital france divorce enfant",
    ],
)
def test_answer_from_the_closest_passages(
    question: str, doc2_txt_chunks: list[str]
) -> None:
    answer = OpenAIAnswerClient(settings.OPENAI_API_KEY).get_answer(
        question, doc2_txt_chunks
    )
    assert "réponse non disponible" not in answer["answer"].lower()
    assert answer["citation"]


@requires_openai
@pytest.mark.django_db
def test_generate_general_summary_with_valid_answers(project_rag):
    doc1 = Document.objects.create(
        project=project_rag.project,
        procedure_type="ProcA",
        raw_document_text="La responsabilité civile découle d'une faute.",
    )
    doc2 = Document.objects.create(
        project=project_rag.project,
        procedure_type="ProcB",
        raw_document_text="Un dommage psychologique peut justifier une compensation.",
    )

    ProjectDocumentRAG.objects.create(
        project_rag=project_rag,
        document=doc1,
        answer="Une faute entraîne la responsabilité civile.",
        citation="Citation document 1.",
        confidence_score=0.9,
    )
    ProjectDocumentRAG.objects.create(
        project_rag=project_rag,
        document=doc2,
        answer="La compensation pour dommages psychologiques est possible.",
        citation="Citation document 2.",
        confidence_score=0.85,
    )
    rag_documents_w_valid_answers = (
        ProjectDocumentRAG.objects.filter(
            project_rag=project_rag,
            document_id__in=[doc1.id, doc2.id],
        )
        .exclude(
            answer__in=[
                "",
                "No content available.",
                "Error generating response.",
                "Réponse non disponible",
                "No content available",
            ]
        )
        .select_related("document")
    )
    documents_rag_w_scores = rag_documents_w_valid_answers.filter(
        confidence_score__gt=0.0
    )

    answers = [doc_rag.answer.strip() for doc_rag in documents_rag_w_scores]
    rag_processor = RagAnswersManager(
        project_rag_id=project_rag.id, documents_ids=[doc1.id, doc2.id]
    )

    result = rag_processor.summary_generator.get_summary(
        project_rag.query, answers, False
    )

    assert isinstance(result["summary"], str)
    assert result["summary"].strip() != ""
    assert isinstance(result["considerations"], list)

    if result["considerations"]:
        assert all(isinstance(c, str) for c in result["considerations"])


@pytest.mark.django_db
def test_generate_general_summary_no_valid_answers(project_rag):
    doc1 = Document.objects.create(
        project=project_rag.project,
        procedure_type="ProcX",
        raw_document_text="Texte vide ou non pertinent.",
    )
    doc2 = Document.objects.create(
        project=project_rag.project,
        procedure_type="ProcY",
        raw_document_text="Document sans contenu utile.",
    )

    ProjectDocumentRAG.objects.create(
        project_rag=project_rag,
        document=doc1,
        answer="Réponse non disponible",
        citation="Pas de citation.",
        confidence_score=0.0,
    )
    ProjectDocumentRAG.objects.create(
        project_rag=project_rag,
        document=doc2,
        answer="No content available.",
        citation="Empty citation.",
        confidence_score=0.0,
    )
    rag_documents_w_valid_answers = (
        ProjectDocumentRAG.objects.filter(
            project_rag=project_rag,
            document_id__in=[doc1.id, doc2.id],
        )
        .exclude(
            answer__in=[
                "",
                "No content available.",
                "Error generating response.",
                "Réponse non disponible",
                "No content available",
            ]
        )
        .select_related("document")
    )
    documents_rag_w_scores = rag_documents_w_valid_answers.filter(
        confidence_score__gt=0.0
    )

    answers = [doc_rag.answer.strip() for doc_rag in documents_rag_w_scores]

    rag_processor = RagAnswersManager(
        project_rag_id=project_rag.id, documents_ids=[doc1.id, doc2.id]
    )

    result = rag_processor.summary_generator.get_summary(
        project_rag.query, answers, False
    )

    assert result == {
        "summary": "Résumé non disponible",
        "considerations": [],
    }


@requires_openai
@pytest.mark.django_db
def test_generate_general_summary_strips_whitespace(project_rag):
    doc = Document.objects.create(
        project=project_rag.project,
        procedure_type="ProcX",
        raw_document_text=(
            "   Le tribunal a confirmé la responsabilité civile "
            "du défendeur en raison d'une faute prouvée.   "
        ),
    )

    ProjectDocumentRAG.objects.create(
        project_rag=project_rag,
        document=doc,
        answer="La responsabilité est engagée.",
        citation="Décision du tribunal.",
        confidence_score=0.95,
    )

    rag_documents_w_valid_answers = (
        ProjectDocumentRAG.objects.filter(
            project_rag=project_rag,
            document_id__in=[doc.id],
        )
        .exclude(
            answer__in=[
                "",
                "No content available.",
                "Error generating response.",
                "Réponse non disponible",
                "No content available",
            ]
        )
        .select_related("document")
    )
    documents_rag_w_scores = rag_documents_w_valid_answers.filter(
        confidence_score__gt=0.0
    )

    answers = [doc_rag.answer.strip() for doc_rag in documents_rag_w_scores]

    rag_processor = RagAnswersManager(
        project_rag_id=project_rag.id, documents_ids=[doc.id]
    )
    result = rag_processor.summary_generator.get_summary(
        project_rag.query, answers, False
    )

    assert isinstance(result["summary"], str)
    assert result["summary"] == result["summary"].strip()
    assert isinstance(result["considerations"], list)


@pytest.mark.django_db
def test_generate_open_answer_statistics(project_rag, document_real):
    doc = document_real

    ProjectDocumentRAG.objects.create(
        project_rag=project_rag,
        document=doc,
        citation="Extrait A",
        answer="Ce document montre que la mesure est précise et évolutive.",
        confidence_score=0.9,
    )
    ProjectDocumentRAG.objects.create(
        project_rag=project_rag,
        document=doc,
        citation="Extrait B",
        answer="Cette réponse ne soutient pas les points mentionnés.",
        confidence_score=0.95,
    )

    processor = RagAnswersManager(
        project_rag_id=project_rag.id, documents_ids=[doc.id]
    )

    summary_obj = SummaryGeneralAnswer(
        summary="Résumé être generale",
        considerations=[
            "La mesure doit être précise.",
            "Elle doit être évolutive.",
        ],
    )

    rag_documents_w_valid_answers = (
        ProjectDocumentRAG.objects.filter(
            project_rag=project_rag,
            document_id__in=[doc.id],
        )
        .exclude(
            answer__in=[
                "",
                "No content available.",
                "Error generating response.",
                "Réponse non disponible",
                "No content available",
            ]
        )
        .select_related("document")
    )

    documents_rag_w_scores = rag_documents_w_valid_answers.filter(
        confidence_score__gt=0.0
    )

    stats = processor.stats_generator.generate_open_answer_statistics(
        project_rag.query, documents_rag_w_scores, summary_obj.considerations
    )

    assert stats["total_documents"] == 2
    assert "La mesure doit être précise." in stats["consideration_frequencies"]
    assert "Elle doit être évolutive." in stats["consideration_frequencies"]


def test_build_consideration_model_validation_success():
    model = build_consideration_model(2)
    data = model(argument_1=True, argument_2=False)

    assert data.argument_1 is True
    assert data.argument_2 is False


def test_build_consideration_model_validation_missing_field():
    model = build_consideration_model(2)

    with pytest.raises(ValidationError) as exc:
        model(argument_1=True)

    assert "argument_2" in str(exc.value)


def test_build_consideration_model_validation_wrong_type():
    EvaluationModel = build_consideration_model(2)

    with pytest.raises(ValidationError):
        EvaluationModel(argument_1="not a bool", argument_2=True)


@requires_openai
@pytest.mark.django_db
def test_check_question_type_open_and_closed(project_rag):
    project_rag.query = "Est-ce que la garde partagée est accordée ?"
    project_rag.save()
    processor_closed = RagAnswersManager(
        project_rag_id=project_rag.id, documents_ids=[]
    )
    assert (
        processor_closed.query_classifier.get_question_type(project_rag.query)
        == "closed"
    )

    project_rag.query = (
        "Quels sont les critères pour obtenir une réparation morale ?"
    )
    project_rag.save()
    processor_open = RagAnswersManager(
        project_rag_id=project_rag.id, documents_ids=[]
    )
    processor_open.project_rag = project_rag
    assert (
        processor_open.query_classifier.get_question_type(project_rag.query)
        == "open"
    )


@pytest.mark.django_db
def test_tag_answers_considerations(project_rag, document_real):
    ProjectDocumentRAG.objects.create(
        project_rag=project_rag,
        document=document_real,
        answer="Le parent doit subvenir aux besoins de l'enfant.",
        citation="Extrait loi A",
        citation_context=["Extrait loi A"],
        confidence_score=0.9,
    )

    processor = RagAnswersManager(
        project_rag_id=project_rag.id, documents_ids=[]
    )

    stats = {
        "consideration_frequencies": {
            "Obligation alimentaire": 1,
        },
        "affirmed_docs_by_consideration": {
            "Obligation alimentaire": [document_real.id],
        },
    }
    considerations = ["Obligation alimentaire"]

    rag_documents_w_valid_answers = (
        ProjectDocumentRAG.objects.filter(
            project_rag=project_rag,
            document_id__in=[document_real.id],
        )
        .exclude(
            answer__in=[
                "",
                "No content available.",
                "Error generating response.",
                "Réponse non disponible",
                "No content available",
            ]
        )
        .select_related("document")
    )

    documents_rag_w_scores = rag_documents_w_valid_answers.filter(
        confidence_score__gt=0.0
    )

    tagged_considerations = (
        processor.stats_generator.tag_answers_considerations(
            considerations=considerations,
            valid_rags=documents_rag_w_scores,
            classification_stats=stats,
        )
    )

    assert tagged_considerations
    tagged = tagged_considerations[0]

    assert tagged["text"] == "Obligation alimentaire"
    assert isinstance(tagged["procedure_types"], list)
    assert isinstance(tagged["frequency"], int)
    assert "Obligation alimentaire" in tagged["tagged"]
