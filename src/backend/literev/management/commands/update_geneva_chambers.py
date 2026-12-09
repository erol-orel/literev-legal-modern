"""Add the Geneva Cour de justice's new decisions to the chamber sources.

The chambers ``chambre_civile``, ``chambre_penale`` and
``chambre_administrative`` come from the court's export, which stops in
October 2025. This command reads the same chambers on entscheidsuche.ch
(:data:`literev.libs.geneva_update.GENEVA_FEEDS`) and writes the decisions a
chamber does not hold yet into it, in the chamber's document shape: a
decision the chamber holds under its decision number, under its case number
on its date, or from an earlier run is skipped (see
:mod:`literev.libs.geneva_update`). A record of an earlier run stored with a
cut text or another decision number than it now gives is written again,
with the original's full text when it can be downloaded; a record stored
whole is never written again with a cut text.

Each chamber is read by scrape date (entscheidsuche's ``scrapedate``), from
``--since`` on, by default from the newest scrape date of the records an
earlier run wrote minus ``--overlap-days`` (14): a decision published weeks
or months after it was taken, or without a date, is read the week it is
scraped. Before the first run the default is the chamber's newest decision
minus the overlap (a decision is scraped after it is taken). Records are
read oldest scraped first, so an interrupted run resumes when run again; a
run that finds nothing new writes nothing, so it is safe to run weekly.
After an ``import_geneva_export`` rebuild, which drops the records the
updates wrote, run once with ``--since`` before the export's end.

The chamber's index is written through its alias (``require_alias``: a
rebuild swapping it meanwhile is never re-created as an index), which must
point at one index; its write block (``es-legal-setup``) is lifted for the
writing and put back afterwards.

Examples
--------
What a run would add, per entscheidsuche chamber, and which collection
holds the decisions already present (checks the mapping)::

    python manage.py update_geneva_chambers --dry-run

The first run after the export, from a date before its end, then weekly::

    python manage.py update_geneva_chambers --since 2025-01-01
    python manage.py update_geneva_chambers
"""

from __future__ import annotations

import collections
import datetime
import logging

from dataclasses import dataclass, field
from typing import Any, Iterator

import requests

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

from literev.libs.entscheidsuche import DEFAULT_SOURCE_URL
from literev.libs.entscheidsuche_update import (
    UpdateIndexError,
    WriteTarget,
    bulk_write,
    start_date,
    writable,
    write_target,
)
from literev.libs.geneva_update import (
    EARLIER_RUN,
    GENEVA_CHAMBER_SOURCES,
    TO_REFRESH,
    TO_RENUMBER,
    GenevaFeed,
    chamber_document,
    document_keys,
    feed_for_record,
    feed_query,
    feeds_of,
    present_records,
)
from literev.management.commands.import_entscheidsuche import (
    CourtStats,
    SourceQueryError,
    Throttle,
    _iso_date,
    _non_negative_float,
    _non_negative_int,
    _positive_int,
    complete_text,
    fetch_full_text,
    iter_decisions,
    source_session,
)
from lr_legal import same_decision
from lr_search import iter_batches

logger = logging.getLogger(__name__)

_DEFAULT_OVERLAP_DAYS = 14
_DEFAULT_BATCH_SIZE = 100
_DEFAULT_DELAY_S = 0.5
_REQUEST_TIMEOUT_S = 120
_PREVIEWS = 3
_BULK_SIZE = 500


@dataclass(slots=True)
class FeedStats:
    """Counters for one entscheidsuche chamber."""

    seen: int = 0
    without_text: int = 0
    present: collections.Counter[str] = field(
        default_factory=collections.Counter
    )
    new: int = 0
    refreshed: int = 0
    without_number: int = 0
    full_text: int = 0
    truncated: int = 0
    kept_full: int = 0


@dataclass(slots=True)
class ChamberRun:
    """One chamber's update."""

    chamber: str
    since: datetime.date | None = None
    upstream: CourtStats = field(default_factory=CourtStats)
    feeds: dict[str, FeedStats] = field(default_factory=dict)
    indexed: int = 0
    failed: int = 0
    limited: bool = False


