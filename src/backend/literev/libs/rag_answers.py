"""Questions to a project's decisions (« Interroger »).

Each decision is read whole and answers the question in its own language,
with the sentences that say so; the answer is scored for its faithfulness to
the decision (Ragas); then one summary, and either how many decisions say yes
or no, or how many support each consideration. Several decisions are read at
once (``RAG_MAX_WORKERS``), and each answer is saved as it comes.

:class:`QuestionRun` is shared with the answers in three parts
(:mod:`literev.libs.section_rag`) of the Geneva chambers and the ATF.
"""

from __future__ import annotations

import asyncio
import json
import logging

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import (
    FIRST_COMPLETED,
    Future,
    ThreadPoolExecutor,
    wait,
)
from dataclasses import asdict, dataclass, field
from typing import Any, TypeVar, cast

from django.conf import settings
from pydantic import BaseModel

from literev.libs.file_cache import FileCache
from literev.libs.passages import closest_passages
from literev.libs.rag_classes import HactarGen, OpenAIChatGen
from literev.libs.rag_runs import ANSWER_ERROR, INCOMPLETE_KEY
from literev.libs.scoring import (
    get_faithfulness_score,
    sort_documents_by_es_score,
)
from literev.models import (
    Document,
    ProjectDocumentRAG,
    ProjectRAG,
    ProjectRAGStats,
)
from lr_preprocessing import detect_language
from lr_rag import (
    ClosedAnswerClassification,
    QuestionTypeClassification,
    RAGAnswer,
    SummaryGeneralAnswer,
    build_consideration_model,
    compute_document_cache_key,
    prepare_chunks,
    sanitize_text_replace,
)

logger = logging.getLogger(__name__)

# Named after the library that first wrote it: its vectors are still read.
CACHE_DIR = settings.LITEREV_CACHE_DIR / "rago"
ENGINE = "hactar" if settings.USE_HACTAR_LLM else "openai"
VECTOR_CACHE = FileCache(target_dir=CACHE_DIR / f"aug_{ENGINE}")
DOCUMENT_CACHE = FileCache(target_dir=CACHE_DIR / "documents")

# The Hactar models: one answers a decision's question, one does the rest.
HACTAR_ANSWER_MODEL = "mistral-small3.1:24b"
HACTAR_MODEL = "mistral-small3.1:latest"
HACTAR_PARAMS = {
    "top_p": 0.0,
    "frequency_penalty": 0.0,
    "presence_penalty": 0.0,
}
# A decision up to this long is read whole (about 80,000 tokens); of a longer
# one, the passages closest to the question. Hactar's window is smaller.
WHOLE_TEXT_CHARS = 300_000
LONG_TEXT_PASSAGES = 300
HACTAR_PASSAGES = 30

NO_ANSWER = "Réponse non disponible"
NO_SUMMARY = "Résumé non disponible"
# Answers that say a decision holds nothing on the question.
NOT_VALID_ANSWERS = (
    NO_ANSWER.lower(),
    "no content available",
    ANSWER_ERROR.lower(),
)
VERDICTS = ("oui", "non", "peut_etre", "mixte")

LANGUAGE_NAMES = {"fr": "French", "de": "German", "it": "Italian"}

