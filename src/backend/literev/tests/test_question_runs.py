"""« Interroger »: the runs of a question over a project's decisions.

No model is called: each test says what the generator, the scorer or the
section answer reply.
"""

from __future__ import annotations

import json
import threading

from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from literev.libs import rag_answers, section_rag
from literev.libs.document_content import cited_passages
from literev.libs.file_cache import FileCache
from literev.libs.rag_answers import Answer, WholeDecisionRun
from literev.libs.rag_runs import ANSWER_ERROR, run_is_incomplete
from literev.models import (
    Document,
    Project,
    ProjectDocumentRAG,
    ProjectRAG,
    ProjectRAGStats,
)
from lr_rag import (
    ClosedAnswerClassification,
    QuestionTypeClassification,
    RAGAnswer,
    SummaryGeneralAnswer,
)

QUESTION = "Quel délai de résiliation ?"


class Model:
    """Replies per output type; an exception is raised."""

    def __init__(self, **replies: Any) -> None:
        self.replies = replies
        self.asked: list[tuple[str, str, list[str]]] = []

    def __call__(self, prompt: str, output: type, **kwargs: Any) -> Any:
        def generate(query: str, context: list[str]) -> Any:
            self.asked.append((output.__name__, prompt, context))
            reply = self.replies[output.__name__]
            if callable(reply):
                reply = reply(context)
            if isinstance(reply, Exception):
                raise reply
            return reply

        return mock.Mock(generate=generate)

    def calls(self, output: str) -> int:
        return sum(name == output for name, _, _ in self.asked)


def an_answer(text: str = "Un mois.") -> RAGAnswer:
    return RAGAnswer(answer=text, highlight="Le délai est d'un mois.")


OPEN = QuestionTypeClassification(question_type="open")
CLOSED = QuestionTypeClassification(question_type="closed")
SUMMARY = SummaryGeneralAnswer(
    summary="Le délai est d'un mois.", considerations=[]
)


@pytest.fixture(autouse=True)
def answer_cache(tmp_path: Path):
    cache = FileCache(tmp_path / "answers")
    with mock.patch.object(rag_answers, "DOCUMENT_CACHE", cache):
        yield cache


@pytest.fixture
def score():
    with mock.patch.object(
        rag_answers, "get_faithfulness_score", new=mock.AsyncMock()
    ) as scorer:
        scorer.return_value = 0.8
        yield scorer


@pytest.fixture
def run(db) -> ProjectRAG:
    project = Project.objects.create(name="RAG", query='"bail"')
    return ProjectRAG.objects.create(project=project, query=QUESTION)


def decisions(run: ProjectRAG, count: int = 1) -> list[int]:
    return [
        Document.objects.create(
            project=run.project,
            procedure_type="Bail",
            decision_type=f"ACJC/{n}/2024",
            raw_document_text=f"Décision {n}. Le délai est d'un mois.",
        ).pk
        for n in range(count)
    ]


def ask(run: ProjectRAG, ids: list[int], model: Model, **options: Any) -> dict:
    with mock.patch.object(rag_answers, "generator", new=model):
        WholeDecisionRun(run.pk, ids).run(**options)
    run.refresh_from_db()
    return json.loads(run.summary_answer or "{}")


@pytest.mark.django_db
def test_each_decision_is_read_whole_and_scored(run, score) -> None:
    ids = decisions(run, 3)
    model = Model(
        QuestionTypeClassification=OPEN,
        RAGAnswer=an_answer(),
        SummaryGeneralAnswer=SUMMARY,
    )
    assert ask(run, ids, model)["summary"] == "Le délai est d'un mois."
    assert run.status == "completed"
    assert (run.num_documents, run.valid_answer_count) == (3, 3)
    rows = ProjectDocumentRAG.objects.filter(project_rag=run)
    assert {row.document_id for row in rows} == set(ids)
    assert all(row.confidence_score == 0.8 for row in rows)
    assert rows[0].citation == "Le délai est d'un mois."
    read = [c for name, _, c in model.asked if name == "RAGAnswer"]
    assert ["Décision 1. Le délai est d'un mois."] in read
    assert run_is_incomplete(run) is False


