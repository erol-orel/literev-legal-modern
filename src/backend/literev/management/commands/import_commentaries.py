"""Import the commentaries of onlinekommentar.ch into ``COMMENTARY_INDEX``.

Reads every commentary in its four language versions from the public JSON
API (one request at a time, at least 1.5 s apart), splits each into its
margin paragraphs and rebuilds the commentary index behind its alias
(``literev.libs.commentaries.rebuild_commentary_index``). The versions the
served index already holds with the same date are copied from it, so a
refresh fetches only what is new or changed; ``--no-reuse`` fetches
everything again (about 1,600 requests, 45 minutes).

The new index replaces the served one only when the list was read
completely, Elasticsearch took every paragraph, at most ``--max-failed`` of
the versions failed and it holds at least ``--min-ratio`` of the served
paragraphs; otherwise it is deleted and the served index stays.

The commentaries are published under CC BY 4.0; see docs/doctrine.md for
the attribution every page showing them carries.

Examples
--------
Fetch and parse three commentaries, write nothing::

    python manage.py import_commentaries --dry-run --limit 3

Refresh the index (weekly)::

    python manage.py import_commentaries
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

from literev.libs.commentaries import (
    CommentaryImportRefused,
    describe_report,
    rebuild_commentary_index,
)
from literev.libs.coverage import refresh_commentary_coverage
from literev.libs.statutes import elasticsearch_client
from lr_commentary import (
    MIN_INTERVAL_S,
    ImportReport,
    OnlineKommentarClient,
    OnlineKommentarError,
    import_commentaries,
)


class Command(BaseCommand):
    help = (
        "Import the commentaries of onlinekommentar.ch (CC BY 4.0) into "
        "the commentary index (settings.COMMENTARY_INDEX)."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Fetch and parse the commentaries, report, write nothing.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="With --dry-run: read only this many commentaries.",
        )
        parser.add_argument(
            "--no-reuse",
            action="store_true",
            help=(
                "Fetch every version again instead of copying the ones the "
                "served index holds with the same date."
            ),
        )
        parser.add_argument(
            "--min-ratio",
            type=float,
            default=0.9,
            help=(
                "Refuse a new index with fewer paragraphs than this share "
                "of the served one (default 0.9; 0 disables the check)."
            ),
        )
        parser.add_argument(
            "--max-failed",
            type=float,
            default=0.02,
            help=(
                "Refuse when more than this share of the versions could "
                "not be fetched (default 0.02)."
            ),
        )
        parser.add_argument(
            "--min-interval",
            type=float,
            default=MIN_INTERVAL_S,
            help=(
                "Seconds between two requests to onlinekommentar.ch "
                f"(default {MIN_INTERVAL_S}; never below 1)."
            ),
        )

    def _progress(self, done: int, total: int) -> None:
        if done % 50 == 0 or done == total:
            self.stdout.write(f"  {done}/{total} commentaries")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["limit"] and not options["dry_run"]:
            raise CommandError(
                "--limit only goes with --dry-run: a partial import must "
                "not replace the index."
            )
        source = OnlineKommentarClient(
            min_interval=max(1.0, options["min_interval"])
        )
        report = ImportReport()
        if options["dry_run"]:
            try:
                for _ in import_commentaries(
                    source,
                    limit=options["limit"],
                    report=report,
                    on_work=self._progress,
                ):
                    pass
            except OnlineKommentarError as error:
                raise CommandError(str(error)) from error
            self._report(report, source)
            return

        client = elasticsearch_client()
        if not client.ping():
            raise CommandError(
                f"Elasticsearch is not reachable at {settings.ES_HOST_URL}."
            )
        alias = settings.COMMENTARY_INDEX
        try:
            rebuild = rebuild_commentary_index(
                client,
                source,
                alias=alias,
                reuse=not options["no_reuse"],
                min_ratio=options["min_ratio"],
                max_failed=options["max_failed"],
                report=report,
                on_work=self._progress,
            )
        except (CommentaryImportRefused, OnlineKommentarError) as error:
            self._report(report, source)
            raise CommandError(
                f"Import refused, {alias} left unchanged: {error}"
            ) from error
        self._report(report, source)
        refresh_commentary_coverage(client)
        removed = ", ".join(rebuild.removed)
        self.stdout.write(
            f"{alias} now points to {rebuild.index} ({rebuild.indexed} "
            "paragraphs)" + (f"; removed {removed}" if removed else "") + "."
        )

    def _report(
        self, report: ImportReport, source: OnlineKommentarClient
    ) -> None:
        for line in describe_report(report):
            self.stdout.write(line)
        self.stdout.write(f"Requests to onlinekommentar.ch: {source.requests}")
