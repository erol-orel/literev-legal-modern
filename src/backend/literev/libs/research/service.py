"""Research jobs as the REST API sees them: validate, create, list, read,
delete and run again.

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
import unicodedata

from dataclasses import dataclass
from datetime import timedelta
from functools import cache, partial
from typing import Any, Iterable, TypedDict

from django.conf import settings
from django.contrib.auth.models import User
from django.db import connection, transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from literev.libs.billing.credits import (
    PaymentRequired,
    charge,
    excluded_sources,
)
from literev.libs.dossier_sharing import owner_ids
from literev.libs.sources import source_info
from literev.libs.text_cleaning import clean_text
from literev.models import LegalResearch, Project

logger = logging.getLogger(__name__)

QUESTION_MIN_LENGTH = 10
QUESTION_MAX_LENGTH = 2000
RESEARCH_LANGUAGES: tuple[str, ...] = ("fr", "de", "it")
# Upper bounds on the request's lists (far above the registry's size).
MAX_SOURCES_PER_REQUEST = 200
MAX_LANGUAGES_PER_REQUEST = 10
TITLE_FROM_QUESTION_CHARS = 120
# The lawyer's answers to the key questions (« Préciser les faits »): at
# most this many, each question and answer cut to these lengths.
MAX_FACTS = 8
FACT_QUESTION_MAX_CHARS = 300
FACT_ANSWER_MAX_CHARS = 1000
# Extra time, beyond the task's time limit, before an active job without
# progress is considered dead.
STALE_GRACE_S = 600
# Longest list filter (``?q=``) applied; longer text is cut.
LIST_FILTER_MAX_CHARS = 200
# Research summaries per page of the list, by default and at most.
LIST_PAGE_SIZE = 20
LIST_MAX_PAGE_SIZE = 100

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


class ResearchBusy(Exception):
    """Starting a research would exceed a concurrency limit (HTTP 429)."""


class ResearchCapacityExceeded(ResearchBusy):
    """The whole app already runs the maximum number of research jobs."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(
            "The research assistant is at capacity "
            f"({limit} research {'job' if limit == 1 else 'jobs'} running). "
            "Please try again in a few minutes."
        )


class ResearchLimitExceeded(ResearchBusy):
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
    """Return the completed research ``parent_id`` for a follow-up, the
    user's or one shared with them.

    Raises
    ------
    ValueError
        When it does not exist, belongs to someone else or is not completed.
    """
    parent = LegalResearch.objects.filter(
        pk=parent_id, user_id__in=owner_ids(user)
    ).first()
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
            preview=None,
            updated_at=now,
        )
    if expired:
        logger.warning("Expired %d stale legal research job(s).", expired)
    return expired


# Letters a lawyer may type without their accent, with the accented forms
# they stand for (French, German and Italian).
# Apostrophes typed or pasted interchangeably: ASCII, right single quotation
# mark (as in word processors) and modifier letter apostrophe.
_APOSTROPHES = "'\u2019\u02bc"
# Latin letters with diacritics: Latin-1 Supplement, Latin Extended-A and -B,
# Latin Extended Additional.
_LATIN_LETTERS = (range(0x00C0, 0x0250), range(0x1E00, 0x1F00))


def _fold(char: str) -> str:
    """``char`` in lower case without its diacritics (``Ř`` → ``r``)."""
    return "".join(
        part
        for part in unicodedata.normalize("NFD", char.lower())
        if not unicodedata.combining(part)
    )


@cache
def _letter_forms() -> dict[str, str]:
    """Each letter and the letters that fold to it (``r``: ``ŔŕŖŗŘř…``)."""
    forms: dict[str, str] = {}
    for block in _LATIN_LETTERS:
        for code in block:
            char = chr(code)
            base = _fold(char)
            if len(base) == 1 and base != char:
                forms[base] = forms.get(base, "") + char
    return forms


def _char_pattern(char: str) -> str:
    if char in _APOSTROPHES:
        return f"[{_APOSTROPHES}]"
    base = _fold(char)
    if len(base) != 1 or not base.isalpha():
        return re.escape(char)
    # Upper-case forms too: case folding of accented letters depends on the
    # database's locale.
    variants = (base, base.upper(), char, char.lower(), char.upper())
    letters = dict.fromkeys(
        [v for v in variants if len(v) == 1]
        + list(_letter_forms().get(base, ""))
    )
    return f"[{''.join(letters)}]"