@pytest.mark.django_db
def test_an_answered_decision_is_not_asked_again(run, score) -> None:
    ids = decisions(run)
    replies = {
        "QuestionTypeClassification": OPEN,
        "RAGAnswer": an_answer(),
        "SummaryGeneralAnswer": SUMMARY,
    }
    ask(run, ids, Model(**replies))
    again = Model(**replies)
    ask(run, ids, again)
    assert again.calls("RAGAnswer") == 0
    assert score.await_count == 1
    assert run.documents.count() == 2


@pytest.mark.django_db
def test_a_failed_answer_is_not_cached_and_marks_the_run(run, score) -> None:
    (pk,) = decisions(run)
    summary = ask(
        run,
        [pk],
        Model(QuestionTypeClassification=OPEN, RAGAnswer=TimeoutError()),
    )
    assert summary["incomplete"] is True
    assert run_is_incomplete(run) is True
    assert run.documents.get().answer == ANSWER_ERROR
    key = rag_answers.answer_cache_key(QUESTION, pk)
    assert rag_answers.DOCUMENT_CACHE.load(key) is None


@pytest.mark.django_db
def test_an_answer_without_its_score_is_kept_but_asked_again(
    run, score
) -> None:
    (pk,) = decisions(run)
    score.side_effect = TimeoutError
    model = Model(
        QuestionTypeClassification=OPEN,
        RAGAnswer=an_answer(),
        SummaryGeneralAnswer=SUMMARY,
    )
    ask(run, [pk], model)
    row = run.documents.get()
    assert (row.answer, row.confidence_score) == ("Un mois.", None)
    assert run.valid_answer_count == 1
    key = rag_answers.answer_cache_key(QUESTION, pk)
    assert rag_answers.DOCUMENT_CACHE.load(key) is None


@pytest.mark.django_db
def test_decisions_that_say_nothing_leave_no_summary(run, score) -> None:
    ids = decisions(run, 2)
    ids.append(Document.objects.create(project=run.project).pk)
    model = Model(
        QuestionTypeClassification=OPEN,
        RAGAnswer=an_answer("Réponse non disponible"),
    )
    assert ask(run, ids, model) == {
        "summary": "Résumé non disponible",
        "considerations": [],
    }
    assert run.valid_answer_count == 0
    assert run.documents.count() == 3
    score.assert_not_awaited()


@pytest.mark.django_db
def test_a_yes_or_no_question_is_counted(run, score) -> None:
    ids = decisions(run, 4)
    verdicts = iter(["oui", "oui", "non"])
    lock = threading.Lock()

    def verdict(_context: list[str]) -> Any:
        with lock:
            category = next(verdicts, None)
        if category is None:
            return TimeoutError()
        return ClosedAnswerClassification(answer="", category=category)

    model = Model(
        QuestionTypeClassification=CLOSED,
        RAGAnswer=an_answer(),
        SummaryGeneralAnswer=SUMMARY,
        ClosedAnswerClassification=verdict,
    )
    assert ask(run, ids, model)["considerations"] == []
    stats = ProjectRAGStats.objects.get(project_rag=run).classification_stats
    assert stats["counts"] == {"oui": 2, "non": 1, "peut_etre": 0, "mixte": 0}
    assert stats["percentages"]["oui"] == 50.0
    assert stats["total"] == 4


@pytest.mark.django_db
def test_considerations_are_asked_and_counted(run, score) -> None:
    ids = decisions(run, 2)

    def support(context: list[str]) -> Any:
        return mock.Mock(argument_1=True, argument_2=False)

    model = Model(
        QuestionTypeClassification=OPEN,
        RAGAnswer=an_answer(),
        SummaryGeneralAnswer=SummaryGeneralAnswer(
            summary="s", considerations=["Le délai légal.", " ", "L'usage."]
        ),
        DynamicEvaluationModel=support,
    )
    listed = ask(run, ids, model)["considerations"]
    assert [(c["text"], c["frequency"], c["percent"]) for c in listed] == [
        ("Le délai légal.", 2, 100.0),
        ("L'usage.", 0, 0.0),
    ]
    # The decisions that support it, by their citation.
    assert sorted(listed[0]["procedure_types"]) == [
        "ACJC/0/2024",
        "ACJC/1/2024",
    ]
    assert listed[1]["procedure_types"] == []
    prompt = next(p for n, p, _ in model.asked if n == "SummaryGeneralAnswer")
    assert "at most 6" in prompt
    assert "{query}" in prompt and "{context}" in prompt


