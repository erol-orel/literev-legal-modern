"""Run one legal research job: the body of the ``run_legal_research`` task.

``execute_research`` moves a ``LegalResearch`` row from ``pending`` to
``running``, builds the engine's ports (Elasticsearch case law, Fedlex
statutes, the configured LLM) and options from the stored request, runs
``lr_research.run_research`` and stores the memo, or a readable error.

Robustness rules:

- Every row write is a filtered ``UPDATE`` (never ``save()``), so a row the
  user deleted mid-run is never re-created; a progress write that finds the
  row gone raises :class:`ResearchCancelled`, which stops the engine.
- The engine's partial results (``on_snapshot``) go to ``preview`` through
  the same throttled writes as the progress (a snapshot held back by the
  throttle is written when the interval ends); ``preview`` is cleared when
  the memo is stored or the research fails. Storing the preview is best
  effort: when it fails, the progress is written without it and the job
  goes on.
- Everything written to the row is cleaned first (``text_cleaning``): no NUL,
  lone surrogate or non-finite number can make PostgreSQL reject the memo.
- Any exception, including a failure to store the memo, ends in ``failed``
  with a fixed, readable message; raw details go to the log (and Sentry).
- The job enforces ``RESEARCH_TIME_LIMIT_S`` itself, at every progress
  report (:class:`ResearchTimedOut`): Celery's time limits only work on a
  prefork worker, and the deployment runs the threads pool.
- A job whose worker died never reaches this code again; the read side
  (``service.expire_stale_research``) marks such rows failed.
"""

from __future__ import annotations

import logging
import re
import threading
import time

from typing import Any, Callable, Iterator, Protocol

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import DatabaseError, connection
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
from literev.libs.research.service import research_facts
from literev.libs.research.similar import build_similar_port
from literev.libs.research.statutes import build_statute_port
from literev.libs.search import available_index_names
from literev.libs.sources import SOURCES, source_info
from literev.libs.text_cleaning import clean_json, clean_text
from literev.models import LegalResearch

logger = logging.getLogger(__name__)

DEFAULT_LANGUAGES: tuple[str, ...] = ("fr", "de", "it")
PROGRESS_WRITE_INTERVAL_S = 1.0
MAX_PARENT_CONTEXT_CHARS = 4000
# The stages of docs/legal-research.md; nothing else is ever stored.
STAGES: tuple[str, ...] = (
    "planning",
    "statutes",
    "case_law",
    "reading",
    "writing",
    "verifying",
    "done",
)
MESSAGE_MAX_CHARS = 500
TITLE_MAX_CHARS = 255
ERROR_MAX_CHARS = 1000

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
STORE_ERROR = (
    "The memo could not be saved. Run the research again; if it keeps "
    "failing, contact the administrator."
)

# A Markdown link, and any bracket holding a memo citation id (L1, S2):
# ``[S1]``, ``[S1, S2]``, ``[S1-S3]``, ``[S2, consid. 3]``, ``[voir L4]``.
_MARKDOWN_LINK = re.compile(r"(\s*)\[([^\[\]]*)\]\([^()\s]*\)")
_CITATION_ID = re.compile(r"\b[LS]\d+\b")
_CITATION_BRACKET = re.compile(r"\s*\[[^\[\]]*\b[LS]\d+\b[^\[\]]*\]")
_WHITESPACE = re.compile(r"\s+")


def valid_stage(stage: Any, fallback: str) -> str:
    """``stage`` if it is one of the contract's stages, else ``fallback``."""
    return stage if isinstance(stage, str) and stage in STAGES else fallback


class ResearchCancelled(Exception):
    """The research row disappeared or left ``running`` during the job."""


class ResearchTimedOut(Exception):
    """The job ran past ``RESEARCH_TIME_LIMIT_S`` (checked by the job itself).

    Celery's ``soft_time_limit`` only works on a prefork worker; the threads
    pool the deployment uses ignores it, so the job enforces its own
    wall-clock deadline at every progress report.
    """


class Cancellable(Protocol):
    """A scheduled call that can be called off."""

    def cancel(self) -> None: ...


def start_timer(delay_s: float, action: Callable[[], None]) -> Cancellable:
    """Run ``action`` in a daemon thread after ``delay_s`` seconds."""
    timer = threading.Timer(delay_s, action)
    timer.daemon = True
    timer.start()
    return timer


