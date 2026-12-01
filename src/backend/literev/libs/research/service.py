"""Research jobs as the REST API sees them: validate, create, read, delete.

A research belongs to its creator; every lookup here is scoped to the user,
so another user's research is indistinguishable from a missing one.

Stuck jobs: the task marks its row ``failed`` on any error, but a worker that
is killed (deploy, OOM, hard time limit) cannot, and a job lost by the broker
never starts. Every read therefore expires the user's ``pending``/``running``
rows that have not been updated for longer than the task's time limit plus a
grace period (:func:`expire_stale_research`), with a message saying which of
the two happened. The task writes progress at every stage, so a live job
never looks stale; the check is one cheap query when nothing is stale.
"""

from __future__ import annotations

import logging
import re

from datetime import timedelta
from functools import partial
from typing import Any, Iterable

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from literev.libs.sources import source_info
from literev.libs.text_cleaning import clean_text
from literev.models import LegalResearch

logger = logging.getLogger(__name__)

QUESTION_MIN_LENGTH = 10
QUESTION_MAX_LENGTH = 2000
RESEARCH_LANGUAGES: tuple[str, ...] = ("fr", "de", "it")
# Upper bounds on the request's lists (far above the registry's size).
MAX_SOURCES_PER_REQUEST = 200
MAX_LANGUAGES_PER_REQUEST = 10
TITLE_FROM_QUESTION_CHARS = 120
# Extra time, beyond the task's time limit, before an active job without
# progress is considered dead.
STALE_GRACE_S = 600

NEVER_STARTED_ERROR = (
    "The research never started: no worker picked it up in time. Please run "
    "it again."
)
STALE_ERROR = (
    "The research stopped unexpectedly (the worker restarted or the job "
    "timed out). Please run it again."
)
QUEUE_ERROR = (
    "The research could not be started: the task queue is unavailable. "
    "Please try again later."
)

# Unknown sources / languages named in a validation error.
ERROR_LISTED_VALUES = 5

_WHITESPACE = re.compile(r"\s+")


class ResearchLimitExceeded(Exception):
    """The user already has the maximum number of active research jobs."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(
            f"You already have {limit} research "
            f"{'job' if limit == 1 else 'jobs'} in progress. Wait for one to "
            "finish before starting another."
        )


def normalize_question(question: str) -> str:
    """Clean, collapse whitespace and check the length of a question.

    Control characters (which the database or the Word export would reject)
    are removed before the length check.

    Raises
    ------
    ValueError
        When the question is shorter than ``QUESTION_MIN_LENGTH`` or longer
        than ``QUESTION_MAX_LENGTH`` characters.
    """
    text = _WHITESPACE.sub(" ", clean_text(question or "")).strip()
    if len(text) < QUESTION_MIN_LENGTH:
        raise ValueError(
            f"The question must have at least {QUESTION_MIN_LENGTH} "
            "characters."
        )
    if len(text) > QUESTION_MAX_LENGTH:
        raise ValueError(
            f"The question must have at most {QUESTION_MAX_LENGTH} characters."
        )
    return text


def _unique(values: Iterable[str]) -> list[str]:
    """Non-empty values, first occurrence kept, in order (linear time)."""
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _listing(values: list[str]) -> str:
    """Name at most ``ERROR_LISTED_VALUES`` values, each shortened."""
    shown = [
        value if len(value) <= 40 else value[:39] + "…"
        for value in values[:ERROR_LISTED_VALUES]
    ]
    rest = len(values) - len(shown)
    return ", ".join(shown) + (f" and {rest} more" if rest > 0 else "")


def normalize_sources(sources: Iterable[str] | None) -> list[str]:
    """De-duplicate requested source keys; all must be registered.

    An empty list (or ``None``) means "every source".

    Raises
    ------
    ValueError
        Naming the unknown source keys.
    """
    result = _unique(str(value).strip() for value in sources or [])
    unknown = [key for key in result if source_info(key) is None]
    if unknown:
        raise ValueError(f"Unknown sources: {_listing(unknown)}.")
    return result


def normalize_languages(languages: Iterable[str] | None) -> list[str]:
    """De-duplicate requested languages; each must be fr, de or it.

    An empty list (or ``None``) means all three.

    Raises
    ------
    ValueError
        Naming the unsupported language codes.
    """
    result = _unique(str(value).strip().lower() for value in languages or [])
    unsupported = [code for code in result if code not in RESEARCH_LANGUAGES]
    if unsupported:
        raise ValueError(
            f"Unsupported languages: {_listing(unsupported)} (use "
            f"{', '.join(RESEARCH_LANGUAGES)})."
        )
    return result


def find_parent(user: User, parent_id: int) -> LegalResearch:
    """Return the user's completed research ``parent_id`` for a follow-up.

    Raises
    ------
    ValueError
        When it does not exist, belongs to someone else or is not completed.
    """
    parent = LegalResearch.objects.filter(pk=parent_id, user=user).first()
    if parent is None:
        raise ValueError("The research to follow up on does not exist.")
    if parent.status != LegalResearch.STATUS_COMPLETED:
        raise ValueError(
            "A follow-up question needs a completed research to build on."
        )
    return parent


def title_from_question(question: str) -> str:
    """A provisional title until the memo provides one."""
    text = _WHITESPACE.sub(" ", question).strip()
    if len(text) <= TITLE_FROM_QUESTION_CHARS:
        return text
    return text[: TITLE_FROM_QUESTION_CHARS - 1].rstrip() + "…"


def stale_after() -> timedelta:
    """How long an active job may go without progress before it is dead."""
    return timedelta(
        seconds=int(settings.RESEARCH_TIME_LIMIT_S) + STALE_GRACE_S
    )


def expire_stale_research(queryset: QuerySet[LegalResearch]) -> int:
    """Mark the active rows of ``queryset`` with no recent progress failed.

    A ``pending`` row was never picked up by a worker; a ``running`` row lost
    its worker. Each gets its own message. A cheap existence query comes
    first, so the usual read (nothing stale) writes nothing. Returns the
    number of rows expired.
    """
    now = timezone.now()
    stale = queryset.filter(
        status__in=LegalResearch.ACTIVE_STATUSES,
        updated_at__lt=now - stale_after(),
    )
    if not stale.exists():
        return 0
    expired = 0
    for status, error in (
        (LegalResearch.STATUS_PENDING, NEVER_STARTED_ERROR),
        (LegalResearch.STATUS_RUNNING, STALE_ERROR),
    ):
        expired += stale.filter(status=status).update(
            status=LegalResearch.STATUS_FAILED,
            message="",
            error=error,
            updated_at=now,
        )
    if expired:
        logger.warning("Expired %d stale legal research job(s).", expired)
    return expired


def user_research(user: User) -> QuerySet[LegalResearch]:
    """The user's research, newest first, after expiring dead jobs."""
    queryset = LegalResearch.objects.filter(user=user)
    expire_stale_research(queryset)
    return queryset.order_by("-created_at", "-id")