def test_the_summary_is_in_the_question_s_language() -> None:
    model = Model(SummaryGeneralAnswer=SUMMARY)
    with mock.patch.object(rag_answers, "generator", new=model):
        rag_answers.summarise(
            "Le licenciement a-t-il été jugé abusif ?",
            ["Das Gericht verneint eine missbräuchliche Kündigung."] * 5,
            considerations=False,
        )
    assert "in French" in model.asked[0][1]


@pytest.mark.django_db
def test_a_failed_summary_marks_the_run_incomplete(run, score) -> None:
    model = Model(
        QuestionTypeClassification=TimeoutError(),
        RAGAnswer=an_answer(),
        SummaryGeneralAnswer=TimeoutError(),
    )
    ask(run, decisions(run), model)
    assert run.status == "completed"
    assert run_is_incomplete(run) is True


@pytest.mark.django_db
def test_only_as_many_decisions_as_wanted_are_asked(run, score) -> None:
    """The best decisions first, until enough of them have an answer."""
    ids = decisions(run, 12)
    silent = {f"Décision {n}. Le délai est d'un mois." for n in (0, 2)}

    def reply(context: list[str]) -> RAGAnswer:
        text = "Réponse non disponible" if context[0] in silent else "Oui."
        return an_answer(text)

    model = Model(
        QuestionTypeClassification=OPEN,
        RAGAnswer=reply,
        SummaryGeneralAnswer=SUMMARY,
    )
    with mock.patch.object(
        rag_answers, "sort_documents_by_es_score", lambda _p, d: d
    ):
        ask(run, ids, model, max_answers=3)
    assert run.valid_answer_count == 3
    assert model.calls("RAGAnswer") == 5
    assert set(run.documents.values_list("document_id", flat=True)) == set(
        ids[:5]
    )


@pytest.mark.django_db(transaction=True)
def test_decisions_are_read_at_once(run, settings) -> None:
    settings.RAG_MAX_WORKERS = 4
    together = threading.Barrier(4, timeout=10)

    def worker(_document: Document) -> Answer:
        together.wait()  # breaks unless four run at the same time
        return Answer("Oui.", valid=True)

    documents = list(Document.objects.filter(pk__in=decisions(run, 4)))
    rows = WholeDecisionRun(run.pk, []).ask(documents, worker)
    assert [row.document for row in rows] == documents


def test_scores_do_not_wait_for_each_other() -> None:
    """asgiref runs « thread sensitive » calls one by one, whatever thread
    asks: the scores of a run took as long as one after the other."""
    from literev.libs.scoring import FaithfulnessLLM

    together = threading.Barrier(3, timeout=10)

    def create(**_kwargs: Any) -> Any:
        together.wait()
        return mock.MagicMock()

    client = mock.MagicMock()
    client.chat.completions.create = create
    judge = FaithfulnessLLM(client, "model", {})

    def call(_: int) -> None:
        import asyncio

        asyncio.run(judge._call("prompt"))

    with mock.patch.object(rag_answers.settings, "RAG_MAX_WORKERS", 3):
        rag_answers.at_once(call, range(3))


def test_another_model_does_not_reuse_a_cached_answer(settings) -> None:
    settings.USE_HACTAR_LLM = False
    settings.CHAT_MODEL = "model-a"
    first = rag_answers.answer_cache_key(QUESTION, 7)
    settings.CHAT_MODEL = "model-b"
    assert rag_answers.answer_cache_key(QUESTION, 7) != first


