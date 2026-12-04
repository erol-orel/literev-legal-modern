"""Export lawyers' feedback on research memos as JSON lines.

One line per feedback (docs/legal-research.md, "Feedback object"): the
question, the memo's provisions and decisions with the ones the lawyer
flagged as not relevant, the rating and the comment. Reviewers turn the
useful ones into entries of ``scripts/research_gold_set.json``
(``must_cite_statutes``, ``must_cite_decisions``, ``key_points``).

The lines name no account, but the question and the comment are copied
verbatim and may hold client facts: treat the export as confidential.

Examples
--------
::

    python manage.py export_research_feedback > feedback.jsonl
    python manage.py export_research_feedback --since 2026-12-01 \\
        --output feedback.jsonl
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json

from typing import Any

from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)
from django.utils import timezone

from literev.libs.research.feedback import export_feedback


class Command(BaseCommand):
    help = (
        "Write the feedback on research memos as JSON lines (to grow the "
        "research gold set). No account is named, but the questions and "
        "comments are copied verbatim and may hold client facts: treat the "
        "output as confidential."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--since",
            default="",
            help="Only feedback given or changed on or after this date "
            "(YYYY-MM-DD).",
        )
        parser.add_argument(
            "--output",
            default="",
            help="File to write (default: standard output).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        since: dt.datetime | None = None
        if options["since"]:
            try:
                day = dt.date.fromisoformat(options["since"])
            except ValueError as exc:
                raise CommandError(
                    "--since must be a date (YYYY-MM-DD)"
                ) from exc
            since = timezone.make_aware(dt.datetime.combine(day, dt.time.min))
        count = 0
        with contextlib.ExitStack() as stack:
            out: Any = (
                stack.enter_context(
                    open(options["output"], "w", encoding="utf-8")
                )
                if options["output"]
                else self.stdout
            )
            for record in export_feedback(since):
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += 1
        self.stderr.write(f"Exported {count} feedback record(s).")