class ProgressRecorder:
    """Thread-safe engine callbacks that persist progress and partial results.

    The recorder is the ``on_progress`` callback; :meth:`snapshot` is the
    ``on_snapshot`` one. Writes are throttled to one per ``interval_s``
    except on a stage change; a snapshot that arrives within the interval is
    kept and written when the interval ends (or with an earlier write), so
    the latest one is never lost nor held back for long. Progress never
    moves backwards; a stage outside :data:`STAGES` keeps the last valid one.
    Every report first checks the job's wall-clock deadline. Writes made from
    another thread than the job's (the engine's workers, the delayed
    snapshot) close that thread's database connection afterwards, so a
    thread pool does not leak connections. :meth:`close` calls off a delayed
    write once the engine has returned.

    Parameters
    ----------
    research_id
        Primary key of the running ``LegalResearch`` row.
    interval_s
        Minimum delay between two writes within one stage.
    deadline_s
        Seconds the job may run, from now; ``None`` for no deadline.
    clock
        Monotonic clock, injectable for tests.
    schedule
        ``schedule(delay_s, action)`` runs ``action`` later, from another
        thread; injectable for tests.
    """

    def __init__(
        self,
        research_id: int,
        *,
        interval_s: float = PROGRESS_WRITE_INTERVAL_S,
        deadline_s: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        schedule: Callable[
            [float, Callable[[], None]], Cancellable
        ] = start_timer,
    ) -> None:
        self._research_id = research_id
        self._interval = interval_s
        self._clock = clock
        self._schedule = schedule
        self._deadline = clock() + deadline_s if deadline_s else None
        self._lock = threading.Lock()
        self._owner = threading.get_ident()
        self._last_write: float | None = None
        self._preview: Any = None
        self._preview_pending = False
        self._flush_timer: Cancellable | None = None
        self._closed = False
        self.stage = "planning"
        self.progress = 0
        self.message = ""

    def __call__(self, stage: str, percent: int, message: str) -> None:
        """Record one progress report from the engine.

        Raises
        ------
        ResearchCancelled
            When the row was deleted or is no longer running.
        ResearchTimedOut
            When the job is past its deadline.
        """
        self._check_deadline()
        with self._lock:
            stage = valid_stage(stage, self.stage)
            stage_changed = stage != self.stage
            try:
                value = int(percent)
            except (TypeError, ValueError):
                value = self.progress
            self.progress = max(self.progress, min(100, max(0, value)))
            self.stage = stage
            self.message = clean_text(str(message or ""))[:MESSAGE_MAX_CHARS]
            self._write_unless_throttled(force=stage_changed)

    def snapshot(self, preview: Any) -> None:
        """Record the engine's latest partial results (``preview``).

        Each snapshot holds the whole preview so far, so only the latest
        one matters; it is cleaned like the memo before it is stored.

        Raises
        ------
        ResearchCancelled
            When the row was deleted or is no longer running.
        ResearchTimedOut
            When the job is past its deadline.
        """
        self._check_deadline()
        with self._lock:
            self._preview = preview if isinstance(preview, dict) else None
            self._preview_pending = True
            if not self._write_unless_throttled(force=False):
                self._schedule_flush()

    def close(self) -> None:
        """Call off the delayed write: the engine has returned."""
        with self._lock:
            self._closed = True
            if self._flush_timer is not None:
                self._flush_timer.cancel()
                self._flush_timer = None

    def _check_deadline(self) -> None:
        if self._deadline is not None and self._clock() > self._deadline:
            raise ResearchTimedOut(
                f"Legal research {self._research_id} exceeded its time limit."
            )

    def _write_unless_throttled(self, *, force: bool) -> bool:
        """Write now unless throttled; whether it wrote."""
        now = self._clock()
        if (
            not force
            and self._last_write is not None
            and now - self._last_write < self._interval
        ):
            return False
        self._last_write = now
        self._write()
        return True

    def _schedule_flush(self) -> None:
        if self._flush_timer is not None or self._closed:
            return
        elapsed = self._clock() - (self._last_write or 0.0)
        self._flush_timer = self._schedule(
            max(0.0, self._interval - elapsed), self._flush
        )

    def _flush(self) -> None:
        """The delayed write of a snapshot the throttle held back."""
        with self._lock:
            self._flush_timer = None
            if self._closed or not self._preview_pending:
                return
            self._last_write = self._clock()
            try:
                self._write()
            except ResearchCancelled:
                # The engine stops at its next report.
                return
            except Exception:
                logger.exception(
                    "Legal research %s: the delayed progress write failed.",
                    self._research_id,
                )

    def _write(self) -> None:
        fields: dict[str, Any] = {
            "stage": self.stage,
            "progress": self.progress,
            "message": self.message,
            "updated_at": timezone.now(),
        }
        if self._preview_pending:
            self._preview_pending = False
            try:
                self._update({**fields, "preview": clean_json(self._preview)})
                return
            except DatabaseError:
                # The preview is a convenience: the progress and the memo
                # are what the job must store.
                logger.warning(
                    "Legal research %s: the partial results could not be "
                    "stored; the research goes on without them.",
                    self._research_id,
                    exc_info=True,
                )
        self._update(fields)

    def _update(self, fields: dict[str, Any]) -> None:
        try:
            updated = LegalResearch.objects.filter(
                pk=self._research_id, status=LegalResearch.STATUS_RUNNING
            ).update(**fields)
        finally:
            if threading.get_ident() != self._owner:
                connection.close()
        if not updated:
            raise ResearchCancelled(
                f"Legal research {self._research_id} is no longer running."
            )