def accent_insensitive_pattern(text: str) -> str:
    """A PostgreSQL regular expression matching ``text`` without accents.

    ``detention`` matches « Détention », ``dvorak`` « Dvořák » and
    ``l'indemnite`` « l\u2019indemnité »: every letter matches the letters that
    share its base letter once diacritics are removed (Unicode
    decomposition), and the apostrophes match each other. Meant for a
    case-insensitive match (``__iregex``); whitespace runs match any
    whitespace and other characters match themselves. Control characters
    are ignored. Empty for a blank ``text``.
    """
    return r"\s+".join(
        "".join(_char_pattern(char) for char in word)
        for word in clean_text(text).split()
    )


def user_research(user: User, search: str = "") -> QuerySet[LegalResearch]:
    """The user's research and the research shared with them, newest
    first, after expiring dead jobs.

    ``search`` keeps the research whose title or question contains it,
    ignoring case and accents.
    """
    queryset = LegalResearch.objects.filter(user_id__in=owner_ids(user))
    expire_stale_research(queryset)
    pattern = accent_insensitive_pattern(search[:LIST_FILTER_MAX_CHARS])
    if pattern:
        queryset = queryset.filter(
            Q(title__iregex=pattern) | Q(question__iregex=pattern)
        )
    return queryset.order_by("-created_at", "-id")


@dataclass(frozen=True)
class ResearchPage:
    """One page of the user's research list.

    ``next_before`` is the ``before`` of the next page (``None`` on the
    last); ``count`` counts every research the filter keeps; ``active`` the
    user's pending and running research, whatever the filter.
    """

    rows: list[LegalResearch]
    count: int
    next_before: int | None
    active: int


def research_page(
    user: User,
    *,
    search: str = "",
    before: int | None = None,
    size: int = LIST_PAGE_SIZE,
) -> ResearchPage:
    """A page of the user's research summaries, newest first.

    Pages are cut by id (ids grow with creation): ``before`` keeps the
    research older than that id, so a page never repeats or skips a row
    when research is created or deleted meanwhile.
    """
    queryset = (
        user_research(user, search)
        # Every field the list item serializes: a deferred one costs one
        # query per row.
        .only(
            "id",
            "question",
            "title",
            "status",
            "stage",
            "progress",
            "created_at",
            "parent_id",
            "user__username",
        )
        .select_related("user")
    )
    window = queryset.order_by("-id")
    if before is not None:
        window = window.filter(id__lt=before)
    rows = list(window[: size + 1])
    more = len(rows) > size
    rows = rows[:size]
    return ResearchPage(
        rows=rows,
        count=queryset.count(),
        next_before=rows[-1].pk if more else None,
        active=active_research_count(user),
    )


def active_research_count(user: User) -> int:
    """How many of the user's research are pending or running."""
    return LegalResearch.objects.filter(
        user=user, status__in=LegalResearch.ACTIVE_STATUSES
    ).count()


def get_user_research(user: User, research_id: int) -> LegalResearch | None:
    """The research ``research_id``, the user's or one shared with them, or
    ``None``."""
    queryset = LegalResearch.objects.filter(
        user_id__in=owner_ids(user), pk=research_id
    )
    expire_stale_research(queryset)
    return queryset.first()


def delete_user_research(user: User, research_id: int) -> bool:
    """Delete the user's research; ``False`` when there is none.

    A running job notices the deletion at its next progress write and stops.
    """
    from literev.tasks import running_delete

    # Stop the analyses' pipelines and remove their files; the rows would
    # go with the research anyway.
    for project_id in Project.objects.filter(
        research__user=user, research_id=research_id
    ).values_list("pk", flat=True):
        running_delete(project_id)
    # Load only what the deletion log needs, not the question and memo.
    deleted, _ = (
        LegalResearch.objects.filter(user=user, pk=research_id)
        .only("pk", "user")
        .delete()
    )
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


# Key of the PostgreSQL advisory lock that serialises research creation.
CREATE_LOCK_KEY = 0x4C524553  # "LRES"


def _lock_creation(user: User) -> None:
    """Serialise research creation until the transaction ends.

    A PostgreSQL transaction-level advisory lock covers both limits (the
    global one spans users); other databases lock the user's row, which
    covers the per-user limit.
    """
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s)", [CREATE_LOCK_KEY]
            )
    else:
        User.objects.select_for_update().filter(pk=user.pk).first()