ANSWER_SYSTEM = (
    "You are a factual legal assistant. "
    "Always answer in {language} based solely on the provided context. "
    "The context is a court decision: always say who states what. "
    "Attribute each point to the court (what it holds, finds or "
    "decides), to a party (what it alleges, argues or requests) or to "
    "the lower authority (the decision under appeal). Never present a "
    "party's argument or the decision under appeal as the court's "
    "finding. If the court leaves a question open or does not decide "
    "it, say so instead of answering it. "
    "If you are absolutely certain the context has no relevant information, "
    f'return exactly the string "{NO_ANSWER}".'
)
ANSWER_PROMPT = (
    'Question: "{query}"\n\n'
    "Context:\n{context}\n\n"
    "Please respond in JSON format with two fields:\n"
    "{{\n"
    '  "answer": "<your concise answer here>",\n'
    '  "highlight": "<up to 5 consecutive sentences from context>"\n'
    "}}\n\n"
    "Rules:\n"
    "- Do not infer or imagine details.\n"
    "- Do not include information that is not explicitly stated in the context.\n"
    "- The highlight must fully justify the answer.\n"
)
QUESTION_TYPE_PROMPT = (
    "You are a legal expert. Given the following query, classify it as either:\n"
    "- 'closed' if it requires a yes/no (polar) given answer\n"
    "- 'open' otherwise.\n\n"
    "Query:\n{context}"
)
SUMMARY_PROMPT = (
    "Based on ALL of the given answers extracted from the documents, "
    "write a concise and coherent summary as a single sentence, in {language}. "
    "Summarize only the legal perspectives that are directly mentioned or clearly supported by the answers. "
    "Do not invent or infer arguments that are not explicitly stated. "
    "Avoid vague or emotional expressions. Focus on legal arguments and facts. "
    f"If there is absolutely no relevant information, return exactly: `{NO_SUMMARY}`. "
    "Do NOT mention specific names or individual cases.\n\n"
    "{considerations}\n\n"
    "The original question is: `{{query}}`\n\n"
    "Given Answers:\n"
    "{{context}}"
)
CONSIDERATIONS_PROMPT = (
    "In `considerations`, list the distinct legal arguments or criteria the "
    "answers rely on, at most 6, the most frequent first, each one short "
    "sentence in {language} that an answer can support or not."
)
NO_CONSIDERATIONS_PROMPT = "Leave `considerations` an empty list."
VERDICT_PROMPT = (
    "You are a legal assistant. Classify the given answer to a closed-ended question "
    "into one of the following categories:\n\n"
    "- 'oui': Clear confirmation, either direct or indirect, including cases involving someone related to the subject.\n"
    "- 'non': Refusal, contradiction, or a clear absence of affirmation.\n"
    "- 'peut_etre': Ambiguous, conditional, or partial response.\n"
    "- 'mixte': Contradictory response or no clear stance.\n\n"
    "Respond ONLY with the exact label in French, in lowercase: "
    "'oui', 'non', 'peut_etre', or 'mixte'. No explanations or translations.\n\n"
    "Question: {query}\n"
    "Given Answer: {context}"
)
SUPPORT_PROMPT = (
    "You are a legal assistant reviewing a summarized legal answer.\n\n"
    "Based on the provided **excerpt** and the list of legal **considerations**, "
    "determine whether each consideration is **explicitly supported** in the excerpt.\n\n"
    "Do not make assumptions beyond the excerpt. Focus only on what is directly stated.\n\n"
    "{context}\n\n"
    "**Return Format:**\n"
    "argument_1: true\n"
    "argument_2: false\n"
    "... and so on."
)

Item = TypeVar("Item")
Result = TypeVar("Result")


@dataclass(slots=True)
class Answer:
    """What one decision answers.

    ``valid`` says it answers something, ``failed`` that a model call
    failed; ``score`` is its faithfulness, ``None`` when not measured.
    """

    text: str
    citation: str = ""
    context: list[str] | dict[str, list[str]] = field(default_factory=list)
    score: float | None = None
    valid: bool = False
    failed: bool = False


def is_valid_answer(answer: str) -> bool:
    """Whether an answer says something (not a placeholder or an error)."""
    lowered = (answer or "").strip().lower()
    return bool(lowered) and not lowered.startswith(NOT_VALID_ANSWERS)


def answer_cache_key(
    query: str, document_id: int, layout: str = "whole"
) -> str:
    """The cache key of a decision's answer: the question, the decision, the
    answer's layout and the model, whose answers another does not reuse."""
    model = (
        f"hactar:{HACTAR_ANSWER_MODEL}"
        if settings.USE_HACTAR_LLM
        else str(settings.CHAT_MODEL)
    )
    return compute_document_cache_key(query, document_id, f"{model}:{layout}")


def language_of(text: str) -> str:
    """The name of a text's language, French when it is none of the three."""
    return LANGUAGE_NAMES[detect_language(text[:2000]) or "fr"]