class Command(BaseCommand):
    help = (
        "Add the Geneva Cour de justice decisions published on "
        "entscheidsuche.ch that the chambre_* sources do not hold yet."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--chamber",
            action="append",
            help=(
                "Chamber source(s) to update, comma-separated or repeated "
                f"(default: {', '.join(GENEVA_CHAMBER_SOURCES)})."
            ),
        )
        parser.add_argument(
            "--since",
            type=_iso_date,
            default=None,
            help=(
                "Read the records entscheidsuche scraped on or after this "
                "date (YYYY-MM-DD; default: the newest scrape date of the "
                "records earlier runs wrote, else the chamber's newest "
                "decision, minus --overlap-days)."
            ),
        )
        parser.add_argument(
            "--overlap-days",
            type=_non_negative_int,
            default=_DEFAULT_OVERLAP_DAYS,
            help=(
                "Days before the newest scrape date to read again, for records "
                "indexed upstream after they were scraped (default "
                f"{_DEFAULT_OVERLAP_DAYS})."
            ),
        )
        parser.add_argument(
            "--limit",
            type=_non_negative_int,
            default=0,
            help="Add at most this many decisions per chamber (0: no limit).",
        )
        parser.add_argument(
            "--batch-size",
            type=_positive_int,
            default=_DEFAULT_BATCH_SIZE,
            help=f"Records per upstream page (default {_DEFAULT_BATCH_SIZE}).",
        )
        parser.add_argument(
            "--delay",
            type=_non_negative_float,
            default=_DEFAULT_DELAY_S,
            help=(
                "Seconds between upstream requests "
                f"(default {_DEFAULT_DELAY_S})."
            ),
        )
        parser.add_argument(
            "--max-failures",
            type=_non_negative_int,
            default=0,
            help="Failed writes tolerated before exiting non-zero (default 0).",
        )
        parser.add_argument(
            "--source-url",
            default=DEFAULT_SOURCE_URL,
            help=f"entscheidsuche search endpoint (default {DEFAULT_SOURCE_URL}).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help=(
                "Read and compare, write nothing: per entscheidsuche chamber, "
                "how many decisions are present (and in which collection) "
                "and how many would be added."
            ),
        )

    def _client(self) -> Any:
        from elasticsearch import Elasticsearch

        return Elasticsearch(
            [getattr(settings, "ES_HOST_URL", "")],
            basic_auth=(
                getattr(settings, "ES_USERNAME", ""),
                getattr(settings, "ES_PASSWORD", ""),
            ),
            verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
            request_timeout=_REQUEST_TIMEOUT_S,
        )

    def _chambers(self, values: list[str] | None) -> list[str]:
        wanted = [
            name.strip()
            for value in values or []
            for name in value.split(",")
            if name.strip()
        ]
        unknown = sorted(set(wanted) - set(GENEVA_CHAMBER_SOURCES))
        if unknown:
            raise CommandError(
                f"Unknown chamber(s): {', '.join(unknown)}; expected "
                f"{', '.join(GENEVA_CHAMBER_SOURCES)}."
            )
        return list(dict.fromkeys(wanted)) or list(GENEVA_CHAMBER_SOURCES)

    def handle(self, *args: Any, **options: Any) -> None:
        from elasticsearch import ApiError, TransportError

        chambers = self._chambers(options["chamber"])
        client = self._client()
        if not client.ping():
            raise CommandError(
                f"Elasticsearch is not reachable at {settings.ES_HOST_URL}."
            )
        session = source_session()
        failures: list[str] = []
        for chamber in chambers:
            run = ChamberRun(chamber)
            try:
                self._update(run, client, session, options)
            except (
                requests.RequestException,
                SourceQueryError,
                UpdateIndexError,
                ApiError,
                TransportError,
            ) as error:
                failures.append(f"{chamber}: {error}")
                self.stderr.write(f"{chamber}: update failed: {error}")
                self._report(run, options["dry_run"])
                continue
            self._report(run, options["dry_run"])
            if run.failed > options["max_failures"]:
                failures.append(
                    f"{chamber}: {run.failed} write(s) failed "
                    f"(--max-failures {options['max_failures']})"
                )
        if failures:
            raise CommandError(
                f"{len(failures)} problem(s): " + "; ".join(failures)
            )

    def _since(
        self, client: Any, chamber: str, options: dict[str, Any]
    ) -> datetime.date | None:
        if options["since"] is not None:
            return options["since"]
        return start_date(client, chamber, options["overlap_days"])

    def _update(
        self,
        run: ChamberRun,
        client: Any,
        session: requests.Session,
        options: dict[str, Any],
    ) -> None:
        feeds = feeds_of(run.chamber)
        run.feeds = {feed.code: FeedStats() for feed in feeds}
        target = write_target(client, run.chamber)
        run.since = self._since(client, run.chamber, options)
        throttle = Throttle(options["delay"])
        records = iter_decisions(
            session,
            options["source_url"].rstrip("/") + "/_search",
            feed_query(feeds, run.since),
            batch_size=options["batch_size"],
            verify=True,
            stats=run.upstream,
            throttle=throttle,
        )

        def fetch(url: str) -> str | None:
            return fetch_full_text(
                session, url, verify=True, throttle=throttle
            )

        documents = self._new_documents(
            records, feeds, client, run, options, fetch
        )
        if options["dry_run"]:
            for document in documents:
                if run.indexed < _PREVIEWS:
                    self.stdout.write(
                        f"  would add {document['record_key']}: "
                        f"{document['citation']} of "
                        f"{document['decision_date']} "
                        f"({document['collector_name']})"
                    )
                run.indexed += 1
            return
        with writable(client, target.index):
            self._write(client, target, documents, run)
            client.indices.refresh(index=target.index)

    def _new_documents(
        self,
        records: Iterator[dict[str, Any]],
        feeds: tuple[GenevaFeed, ...],
        client: Any,
        run: ChamberRun,
        options: dict[str, Any],
        fetch: Any,
    ) -> Iterator[dict[str, Any]]:
        """The documents of ``records`` the chamber does not hold yet."""
        written: dict[str, frozenset[str]] = {}
        added = 0
        for batch in iter_batches(records, options["batch_size"]):
            mapped: list[
                tuple[dict[str, Any], GenevaFeed, dict[str, Any]]
            ] = []
            for record in batch:
                feed = feed_for_record(record, feeds)
                if feed is None:
                    continue
                stats = run.feeds[feed.code]
                stats.seen += 1
                document = chamber_document(record, feed)
                if document is None:
                    stats.without_text += 1
                    continue
                mapped.append((record, feed, document))
            present = present_records(
                client, run.chamber, [document for _, _, document in mapped]
            )
            for record, feed, document in mapped:
                stats = run.feeds[feed.code]
                holder = present.get(document["record_key"])
                keys = document_keys(document)
                if holder is None and any(
                    same_decision(keys, written[key])
                    for key in keys
                    if key in written
                ):
                    holder = "this run"
                refresh = holder in (TO_REFRESH, TO_RENUMBER)
                if holder is not None and not refresh:
                    stats.present[holder or "?"] += 1
                    continue
                if document["truncated"]:
                    document = complete_text(
                        document,
                        lambda text, record=record, feed=feed: (
                            chamber_document(record, feed, full_text=text)
                        ),
                        fetch,
                    )
                    if not document["truncated"]:
                        stats.full_text += 1
                if document["truncated"] and holder == TO_RENUMBER:
                    # Held whole: a cut text never replaces it.
                    stats.present[EARLIER_RUN] += 1
                    stats.kept_full += 1
                    continue
                if document["truncated"]:
                    stats.truncated += 1
                for key in keys:
                    written[key] = keys
                if refresh:
                    stats.present[EARLIER_RUN] += 1
                    stats.refreshed += 1
                    yield document
                    continue
                if not document["decision_type"]:
                    stats.without_number += 1
                stats.new += 1
                added += 1
                yield document
                if options["limit"] and added >= options["limit"]:
                    run.limited = True
                    return

    def _write(
        self,
        client: Any,
        target: WriteTarget,
        documents: Iterator[dict[str, Any]],
        run: ChamberRun,
    ) -> None:
        written, failed = bulk_write(
            client,
            target.name,
            documents,
            chunk_size=_BULK_SIZE,
            on_failure=lambda item: logger.warning(
                "Bulk index action failed: %s", item
            ),
            require_alias=target.through_alias,
        )
        run.indexed += written
        run.failed += failed

    def _report(self, run: ChamberRun, dry_run: bool) -> None:
        since = run.since.isoformat() if run.since else "-"
        verb = "would add" if dry_run else "added"
        for code, stats in run.feeds.items():
            if not stats.seen:
                continue
            present = sum(stats.present.values())
            holders = ", ".join(
                f"{holder} {count}"
                for holder, count in stats.present.most_common()
            )
            self.stdout.write(
                f"  {code} -> {run.chamber}: {stats.seen} read, "
                f"{present} present"
                + (f" ({holders})" if holders else "")
                + f", {stats.new} new ({stats.without_number} without "
                f"decision number)"
                + (f", {stats.refreshed} refreshed" if stats.refreshed else "")
                + f", {stats.without_text} without text"
                + (
                    f", full text downloaded for {stats.full_text}, "
                    f"{stats.truncated} left truncated"
                    if stats.full_text or stats.truncated
                    else ""
                )
                + (
                    f", {stats.kept_full} kept with their indexed full text"
                    if stats.kept_full
                    else ""
                )
                + "."
            )
        line = (
            f"{run.chamber}: since {since}, {run.upstream.matching} on "
            f"entscheidsuche, {verb} {run.indexed}"
            + (f", {run.failed} failed" if run.failed else "")
            + (" (--limit reached)" if run.limited else "")
            + "."
        )
        self.stdout.write(
            self.style.WARNING(line)
            if run.failed
            else self.style.SUCCESS(line)
        )