def normalize_facts(facts: Iterable[Any] | None) -> list[dict[str, str]]:
    """The lawyer's answers to the key questions, cleaned.

    Each fact is ``{"question", "answer"}``, both cleaned of control
    characters, whitespace collapsed and cut (``FACT_QUESTION_MAX_CHARS``,
    ``FACT_ANSWER_MAX_CHARS``); a fact without an answer is dropped, and at
    most ``MAX_FACTS`` are kept.

    Raises
    ------
    ValueError
        When a fact is not an object of text values.
    """
    kept: list[dict[str, str]] = []
    for fact in facts or []:
        if not isinstance(fact, dict) or not all(
            isinstance(fact.get(key, ""), str)
            for key in ("question", "answer")
        ):
            raise ValueError(
                'Each fact must be an object with a text "question" and '
                '"answer".'
            )
        answer = _WHITESPACE.sub(" ", clean_text(fact.get("answer", "")))
        answer = answer.strip()[:FACT_ANSWER_MAX_CHARS]
        if not answer:
            continue
        asked = _WHITESPACE.sub(" ", clean_text(fact.get("question", "")))
        kept.append(
            {
                "question": asked.strip()[:FACT_QUESTION_MAX_CHARS],
                "answer": answer,
            }
        )
    return kept[:MAX_FACTS]


def research_facts(research: LegalResearch) -> list[dict[str, str]]:
    """The stored facts of ``research`` (``[]`` for older rows)."""
    facts = research.facts if isinstance(research.facts, list) else []
    try:
        return normalize_facts(
            fact for fact in facts if isinstance(fact, dict)
        )
    except ValueError:
        return []


class LawyerDecision(TypedDict, total=False):
    """A decision the lawyer chose or set aside: its source and record key,
    and its citation (to look it up when the searches do not find it)."""

    source: str
    record_key: str
    citation: str


class LawyerSelection(TypedDict):
    """« Mettre à jour avec ma sélection »: decisions to read first and
    decisions no search may return."""

    read: list[LawyerDecision]
    exclude: list[LawyerDecision]


def _selection_options(
    selection: LawyerSelection | None,
) -> dict[str, list[dict[str, str]]]:
    """The stored shape of a selection: both lists, each decision with its
    source, record key and citation (as strings)."""

    def decisions(items: list[LawyerDecision]) -> list[dict[str, str]]:
        return [
            {
                "source": str(item.get("source") or ""),
                "record_key": str(item.get("record_key") or ""),
                "citation": str(item.get("citation") or ""),
            }
            for item in items
            if item.get("source") and item.get("record_key")
        ]

    if selection is None:
        return {"read": [], "exclude": []}
    return {
        "read": decisions(list(selection["read"])),
        "exclude": decisions(list(selection["exclude"])),
    }


def user_research_limit() -> int:
    """Pending or running research one user may have at once.

    ``RESEARCH_MAX_RUNNING_PER_USER``, kept below the global cap
    (``RESEARCH_MAX_RUNNING_GLOBAL``) when that cap leaves room for two jobs:
    one user never holds every research slot and turns everyone else away.

    Returns
    -------
    int
        The user's limit.
    """
    per_user = int(settings.RESEARCH_MAX_RUNNING_PER_USER)
    global_limit = int(settings.RESEARCH_MAX_RUNNING_GLOBAL)
    if global_limit > 1:
        return max(1, min(per_user, global_limit - 1))
    return per_user


def create_research(
    user: User,
    *,
    question: str,
    sources: list[str],
    languages: list[str],
    parent: LegalResearch | None = None,
    facts: list[dict[str, str]] | None = None,
    selection: LawyerSelection | None = None,
    known: list[LawyerDecision] | None = None,
) -> LegalResearch:
    """Create a pending research and queue its job once committed.

    ``facts`` are the lawyer's answers to the key questions
    (:func:`normalize_facts`), which the engine reads after the question.
    ``selection`` holds the decisions the lawyer chose to read (``read``)
    and set aside (``exclude``), stored with the options
    (:func:`engine_options` hands them to the engine). ``known`` holds the
    decisions the memo being updated relied on (:func:`known_decisions`).

    Two limits count pending and running jobs: the user's
    (:func:`user_research_limit`) and the whole app's
    (``RESEARCH_MAX_RUNNING_GLOBAL``, so research jobs never take every
    Celery worker slot from the project pipeline). Creation is serialised
    while counting (:func:`_lock_creation`), so simultaneous requests cannot
    slip under either limit.

    Raises
    ------
    ResearchLimitExceeded
        When the user is at their limit.
    ResearchCapacityExceeded
        When the app is at its limit.
    PaymentRequired
        When a billed user has no research left (docs/billing.md).
    SourcesNotIncluded
        When a billed user asks only for sources their access leaves out.
    """
    excluded = excluded_sources(user)
    if sources and excluded:
        sources = [key for key in sources if key not in excluded]
        if not sources:
            raise SourcesNotIncluded
    limit = user_research_limit()
    global_limit = int(settings.RESEARCH_MAX_RUNNING_GLOBAL)
    with transaction.atomic():
        _lock_creation(user)
        expire_stale_research(LegalResearch.objects.all())
        active = LegalResearch.objects.filter(
            status__in=LegalResearch.ACTIVE_STATUSES
        )
        if active.filter(user=user).count() >= limit:
            raise ResearchLimitExceeded(limit)
        if active.count() >= global_limit:
            raise ResearchCapacityExceeded(global_limit)
        research = LegalResearch.objects.create(
            user=user,
            question=question,
            facts=list(facts or []),
            title=title_from_question(question),
            parent=parent,
            options={
                "sources": sources,
                "languages": languages,
                **_selection_options(selection),
                **({"known": known} if known else {}),
                **({"excluded_sources": list(excluded)} if excluded else {}),
            },
        )
        charge(user, research)
        transaction.on_commit(partial(enqueue_research, research.pk))
    # Outside an enclosing transaction the job is queued by now; re-read the
    # row so a queueing failure is reported in the response.
    research.refresh_from_db()
    return research