def generator(
    prompt: str,
    output: type[BaseModel],
    *,
    system: str = "",
    max_length: int = 2048,
    hactar_model: str = HACTAR_MODEL,
) -> HactarGen | OpenAIChatGen:
    """The model that fills ``output`` from ``prompt``: ``CHAT_MODEL``, or
    Hactar's when ``USE_HACTAR_LLM`` is set."""
    if settings.USE_HACTAR_LLM:
        return HactarGen(
            api_key=settings.HACTAR_API_KEY,
            model_name=hactar_model,
            system_message=system,
            prompt_template=prompt,
            output_max_length=max_length,
            api_params=HACTAR_PARAMS,
            structured_output=output,
        )
    return OpenAIChatGen(
        api_key=settings.OPENAI_API_KEY,
        model_name=settings.CHAT_MODEL,
        system_message=system,
        prompt_template=prompt,
        output_max_length=max_length,
        structured_output=output,
    )


def at_once(
    function: Callable[[Item], Result], items: Iterable[Item]
) -> list[Result]:
    """``function`` over ``items``, ``RAG_MAX_WORKERS`` at once, in order."""
    with ThreadPoolExecutor(settings.RAG_MAX_WORKERS) as pool:
        return list(pool.map(function, items))


def faithfulness(
    query: str, answer: str, context: Sequence[str]
) -> float | None:
    """How far ``answer`` is backed by ``context``, 0 to 1; ``None`` when it
    could not be measured (an answer stays without its score)."""
    try:
        return float(
            asyncio.run(get_faithfulness_score(query, answer, list(context)))
        )
    except Exception as error:
        logger.warning("Scoring failed (%s).", type(error).__name__)
        return None


def read_decision(query: str, text: str) -> list[str]:
    """What the model reads of a decision: all of it, or of a text too long
    for it, the passages closest to the question."""
    if settings.USE_HACTAR_LLM:
        count = HACTAR_PASSAGES
    elif len(text) > WHOLE_TEXT_CHARS:
        count = LONG_TEXT_PASSAGES
    else:
        return [text]
    return closest_passages(
        query, prepare_chunks(text), count=count, cache=VECTOR_CACHE
    )


def cached_answer(key: str, ask: Callable[[], Answer]) -> Answer:
    """The answer kept under ``key``, else what ``ask`` replies: kept unless
    a model call failed, the scoring's included."""
    kept = DOCUMENT_CACHE.load(key)
    if kept is not None:
        return Answer(**kept)
    answer = ask()
    if not answer.failed and not (answer.valid and answer.score is None):
        DOCUMENT_CACHE.save(key, asdict(answer))
    return answer


def answer_decision(query: str, document: Document) -> Answer:
    """One decision's answer and its score. Reads no database: it runs in a
    thread."""
    text = (document.raw_document_text or "").strip()
    if not text:
        return Answer(NO_ANSWER)

    def ask() -> Answer:
        try:
            context = read_decision(query, text)
            reply = cast(
                RAGAnswer,
                generator(
                    ANSWER_PROMPT,
                    RAGAnswer,
                    system=ANSWER_SYSTEM.format(language=language_of(text)),
                    max_length=16384,
                    hactar_model=HACTAR_ANSWER_MODEL,
                ).generate(query, context),
            )
        except Exception as error:
            logger.warning(
                "Answering doc %s failed (%s).",
                document.pk,
                type(error).__name__,
            )
            return Answer(ANSWER_ERROR, failed=True)
        answer = Answer(
            sanitize_text_replace(reply.answer.strip()) or NO_ANSWER,
            citation=sanitize_text_replace(reply.highlight.strip()),
        )
        answer.valid = is_valid_answer(answer.text)
        if answer.valid:
            answer.score = faithfulness(query, answer.text, context)
        return answer

    return cached_answer(answer_cache_key(query, document.pk), ask)


def is_closed_question(query: str) -> bool:
    """Whether a question is answered by yes or no; open when unknown."""
    try:
        reply = generator(
            QUESTION_TYPE_PROMPT, QuestionTypeClassification, max_length=64
        ).generate(query="", context=[query])
    except Exception as error:
        logger.warning("Question type unknown (%s).", type(error).__name__)
        return False
    return cast(QuestionTypeClassification, reply).question_type == "closed"


