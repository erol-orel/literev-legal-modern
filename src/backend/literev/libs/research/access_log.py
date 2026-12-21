"""Access log and retention of legal research.

Lawyers type client facts into their questions (professional secrecy,
art. 321 CP). Every access to a research is logged here (who, which
research, whose research, what, when; never the question):

- the research API and the admin call :func:`record_access` once per
  action (create, list, view, export, and the memo stream's feedback and
  re-run);
- every deletion, whatever its path (API, admin, deletion of the owner's
  account, retention purge, shell), is logged by a ``pre_delete`` signal.
  The actor is the user of the current request (set by
  :class:`AccessLogActorMiddleware`) or the one given to
  :func:`deleting_as`; none for the system.

Research past the retention period are deleted by ``manage.py
purge_research``. See docs/legal-research.md, "Confidentiality".
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from literev.models import LegalResearch, ResearchAccessLog

# The research page polls the detail endpoint every few seconds while a job
# runs and refetches it (and the list) when the tab regains focus: one
# "view" or "list" per user (and research) within this window is enough to
# show who read what and when.
VIEW_LOG_WINDOW = timedelta(minutes=10)
PURGE_BATCH_SIZE = 500
# Deletions are written by the deletion signal only, so that no path logs
# one twice.
_RECORDED_ACTIONS = frozenset(
    action for action, _ in ResearchAccessLog.ACTION_CHOICES
) - {ResearchAccessLog.ACTION_DELETE, ResearchAccessLog.ACTION_PURGE}
_DEDUPLICATED = frozenset(
    {ResearchAccessLog.ACTION_VIEW, ResearchAccessLog.ACTION_LIST}
)


def record_access(
    user: User,
    research_id: int | None,
    action: str,
    *,
    owner: User | None = None,
) -> None:
    """Log that ``user`` did ``action`` on research ``research_id``.

    Call it once the action succeeded. A ``view`` or ``list`` already logged
    for the same user (and research) within ``VIEW_LOG_WINDOW`` is not logged
    again. Deletions are logged by the ``pre_delete`` signal, not here.

    Parameters
    ----------
    user
        The signed-in user who acted.
    research_id
        The research's primary key; ``None`` for ``list``.
    action
        One of ``ResearchAccessLog.ACTION_*``.
    owner
        Whose research it is; by default the owner of research
        ``research_id`` (another user than ``user`` when it is shared with
        them, ADR 0011), ``user`` for ``list``.

    Raises
    ------
    ValueError
        For an unknown action, or ``delete`` or ``purge``.
    """
    if action not in _RECORDED_ACTIONS:
        raise ValueError(f"Not a recordable research access action: {action}")
    now = timezone.now()
    if (
        action in _DEDUPLICATED
        and ResearchAccessLog.objects.filter(
            user=user,
            research_id=research_id,
            action=action,
            created_at__gte=now - VIEW_LOG_WINDOW,
        ).exists()
    ):
        return
    if owner is None and research_id is not None:
        owner = User.objects.filter(legal_researches__pk=research_id).first()
    owner = owner or user
    ResearchAccessLog.objects.create(
        user=user,
        username=user.get_username(),
        research_id=research_id,
        action=action,
        owner_user_id=owner.pk,
        owner_username=owner.get_username(),
        created_at=now,
    )


@dataclass
class _Deletion:
    """Who deletes research in the current context, and as what action."""

    actor: Any
    action: str
    owner_names: dict[int, str] = field(default_factory=dict)


_deletion: ContextVar[_Deletion | None] = ContextVar(
    "research_deletion", default=None
)


@contextmanager
def deleting_as(
    actor: Any, action: str = ResearchAccessLog.ACTION_DELETE
) -> Iterator[None]:
    """Attribute the research deleted inside the block to ``actor``.

    Parameters
    ----------
    actor
        A user (or ``request.user``; an anonymous user or ``None`` means the
        system).
    action
        ``ResearchAccessLog.ACTION_DELETE`` or ``ACTION_PURGE``.
    """
    token = _deletion.set(_Deletion(actor=actor, action=action))
    try:
        yield
    finally:
        _deletion.reset(token)


class AccessLogActorMiddleware:
    """Make the request's user the actor of research deleted meanwhile.

    Covers the deletions no view of ours performs, such as the Django
    admin deleting a user account and, with it, the user's research.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        with deleting_as(getattr(request, "user", None)):
            return self.get_response(request)


