"""Run one legal research job: the body of the ``run_legal_research`` task.

``execute_research`` moves a ``LegalResearch`` row from ``pending`` to
``running``, builds the engine's ports (Elasticsearch case law, Fedlex
statutes, the configured LLM) and options from the stored request, runs
``lr_research.run_research`` and stores the memo, or a readable error.

Robustness rules:

- Every row write is a filtered ``UPDATE`` (never ``save()``), so a row the
  user deleted mid-run is never re-created; a progress write that finds the
  row gone raises :class:`ResearchCancelled`, which stops the engine.
- Any exception ends in ``failed`` with a readable message; the traceback
  goes to the log (and Sentry).
- A job whose worker died never reaches this code again; the read side
  (``service.expire_stale_research``) marks such rows failed.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time

from typing import Any, Callable, Iterator

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import connection
from django.utils import timezone

from literev.libs.research.case_law import (
    CaseLawUnavailable,
    ElasticsearchCaseLawSearch,
)
from literev.libs.research.es_client import elasticsearch_client
from literev.libs.research.llm import (
    LLMConfigurationError,
    LLMServiceError,
    build_research_llm,
)
from literev.libs.research.statutes import build_statute_port
from literev.libs.sources import source_info
from literev.models import LegalResearch

logger = logging.getLogger(__name__)

DEFAULT_LANGUAGES: tuple[str, ...] = ("fr", "de", "it")
PROGRESS_WRITE_INTERVAL_S = 1.0
MAX_PARENT_CONTEXT_CHARS = 4000
STAGE_MAX_CHARS = 32
MESSAGE_MAX_CHARS = 500
TITLE_MAX_CHARS = 255

UNEXPECTED_ERROR = (
    "The research failed because of an unexpected error. Try again; if it "
    "keeps failing, contact the administrator."
)
SEARCH_UNAVAILABLE_ERROR = (
    "The case-law search service (Elasticsearch) is unavailable. Try again "
    "later."
)
ENGINE_MISSING_ERROR = (
    "The research engine (lr_research) is not installed on the worker."
)
INVALID_MEMO_ERROR = "The research engine returned no memo."

_CITATION_MARKER = re.compile(r"\s*\[[LS]\d+(?:\s*[,;]\s*[LS]\d+)*\]")
_WHITESPACE = re.compile(r"\s+")


class ResearchCancelled(Exception):
    """The research row disappeared or left ``running`` during the job."""


class ProgressRecorder:
    """Thread-safe ``on_progress`` callback that persists engine progress.

    Writes are throttled to one per ``interval_s`` except on a stage change.
    Progress never moves backwards. Writes made from the engine's worker
    threads close that thread's database connection afterwards, so a thread
    pool does not leak connections.

    Parameters
    ----------
    research_id
        Primary key of the running ``LegalResearch`` row.
    interval_s
        Minimum delay between two writes within one stage.
    clock
        Monotonic clock, injectable for tests.
    """

    def __init__(
        self,
        research_id: int,
        *,
        interval_s: float = PROGRESS_WRITE_INTERVAL_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._research_id = research_id
        self._interval = interval_s
        self._clock = clock
        self._lock = threading.Lock()
        self._owner = threading.get_ident()
        self._last_write: float | None = None
        self.stage = "planning"
        self.progress = 0
        self.message = ""

    def __call__(self, stage: str, percent: int, message: str) -> None:
        """Record one progress report from the engine.

        Raises
        ------
        ResearchCancelled
            When the row was deleted or is no longer running.
        """
        with self._lock:
            stage = (str(stage or "") or self.stage)[:STAGE_MAX_CHARS]
            stage_changed = stage != self.stage
            try:
                value = int(percent)
            except (TypeError, ValueError):
                value = self.progress
            self.progress = max(self.progress, min(100, max(0, value)))
            self.stage = stage
            self.message = str(message or "")[:MESSAGE_MAX_CHARS]
            now = self._clock()
            if (
                not stage_changed
                and self._last_write is not None
                and now - self._last_write < self._interval
            ):
                return
            self._last_write = now
            self._write()

    def _write(self) -> None:
        try:
            updated = LegalResearch.objects.filter(
                pk=self._research_id, status=LegalResearch.STATUS_RUNNING
            ).update(
                stage=self.stage,
                progress=self.progress,
                message=self.message,
                updated_at=timezone.now(),
            )
        finally:
            if threading.get_ident() != self._owner:
                connection.close()
        if not updated:
            raise ResearchCancelled(
                f"Legal research {self._research_id} is no longer running."
            )


def _clean(text: str) -> str:
    return _WHITESPACE.sub(" ", text or "").strip()


def parent_context(parent: LegalResearch | None) -> str:
    """Context handed to the engine for a follow-up question.

    The parent's question and the short answer of its memo. Citation markers
    (``[L1]``, ``[S2]``) are removed: they point to the parent's sources, not
    to the ones the follow-up will retrieve.
    """
    if parent is None:
        return ""
    lines = [f"Previous question: {_clean(parent.question)}"]
    memo = parent.result if isinstance(parent.result, dict) else {}
    short_answer = memo.get("short_answer")
    if isinstance(short_answer, str) and short_answer.strip():
        summary = _clean(_CITATION_MARKER.sub("", short_answer))
        lines.append(f"Previous answer (summary): {summary}")
    return "\n".join(lines)[:MAX_PARENT_CONTEXT_CHARS]


def engine_options(research: LegalResearch) -> dict[str, Any]:
    """Keyword arguments of ``lr_research.ResearchOptions`` for a research.

    The stored ``options`` hold the user's ``sources`` and ``languages``
    (empty meaning "all"). Sources that are no longer registered are dropped.
    International case law is included when all sources are searched or when
    the selection contains an international source.
    """
    stored = research.options if isinstance(research.options, dict) else {}
    requested = [str(key) for key in stored.get("sources") or []]
    sources = tuple(key for key in requested if source_info(key) is not None)
    if requested and not sources:
        logger.warning(
            "Legal research %s: none of its sources %s is registered any "
            "more; searching every source.",
            research.pk,
            requested,
        )
    languages = (
        tuple(str(code) for code in stored.get("languages") or ())
        or DEFAULT_LANGUAGES
    )
    include_international = not sources or any(
        info is not None and info.level == "international"
        for info in (source_info(key) for key in sources)
    )
    return {
        "sources": sources or None,
        "languages": languages,
        "include_international": include_international,
        "max_decisions": int(settings.RESEARCH_MAX_DECISIONS),
        "max_workers": int(settings.RESEARCH_MAX_WORKERS),
        "parent_context": parent_context(research.parent),
    }


def run_engine(
    research: LegalResearch, on_progress: Callable[[str, int, str], None]
) -> Any:
    """Build the ports and options and run ``lr_research.run_research``."""
    from lr_research import ResearchOptions, ResearchPorts, run_research

    client = elasticsearch_client()
    ports = ResearchPorts(
        case_law=ElasticsearchCaseLawSearch(client),
        statutes=build_statute_port(client),
        llm=build_research_llm(),
    )
    options = ResearchOptions(**engine_options(research))
    return run_research(
        research.question, ports, options=options, on_progress=on_progress
    )


def _exception_chain(exc: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def _research_error_type() -> type[BaseException] | None:
    try:
        from lr_research import ResearchError
    except ImportError:
        return None
    return ResearchError


def _is_search_error(exc: BaseException) -> bool:
    if isinstance(exc, CaseLawUnavailable):
        return True
    try:
        from elasticsearch import ApiError, TransportError
    except ImportError:  # pragma: no cover - elasticsearch is a dependency
        return False
    return isinstance(exc, (ApiError, TransportError))


def describe_failure(exc: BaseException) -> str:
    """A message for the user explaining why a research failed.

    The engine's own ``ResearchError`` message is kept; other known causes
    (time limit, LLM, Elasticsearch, missing engine) get a fixed explanation,
    anything else a generic one. Details go to the log, not to the user.
    """
    chain = list(_exception_chain(exc))
    if any(isinstance(item, SoftTimeLimitExceeded) for item in chain):
        minutes = max(1, round(int(settings.RESEARCH_TIME_LIMIT_S) / 60))
        return (
            f"The research took longer than {minutes} minutes and was "
            "stopped. Try a narrower question or fewer sources."
        )
    research_error = _research_error_type()
    if research_error is not None and isinstance(exc, research_error):
        message = str(exc).strip()
        if message:
            return message
    for item in chain:
        if isinstance(item, (LLMConfigurationError, LLMServiceError)):
            return str(item)
        if _is_search_error(item):
            return SEARCH_UNAVAILABLE_ERROR
        if (
            isinstance(item, ModuleNotFoundError)
            and (item.name or "").split(".")[0] == "lr_research"
        ):
            return ENGINE_MISSING_ERROR
    return UNEXPECTED_ERROR


def mark_failed(research_id: int, *, stage: str, error: str) -> None:
    """Store a failure (unless the research already completed)."""
    LegalResearch.objects.filter(pk=research_id).exclude(
        status=LegalResearch.STATUS_COMPLETED
    ).update(
        status=LegalResearch.STATUS_FAILED,
        stage=stage[:STAGE_MAX_CHARS],
        message="",
        error=error,
        updated_at=timezone.now(),
    )


def store_memo(research_id: int, memo: Any, *, fallback_title: str) -> bool:
    """Store a finished memo and its title; ``False`` if nothing was stored.

    The memo is round-tripped through JSON (non-JSON values such as dates
    become strings) so the write cannot fail on serialisation.
    """
    if not isinstance(memo, dict):
        mark_failed(research_id, stage="writing", error=INVALID_MEMO_ERROR)
        return False
    payload = json.loads(json.dumps(memo, default=str))
    title = payload.get("title")
    title = _clean(title) if isinstance(title, str) else ""
    updated = LegalResearch.objects.filter(
        pk=research_id, status=LegalResearch.STATUS_RUNNING
    ).update(
        status=LegalResearch.STATUS_COMPLETED,
        stage="done",
        progress=100,
        message="",
        error="",
        result=payload,
        title=(title or fallback_title)[:TITLE_MAX_CHARS],
        updated_at=timezone.now(),
    )
    if not updated:
        logger.info(
            "Legal research %s finished after it was deleted or expired; "
            "the memo was discarded.",
            research_id,
        )
    return bool(updated)


def execute_research(research_id: int) -> None:
    """Run a pending research job to completion or failure.

    Does nothing when the row no longer exists or is not ``pending`` (it was
    deleted, expired, or a duplicate delivery already started it).
    """
    started = LegalResearch.objects.filter(
        pk=research_id, status=LegalResearch.STATUS_PENDING
    ).update(
        status=LegalResearch.STATUS_RUNNING,
        stage="planning",
        progress=0,
        message="",
        error="",
        updated_at=timezone.now(),
    )
    if not started:
        logger.info(
            "Legal research %s is not pending any more; nothing to run.",
            research_id,
        )
        return
    research = (
        LegalResearch.objects.select_related("parent")
        .filter(pk=research_id)
        .first()
    )
    if research is None:
        return

    recorder = ProgressRecorder(research_id)
    try:
        memo = run_engine(research, recorder)
    except Exception as exc:
        if any(
            isinstance(e, ResearchCancelled) for e in _exception_chain(exc)
        ):
            logger.info(
                "Legal research %s was deleted while running; stopped.",
                research_id,
            )
            return
        stage = getattr(exc, "stage", None)
        stage = stage if isinstance(stage, str) and stage else recorder.stage
        logger.exception(
            "Legal research %s failed during %s.", research_id, stage
        )
        mark_failed(research_id, stage=stage, error=describe_failure(exc))
        return
    store_memo(research_id, memo, fallback_title=research.title)