def summarise(
    query: str, answers: list[str], considerations: bool
) -> dict[str, Any]:
    """The answers in one sentence, in the question's language whatever the
    decisions', with their main arguments when ``considerations``; marked incomplete when the model fails."""
    language = language_of(query)
    prompt = SUMMARY_PROMPT.format(
        language=language,
        considerations=(
            CONSIDERATIONS_PROMPT.format(language=language)
            if considerations
            else NO_CONSIDERATIONS_PROMPT
        ),
    )
    try:
        reply = cast(
            SummaryGeneralAnswer,
            generator(prompt, SummaryGeneralAnswer).generate(query, answers),
        )
    except Exception as error:
        logger.error("Failed to summarise (%s).", type(error).__name__)
        return {
            "summary": NO_SUMMARY,
            "considerations": [],
            INCOMPLETE_KEY: True,
        }
    listed = [item.strip() for item in reply.considerations if item.strip()]
    return {
        "summary": reply.summary.strip(),
        "considerations": (
            list(dict.fromkeys(listed)) if considerations else []
        ),
    }


def verdict_counts(query: str, answers: list[str]) -> dict[str, Any]:
    """How many answers say yes, no, perhaps, or both."""

    def verdict(answer: str) -> str:
        try:
            reply = generator(
                VERDICT_PROMPT, ClosedAnswerClassification, max_length=256
            ).generate(query, [answer])
        except Exception as error:
            logger.error("No verdict (%s).", type(error).__name__)
            return "error"
        return cast(ClosedAnswerClassification, reply).category

    found = Counter(at_once(verdict, answers))
    total = len(answers)
    return {
        "counts": {name: found[name] for name in VERDICTS},
        "percentages": {
            name: round(100 * found[name] / total, 2) for name in VERDICTS
        },
        "total": total,
    }


def supported_considerations(
    query: str, rows: list[ProjectDocumentRAG], considerations: list[str]
) -> list[dict[str, Any]]:
    """Each consideration with how many of the answers support it, and the
    citations of up to three of their decisions (under ``procedure_types``,
    the key of the stored runs)."""
    if not considerations:
        return []
    listed = "\n".join(
        f"* argument_{number}: {text}"
        for number, text in enumerate(considerations, start=1)
    )
    output = build_consideration_model(len(considerations))

    def support(answer: str) -> list[bool]:
        try:
            reply = generator(
                SUPPORT_PROMPT, output, max_length=1024
            ).generate(
                query, [f"Excerpt:\n{answer}\n\nConsiderations:\n{listed}"]
            )
        except Exception as error:
            logger.warning("No evaluation (%s).", type(error).__name__)
            return [False] * len(considerations)
        return [
            bool(getattr(reply, f"argument_{number}"))
            for number in range(1, len(considerations) + 1)
        ]

    supports = at_once(support, [row.answer for row in rows])
    tagged = []
    for index, text in enumerate(considerations):
        backing = [row for row, s in zip(rows, supports) if s[index]]
        names = [
            row.document.decision_type or row.document.record_key or ""
            for row in backing
        ]
        named = list(dict.fromkeys(filter(None, names)))[:3]
        tagged.append(
            {
                "text": text,
                "procedure_types": named,
                "tagged": f"{text} ({', '.join(named)})" if named else text,
                "frequency": len(backing),
                "percent": round(100 * len(backing) / len(rows), 1),
            }
        )
    return tagged


