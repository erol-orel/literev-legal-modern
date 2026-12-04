"""Delete legal research and access-log entries past their retention.

Research created more than ``RESEARCH_RETENTION_DAYS`` days ago are deleted
(with their follow-up links and feedback), each deletion leaving a ``purge``
entry in the research access log; access-log entries older than
``RESEARCH_ACCESS_LOG_RETENTION_DAYS`` days are deleted too. Either setting
unset or 0 keeps that data forever. Safe to run daily from cron (see
docs/legal-research.md, "Confidentiality").

Examples
--------
::

    python manage.py purge_research --dry-run   # count only
    python manage.py purge_research
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandParser

from literev.libs.research.access_log import purge_expired


class Command(BaseCommand):
    help = (
        "Delete research older than RESEARCH_RETENTION_DAYS and research "
        "access-log entries older than RESEARCH_ACCESS_LOG_RETENTION_DAYS."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Count what would be deleted without deleting anything.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        dry_run = bool(options["dry_run"])
        result = purge_expired(
            research_days=int(settings.RESEARCH_RETENTION_DAYS),
            access_log_days=int(settings.RESEARCH_ACCESS_LOG_RETENTION_DAYS),
            dry_run=dry_run,
        )
        verb = "Would delete" if dry_run else "Deleted"
        if result.research_cutoff is None:
            self.stdout.write(
                "Research are kept forever (RESEARCH_RETENTION_DAYS is not "
                "set)."
            )
        else:
            self.stdout.write(
                f"{verb} {result.research} research created before "
                f"{result.research_cutoff:%Y-%m-%d %H:%M} UTC."
            )
        if result.access_log_cutoff is None:
            self.stdout.write(
                "Access-log entries are kept forever "
                "(RESEARCH_ACCESS_LOG_RETENTION_DAYS is 0)."
            )
        else:
            self.stdout.write(
                f"{verb} {result.access_logs} access-log entries older than "
                f"{result.access_log_cutoff:%Y-%m-%d %H:%M} UTC."
            )