def _clean(text: str) -> str:
    return _WHITESPACE.sub(" ", clean_text(text or "")).strip()


def strip_citations(text: str) -> str:
    """Remove memo citation markers and Markdown links from ``text``.

    Links whose text cites a memo id are dropped, other links keep their
    text; every bracket holding an ``L…`` / ``S…`` id is removed.
    """
    text = _MARKDOWN_LINK.sub(
        lambda match: (
            ""
            if _CITATION_ID.search(match.group(2))
            else match.group(1) + match.group(2)
        ),
        text,
    )
    return _clean(_CITATION_BRACKET.sub("", text))


def parent_context(parent: LegalResearch | None) -> str:
    """Context handed to the engine for a follow-up question.

    The parent's question and the short answer of its memo, without its
    citation markers: they point to the parent's sources, not to the ones
    the follow-up will retrieve.
    """
    if parent is None:
        return ""
    lines = [f"Previous question: {_clean(parent.question)}"]
    memo = parent.result if isinstance(parent.result, dict) else {}
    short_answer = memo.get("short_answer")
    if isinstance(short_answer, str) and short_answer.strip():
        lines.append(
            f"Previous answer (summary): {strip_citations(short_answer)}"
        )
    return "\n".join(lines)[:MAX_PARENT_CONTEXT_CHARS]


def deployed_sources(keys: tuple[str, ...]) -> tuple[str, ...]:
    """The ``keys`` whose index (or alias) exists in Elasticsearch.

    All of them when Elasticsearch cannot be asked (fail-open, like the
    search form): the case-law search skips missing indexes anyway.
    """
    existing = available_index_names()
    if existing is None:
        return keys
    return tuple(key for key in keys if key in existing)


def _picks(stored: Any) -> tuple[tuple[str, str, str], ...]:
    """Stored decisions as the engine takes them: source, record key and
    citation."""
    return tuple(
        (str(d["source"]), str(d["record_key"]), str(d.get("citation", "")))
        for d in stored or ()
        if isinstance(d, dict) and d.get("source") and d.get("record_key")
    )