def get_user_research(user: User, research_id: int) -> LegalResearch | None:
    """The user's research ``research_id``, or ``None``."""
    queryset = LegalResearch.objects.filter(user=user, pk=research_id)
    expire_stale_research(queryset)
    return queryset.first()


def delete_user_research(user: User, research_id: int) -> bool:
    """Delete the user's research; ``False`` when there is none.

    A running job notices the deletion at its next progress write and stops.
    """
    deleted, _ = LegalResearch.objects.filter(
        user=user, pk=research_id
    ).delete()
    return bool(deleted)


def enqueue_research(research_id: int) -> None:
    """Queue the Celery job; mark the row failed if the broker is down."""
    from literev.tasks import run_legal_research

    try:
        run_legal_research.delay(research_id)
    except Exception:
        logger.exception("Could not queue legal research %s.", research_id)
        LegalResearch.objects.filter(
            pk=research_id, status=LegalResearch.STATUS_PENDING
        ).update(
            status=LegalResearch.STATUS_FAILED,
            error=QUEUE_ERROR,
            updated_at=timezone.now(),
        )


def create_research(
    user: User,
    *,
    question: str,
    sources: list[str],
    languages: list[str],
    parent: LegalResearch | None = None,
) -> LegalResearch:
    """Create a pending research and queue its job once committed.

    The per-user limit (``RESEARCH_MAX_RUNNING_PER_USER``) counts pending and
    running jobs; the user row is locked while counting so two simultaneous
    requests cannot both slip under the limit.

    Raises
    ------
    ResearchLimitExceeded
        When the user is at the limit.
    """
    limit = int(settings.RESEARCH_MAX_RUNNING_PER_USER)
    with transaction.atomic():
        User.objects.select_for_update().filter(pk=user.pk).first()
        mine = LegalResearch.objects.filter(user=user)
        expire_stale_research(mine)
        active = mine.filter(status__in=LegalResearch.ACTIVE_STATUSES).count()
        if active >= limit:
            raise ResearchLimitExceeded(limit)
        research = LegalResearch.objects.create(
            user=user,
            question=question,
            title=title_from_question(question),
            parent=parent,
            options={"sources": sources, "languages": languages},
        )
        transaction.on_commit(partial(enqueue_research, research.pk))
    # Outside an enclosing transaction the job is queued by now; re-read the
    # row so a queueing failure is reported in the response.
    research.refresh_from_db()
    return research


def research_options_payload(research: LegalResearch) -> dict[str, Any]:
    """The stored request options in the API shape."""
    options = research.options if isinstance(research.options, dict) else {}
    return {
        "sources": list(options.get("sources") or []),
        "languages": list(options.get("languages") or []),
    }