class SourcesNotIncluded(PaymentRequired):
    """Every source asked for is outside a paid access."""

    def __init__(self) -> None:
        super().__init__("These sources are not part of your access.")


class ResearchStillRunning(Exception):
    """A research cannot be run again while it is pending or running."""


def known_decisions(
    research: LegalResearch, selection: LawyerSelection
) -> list[LawyerDecision]:
    """The decisions ``research``'s memo judged highly relevant, in its order.

    Those the lawyer set aside or marked not relevant (feedback of any user)
    are left out, as are those the lawyer chose to read (read first anyway).
    """
    memo = research.result if isinstance(research.result, dict) else {}
    refused = {
        str(entry)
        for listed in research.feedback.values_list("not_relevant", flat=True)
        for entry in listed or ()
    }
    chosen = {
        (str(item.get("source")), str(item.get("record_key")))
        for item in [*selection["read"], *selection["exclude"]]
    }
    return [
        {
            "source": str(entry["source"]),
            "record_key": str(entry["record_key"]),
            "citation": str(entry.get("citation") or ""),
        }
        for entry in memo.get("case_law") or ()
        if isinstance(entry, dict)
        and entry.get("relevance_level") == "high"
        and entry.get("source")
        and entry.get("record_key")
        and str(entry.get("id")) not in refused
        and (str(entry["source"]), str(entry["record_key"])) not in chosen
    ]


def rerun_research(
    user: User,
    research: LegalResearch,
    selection: LawyerSelection | None = None,
) -> LegalResearch:
    """Start a new research with the question and options of ``research``.

    The new research keeps the original's sources, languages, facts and
    parent (a parent that was deleted, or is no longer completed, is
    dropped); the original is left as it is. ``selection`` (« Mettre à jour
    avec ma sélection ») replaces the decisions the lawyer chose to read and
    set aside; without it the original's are kept. The decisions the
    original's memo judged highly relevant are read again beside the new
    choice (:func:`known_decisions`): an update adds to a memo's sources.

    Raises
    ------
    ResearchStillRunning
        When ``research`` is still pending or running.
    ResearchBusy
        When a concurrency limit is reached (see :func:`create_research`).
    """
    if research.status in LegalResearch.ACTIVE_STATUSES:
        raise ResearchStillRunning("This research is still running.")
    options = research_options_payload(research)
    parent = research.parent
    if parent is not None and (
        parent.user_id not in owner_ids(user)
        or parent.status != LegalResearch.STATUS_COMPLETED
    ):
        parent = None
    kept = (
        selection
        if selection is not None
        else {"read": options["read"], "exclude": options["exclude"]}
    )
    return create_research(
        user,
        question=research.question,
        sources=options["sources"],
        languages=options["languages"],
        parent=parent,
        facts=research_facts(research),
        selection=kept,
        known=known_decisions(research, kept),
    )


def research_options_payload(research: LegalResearch) -> dict[str, Any]:
    """The stored request options in the API shape."""
    options = research.options if isinstance(research.options, dict) else {}
    return {
        "sources": list(options.get("sources") or []),
        "languages": list(options.get("languages") or []),
        **_selection_options(
            {
                "read": list(options.get("read") or []),
                "exclude": list(options.get("exclude") or []),
            }
        ),
    }