def test_a_text_too_long_for_the_model_is_read_by_passages(settings) -> None:
    settings.USE_HACTAR_LLM = False
    with mock.patch.object(
        rag_answers, "closest_passages", return_value=["p"]
    ) as closest:
        assert rag_answers.read_decision("q", "court") == ["court"]
        closest.assert_not_called()
        long_text = "Le bail. " * 40_000
        assert rag_answers.read_decision("q", long_text) == ["p"]
        assert closest.call_args.kwargs["count"] == 300
        settings.USE_HACTAR_LLM = True
        assert rag_answers.read_decision("q", "court") == ["p"]
        assert closest.call_args.kwargs["count"] == 30


# Answers in three parts --------------------------------------------------------

REASONING = section_rag.REASONING[0]


def three_part_run(
    run: ProjectRAG, ids: list[int], reply: Callable[..., str]
) -> dict:
    with mock.patch.object(section_rag, "_json_reply", side_effect=reply):
        section_rag.ThreePartRun(run.pk, ids).run()
    run.refresh_from_db()
    return json.loads(run.summary_answer or "{}")


@pytest.mark.django_db
def test_a_decision_answers_in_three_parts(run, score) -> None:
    ids = decisions(run, 2)
    prompts: list[str] = []

    def reply(system: str, prompt: str, temperature: float) -> str:
        prompts.append(prompt)
        if system == section_rag.SUMMARY_SYSTEM:
            return '{"summary": "s", "key_elements": [], "law_articles": []}'
        return json.dumps(
            {
                REASONING: ["La Cour retient", "un mois."],
                section_rag.RULES: ["art. 266 CO : inventé"],
                section_rag.PASSAGES: [
                    "Le délai  est d'un mois.",
                    "Phrase inventée.",
                ],
            }
        )

    assert three_part_run(run, ids, reply)["summary"] == "s"
    assert (run.status, run.valid_answer_count) == ("completed", 2)
    row = run.documents.order_by("document_id").first()
    assert json.loads(row.answer) == {REASONING: "La Cour retient\nun mois."}
    # What the decision does not say is dropped.
    assert row.citation_context == {
        "Majeure": [],
        "Passages": ["Le délai est d'un mois."],
    }
    assert cited_passages(row) == ["Le délai est d'un mois.", ""]
    # Read whole, and scored on the whole of it.
    assert "Le délai est d'un mois." in prompts[0]
    assert score.await_args.args[2][0].startswith("Décision ")
    assert f"[{ids[0]}]:\nLa Cour retient" in prompts[-1]

    asked = len(prompts)
    three_part_run(run, ids, reply)
    assert len(prompts) == asked + 1  # the summary alone


def test_only_rules_of_the_decision_are_kept() -> None:
    text = "Selon l'art. 31B al. 1 LGL et l'art. 271a CO, le délai est de 30 jours."
    rules = [
        "art. 31B LGL : barème",
        "Art. 271A CO : congé",
        "art. 31C LGL : absent",
        "art. 271 CO : absent",
        "art. 3 CO : absent",
        "principe de la bonne foi",
        None,
    ]
    assert section_rag.cited_rules(rules, text) == rules[:2]
    assert section_rag.cited_rules("art. 31B LGL : barème", text) == rules[:1]


@pytest.mark.django_db
@pytest.mark.parametrize("bad", ["[ERROR]", "[]", TimeoutError()])
def test_a_three_part_run_with_a_failed_summary_is_incomplete(
    run, score, bad
) -> None:
    def reply(system: str, prompt: str, temperature: float) -> str:
        if system != section_rag.SUMMARY_SYSTEM:
            return json.dumps({REASONING: "Un mois."})
        if isinstance(bad, Exception):
            raise bad
        return str(bad)

    three_part_run(run, decisions(run), reply)
    assert run.status == "completed"
    assert run_is_incomplete(run) is True


@pytest.mark.django_db
def test_a_decision_that_fails_leaves_the_others(run, score) -> None:
    ids = [*decisions(run, 2), Document.objects.create(project=run.project).pk]
    calls = iter([TimeoutError(), json.dumps({REASONING: "Un mois."})])

    def reply(system: str, prompt: str, temperature: float) -> str:
        if system == section_rag.SUMMARY_SYSTEM:
            return '{"summary": "s"}'
        answer = next(calls)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert three_part_run(run, ids, reply)["incomplete"] is True
    assert run.valid_answer_count == 1
    assert run.documents.count() == 3