def engine_options(research: LegalResearch) -> dict[str, Any]:
    """Keyword arguments of ``lr_research.ResearchOptions`` for a research.

    The stored ``options`` hold the user's ``sources`` and ``languages``
    (empty meaning "all"). ``sources`` is always the explicit list of keys
    to search, every deployed source when the user did not choose, so the
    engine can report the sources that returned nothing. Sources that are no
    longer registered, or whose index does not exist in this deployment,
    are dropped: they were not searched, so the memo must not list them as
    searched without results. International case law is included when the
    list contains an international source. The search after reading reads
    up to ``RESEARCH_AFTER_READING_READS`` decisions and is skipped near
    the job's ``RESEARCH_TIME_LIMIT_S``.
    """
    stored = research.options if isinstance(research.options, dict) else {}
    requested = [str(key) for key in stored.get("sources") or []]
    sources = deployed_sources(
        tuple(key for key in requested if source_info(key) is not None)
    )
    if requested and not sources:
        logger.warning(
            "Legal research %s: none of its sources %s is registered and "
            "deployed; searching every source.",
            research.pk,
            requested,
        )
    if not sources:
        registered = tuple(source.key for source in SOURCES)
        sources = deployed_sources(registered) or registered
    # What a paid access leaves out (docs/billing.md).
    left_out = set(stored.get("excluded_sources") or ())
    sources = tuple(key for key in sources if key not in left_out)
    languages = (
        tuple(str(code) for code in stored.get("languages") or ())
        or DEFAULT_LANGUAGES
    )
    include_international = any(
        info is not None and info.level == "international"
        for info in (source_info(key) for key in sources)
    )
    return {
        "sources": sources,
        "languages": languages,
        "include_international": include_international,
        "max_decisions": int(settings.RESEARCH_MAX_DECISIONS),
        "max_workers": int(settings.RESEARCH_MAX_WORKERS),
        "parent_context": parent_context(research.parent),
        "context_tokens": context_tokens(),
        "after_reading_reads": int(settings.RESEARCH_AFTER_READING_READS),
        "time_limit_s": float(settings.RESEARCH_TIME_LIMIT_S),
        "lawyer_reads": _picks(stored.get("read")),
        "known_reads": _picks(stored.get("known")),
        "lawyer_excluded": tuple(
            (str(d["source"]), str(d["record_key"]))
            for d in stored.get("exclude") or ()
            if isinstance(d, dict) and d.get("source") and d.get("record_key")
        ),
    }


def context_tokens() -> int:
    """Context window the engine sizes the writing brief to, in tokens.

    ``RESEARCH_HACTAR_MAX_CONTEXT`` when ``USE_HACTAR_LLM`` routes the
    research to Hactar, ``RESEARCH_LLM_MAX_CONTEXT`` on the OpenAI route
    (the same choice as :func:`build_research_llm`).
    """
    if getattr(settings, "USE_HACTAR_LLM", False):
        return int(settings.RESEARCH_HACTAR_MAX_CONTEXT)
    return int(settings.RESEARCH_LLM_MAX_CONTEXT)


def add_search_warnings(memo: Any, warnings: list[str]) -> Any:
    """Append the case-law search's warnings to ``verification.warnings``."""
    if not warnings or not isinstance(memo, dict):
        return memo
    memo = dict(memo)
    verification = memo.get("verification")
    verification = dict(verification) if isinstance(verification, dict) else {}
    existing = verification.get("warnings")
    items = list(existing) if isinstance(existing, list) else []
    items.extend(warning for warning in warnings if warning not in items)
    verification["warnings"] = items
    memo["verification"] = verification
    return memo


def run_engine(research: LegalResearch, recorder: ProgressRecorder) -> Any:
    """Build the ports and options and run ``lr_research.run_research``.

    ``recorder`` receives the progress reports and the partial results.
    Returns the memo with the case-law search's warnings (partial search
    failures), in the memo's language, added to its verification. The
    similar-decision port (the dense leg) is passed only when
    ``RESEARCH_DENSE_ENABLED`` is on.
    """
    from lr_research import (
        ResearchOptions,
        ResearchPorts,
        question_with_facts,
        run_research,
    )

    client = elasticsearch_client()
    case_law = ElasticsearchCaseLawSearch(client)
    ports = ResearchPorts(
        case_law=case_law,
        statutes=build_statute_port(client),
        llm=build_research_llm(),
        similar_case_law=build_similar_port(client),
    )
    options = ResearchOptions(**engine_options(research))
    memo = run_research(
        question_with_facts(research.question, research_facts(research)),
        ports,
        options=options,
        on_progress=recorder,
        on_snapshot=recorder.snapshot,
    )
    # In the memo's language: a French memo gets French warnings.
    language = memo.get("language") if isinstance(memo, dict) else None
    return add_search_warnings(memo, case_law.warnings_in(str(language)))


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