@receiver(
    pre_delete,
    sender=LegalResearch,
    dispatch_uid="literev.research_access_log.deletion",
)
def log_research_deletion(
    sender: type[LegalResearch], instance: LegalResearch, **kwargs: Any
) -> None:
    """Log the deletion of ``instance``, whatever deletes it.

    Runs inside the deletion's transaction, so the entry is rolled back with
    a deletion that fails.
    """
    deletion = _deletion.get() or _Deletion(
        actor=None, action=ResearchAccessLog.ACTION_DELETE
    )
    actor = (
        deletion.actor
        if getattr(deletion.actor, "is_authenticated", False)
        else None
    )
    owner_id = instance.user_id
    if owner_id not in deletion.owner_names:
        deletion.owner_names[owner_id] = (
            User.objects.filter(pk=owner_id)
            .values_list("username", flat=True)
            .first()
            or ""
        )
    ResearchAccessLog.objects.create(
        user=actor,
        username=actor.get_username() if actor is not None else "",
        research_id=instance.pk,
        action=deletion.action,
        owner_user_id=owner_id,
        owner_username=deletion.owner_names[owner_id],
    )


@dataclass(frozen=True)
class PurgeResult:
    """What one retention purge deleted (or would delete, on a dry run).

    Parameters
    ----------
    research
        Research deleted.
    access_logs
        Access-log entries deleted.
    research_cutoff
        Research created before this time were purged; ``None`` when research
        are kept forever.
    access_log_cutoff
        Access-log entries older than this were purged; ``None`` when they
        are kept forever.
    """

    research: int
    access_logs: int
    research_cutoff: datetime | None
    access_log_cutoff: datetime | None


def _cutoff(now: datetime, days: int | None) -> datetime | None:
    return now - timedelta(days=days) if days and days > 0 else None


def purge_expired(
    *,
    research_days: int | None,
    access_log_days: int | None,
    now: datetime | None = None,
    dry_run: bool = False,
) -> PurgeResult:
    """Delete research and access-log entries past their retention periods.

    Research are counted from their creation; each one deleted leaves a
    ``purge`` entry in the access log with its owner (written by the
    deletion signal). Access-log entries older than their own horizon are
    deleted first, so the new ``purge`` entries stay. Safe to
    run concurrently and repeatedly (from cron): rows another run is
    deleting are skipped, and a second run finds nothing left to delete.

    Parameters
    ----------
    research_days
        ``RESEARCH_RETENTION_DAYS``; ``None`` or ``0`` keeps research forever.
    access_log_days
        ``RESEARCH_ACCESS_LOG_RETENTION_DAYS``; ``None`` or ``0`` keeps the
        access log forever.
    now
        The current time (tests).
    dry_run
        Count what would be deleted without deleting anything.

    Returns
    -------
    PurgeResult
        The counts and cutoffs.
    """
    now = now or timezone.now()
    research_cutoff = _cutoff(now, research_days)
    log_cutoff = _cutoff(now, access_log_days)

    logs_deleted = 0
    if log_cutoff is not None:
        old_logs = ResearchAccessLog.objects.filter(created_at__lt=log_cutoff)
        if dry_run:
            logs_deleted = old_logs.count()
        else:
            logs_deleted, _ = old_logs.delete()

    research_deleted = 0
    if research_cutoff is not None:
        expired = LegalResearch.objects.filter(created_at__lt=research_cutoff)
        if dry_run:
            research_deleted = expired.count()
        else:
            ids = list(expired.order_by("pk").values_list("pk", flat=True))
            for start in range(0, len(ids), PURGE_BATCH_SIZE):
                research_deleted += _purge_batch(
                    ids[start : start + PURGE_BATCH_SIZE]
                )
    return PurgeResult(
        research=research_deleted,
        access_logs=logs_deleted,
        research_cutoff=research_cutoff,
        access_log_cutoff=log_cutoff,
    )


def _purge_batch(ids: list[int]) -> int:
    """Delete one batch of research (each logged as purged); return the count."""
    with (
        transaction.atomic(),
        deleting_as(None, ResearchAccessLog.ACTION_PURGE),
    ):
        locked = list(
            LegalResearch.objects.select_for_update(skip_locked=True)
            .filter(pk__in=ids)
            .values_list("pk", flat=True)
        )
        if not locked:
            return 0
        # Load only what the deletion log needs, not the questions and memos.
        LegalResearch.objects.filter(pk__in=locked).only("pk", "user").delete()
    return len(locked)