class QuestionRun:
    """One question asked to some of a project's decisions.

    Every write is an update of the run's row: a run deleted meanwhile
    raises and stops, it is never written again.
    """

    def __init__(self, project_rag_id: int, documents_ids: list[int]) -> None:
        self.project_rag = ProjectRAG.objects.get(id=project_rag_id)
        self.documents_ids = documents_ids
        self.query: str = self.project_rag.query
        # A model call failed: the run is marked, never reused.
        self.incomplete = False
        self.save(status="in-progress")

    def save(self, **fields: Any) -> None:
        """Write ``fields`` of the run."""
        for name, value in fields.items():
            setattr(self.project_rag, name, value)
        self.project_rag.save(force_update=True, update_fields=list(fields))

    def finish(self, summary: dict[str, Any]) -> None:
        """Store the summary; the run is complete."""
        if self.incomplete:
            summary = {**summary, INCOMPLETE_KEY: True}
        self.save(summary_answer=json.dumps(summary), status="completed")

    def documents(self, best_first: bool) -> list[Document]:
        """The decisions asked, the best match of the project's search first
        when only some of them have to answer."""
        documents = list(
            Document.objects.filter(id__in=self.documents_ids).order_by("id")
        )
        if not best_first:
            return documents
        return sort_documents_by_es_score(self.project_rag.project, documents)

    def ask(
        self,
        documents: list[Document],
        worker: Callable[[Document], Answer],
        wanted: int | None = None,
    ) -> list[ProjectDocumentRAG]:
        """Ask several decisions at once and save each answer as it comes.

        Parameters
        ----------
        documents
            The decisions, in the order they are asked.
        worker
            Answers for one decision, without the database.
        wanted
            Stop once this many decisions have a valid answer; all of them
            are asked when ``None``.

        Returns
        -------
        list[ProjectDocumentRAG]
            The valid answers, in the order of ``documents``.
        """
        self.save(
            status="questioning_documents",
            num_documents=wanted or len(documents),
        )
        valid: list[tuple[int, ProjectDocumentRAG]] = []
        queue = iter(enumerate(documents))
        running: dict[Future[Answer], tuple[int, Document]] = {}
        asked = 0
        with ThreadPoolExecutor(settings.RAG_MAX_WORKERS) as pool:
            while True:
                # Never more at once than answers still wanted.
                room = settings.RAG_MAX_WORKERS
                if wanted is not None:
                    room = min(room, wanted - len(valid))
                while len(running) < room:
                    item = next(queue, None)
                    if item is None:
                        break
                    running[pool.submit(worker, item[1])] = item
                    asked += 1
                if not running:
                    break
                for future in wait(running, return_when=FIRST_COMPLETED).done:
                    position, document = running.pop(future)
                    answer = future.result()
                    row = ProjectDocumentRAG.objects.create(
                        project_rag=self.project_rag,
                        document=document,
                        answer=answer.text,
                        citation=answer.citation,
                        citation_context=answer.context,
                        confidence_score=answer.score,
                    )
                    self.incomplete |= answer.failed
                    if answer.valid:
                        valid.append((position, row))
        self.save(
            num_documents=max(asked, wanted or 0),
            # An answer the decision does not back at all is not counted.
            valid_answer_count=sum(
                row.confidence_score != 0 for _, row in valid
            ),
        )
        return [row for _, row in sorted(valid, key=lambda item: item[0])]


class WholeDecisionRun(QuestionRun):
    """The question to decisions read whole, of any source."""

    def run(self, max_answers: int | None = None) -> None:
        """Ask, summarise and count; at most ``max_answers`` answers, of the
        best decisions, when given."""
        query = self.query
        with ThreadPoolExecutor(1) as pool:
            closed_question = pool.submit(is_closed_question, query)
            rows = self.ask(
                self.documents(best_first=max_answers is not None),
                lambda document: answer_decision(query, document),
                max_answers,
            )
            closed = closed_question.result()
        if not rows:
            self.finish({"summary": NO_SUMMARY, "considerations": []})
            return
        answers = [row.answer for row in rows]
        self.save(status="generating_summary")
        stats: dict[str, Any] = {}
        if closed:
            with ThreadPoolExecutor(1) as pool:
                counts = pool.submit(verdict_counts, query, answers)
                summary = summarise(query, answers, considerations=False)
                stats = counts.result()
        else:
            summary = summarise(query, answers, considerations=True)
            self.save(status="generating_statistics")
            summary["considerations"] = supported_considerations(
                query, rows, summary["considerations"]
            )
        if stats:
            ProjectRAGStats.objects.update_or_create(
                project_rag=self.project_rag,
                defaults={
                    "classification_stats": stats,
                    "user": self.project_rag.project.user,
                },
            )
        self.finish(summary)