def _known_cause(item: BaseException) -> str | None:
    """The fixed message for a failure cause we recognise, else ``None``."""
    if isinstance(item, (LLMConfigurationError, LLMServiceError)):
        # Both carry fixed, user-facing messages (see ``llm``).
        return str(item)
    if _is_search_error(item):
        return SEARCH_UNAVAILABLE_ERROR
    if isinstance(item, DatabaseError):
        return STORE_ERROR
    if (
        isinstance(item, ModuleNotFoundError)
        and (item.name or "").split(".")[0] == "lr_research"
    ):
        return ENGINE_MISSING_ERROR
    return None


def describe_failure(exc: BaseException) -> str:
    """A message for the user explaining why a research failed.

    Known causes anywhere in the exception chain (time limit, LLM,
    Elasticsearch, database, missing engine) get a fixed explanation first;
    then the engine's own ``ResearchError`` message; anything else a generic
    one. Raw exception text never reaches the user.
    """
    chain = list(_exception_chain(exc))
    if any(
        isinstance(item, (SoftTimeLimitExceeded, ResearchTimedOut))
        for item in chain
    ):
        minutes = max(1, round(int(settings.RESEARCH_TIME_LIMIT_S) / 60))
        return (
            f"The research took longer than {minutes} minute"
            f"{'' if minutes == 1 else 's'} and was "
            "stopped. The language model or the search service may be slow "
            "right now; please try again later."
        )
    for item in chain:
        message = _known_cause(item)
        if message:
            return message
    research_error = _research_error_type()
    if research_error is not None and isinstance(exc, research_error):
        message = _clean(str(exc))
        if message:
            return message[:ERROR_MAX_CHARS]
    return UNEXPECTED_ERROR


def mark_failed(research_id: int, *, stage: str, error: str) -> None:
    """Store a failure (unless the research already completed)."""
    LegalResearch.objects.filter(pk=research_id).exclude(
        status=LegalResearch.STATUS_COMPLETED
    ).update(
        status=LegalResearch.STATUS_FAILED,
        stage=valid_stage(stage, "planning"),
        message="",
        error=clean_text(error)[:ERROR_MAX_CHARS],
        preview=None,
        updated_at=timezone.now(),
    )


def store_memo(research_id: int, memo: Any, *, fallback_title: str) -> bool:
    """Store a finished memo and its title; ``False`` if nothing was stored.

    The memo is cleaned first (:func:`text_cleaning.clean_json`): NULs and
    other control characters are removed from every string, non-finite
    numbers become ``null`` and non-JSON values become strings.

    Raises
    ------
    django.db.DatabaseError
        When the database still rejects the memo.
    """
    if not isinstance(memo, dict):
        mark_failed(research_id, stage="writing", error=INVALID_MEMO_ERROR)
        return False
    payload = clean_json(memo)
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
        preview=None,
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


def start_themes(research_id: int) -> None:
    """Start the finished research's themes in the background (ADR 0010):
    its decisions collected and grouped by meaning, never started by hand.
    A research that found too few decisions has none; a failure to start
    is logged, the memo stays."""
    from literev.libs.research.analysis import (
        AnalysisUnavailable,
        start_analysis,
    )

    research = LegalResearch.objects.filter(pk=research_id).first()
    if research is None:
        return
    try:
        start_analysis(research.user, research)
    except AnalysisUnavailable as exc:
        logger.info("Research %s has no themes: %s", research_id, exc)
    except Exception:
        logger.exception("Themes of research %s did not start.", research_id)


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
        preview=None,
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

    recorder = ProgressRecorder(
        research_id, deadline_s=float(settings.RESEARCH_TIME_LIMIT_S)
    )
    try:
        try:
            memo = run_engine(research, recorder)
        finally:
            recorder.close()
        if store_memo(research_id, memo, fallback_title=research.title):
            start_themes(research_id)
    except Exception as exc:
        if any(
            isinstance(e, ResearchCancelled) for e in _exception_chain(exc)
        ):
            logger.info(
                "Legal research %s was deleted while running; stopped.",
                research_id,
            )
            return
        stage = valid_stage(getattr(exc, "stage", None), recorder.stage)
        logger.exception(
            "Legal research %s failed during %s.", research_id, stage
        )
        mark_failed(research_id, stage=stage, error=describe_failure(exc))
