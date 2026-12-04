"""Access log and retention of legal research.

Lawyers type client facts into their questions (professional secrecy,
art. 321 CP). Every access to a research through the API is logged here
(user, research id, action, time; never the question), and research past
the retention period are deleted by ``manage.py purge_research``. See
docs/legal-research.md, "Confidentiality".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from literev.models import LegalResearch, ResearchAccessLog

# The research page polls the detail endpoint every few seconds while a job
# runs and refetches it when the tab regains focus: one "view" per user and
# research within this window is enough to show who read what and when.
VIEW_LOG_WINDOW = timedelta(minutes=10)
PURGE_BATCH_SIZE = 500
_ACTIONS = frozenset(action for action, _ in ResearchAccessLog.ACTION_CHOICES)


def record_access(user: User, research_id: int, action: str) -> None:
    """Log that ``user`` did ``action`` on research ``research_id``.

    Call it once the action succeeded. A ``view`` already logged for the same
    user and research within ``VIEW_LOG_WINDOW`` is not logged again.

    Parameters
    ----------
    user
        The signed-in user.
    research_id
        The research's primary key.
    action
        One of ``ResearchAccessLog.ACTION_*``.

    Raises
    ------
    ValueError
        For an unknown action.
    """
    if action not in _ACTIONS:
        raise ValueError(f"Unknown research access action: {action}")
    now = timezone.now()
    if (
        action == ResearchAccessLog.ACTION_VIEW
        and ResearchAccessLog.objects.filter(
            user=user,
            research_id=research_id,
            action=action,
            created_at__gte=now - VIEW_LOG_WINDOW,
        ).exists()
    ):
        return
    ResearchAccessLog.objects.create(
        user=user,
        username=user.get_username(),
        research_id=research_id,
        action=action,
        created_at=now,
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
    ``purge`` entry in the access log. Access-log entries older than their
    own horizon are deleted first, so the new ``purge`` entries stay. Safe to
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
                    ids[start : start + PURGE_BATCH_SIZE], now
                )
    return PurgeResult(
        research=research_deleted,
        access_logs=logs_deleted,
        research_cutoff=research_cutoff,
        access_log_cutoff=log_cutoff,
    )


def _purge_batch(ids: list[int], now: datetime) -> int:
    """Delete one batch of research and log each deletion; return the count."""
    with transaction.atomic():
        locked = list(
            LegalResearch.objects.select_for_update(skip_locked=True)
            .filter(pk__in=ids)
            .values_list("pk", flat=True)
        )
        if not locked:
            return 0
        LegalResearch.objects.filter(pk__in=locked).delete()
        ResearchAccessLog.objects.bulk_create(
            ResearchAccessLog(
                research_id=pk,
                action=ResearchAccessLog.ACTION_PURGE,
                created_at=now,
            )
            for pk in locked
        )
    return len(locked)
