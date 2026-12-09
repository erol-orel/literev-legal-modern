"""Keep the entscheidsuche.ch sources current, by scrape date.

For each selected source (``--source``, ``--canton``, ``--level``, ``--all``,
as for ``import_entscheidsuche``), reads the records entscheidsuche scraped
since the source was last updated and writes the ones its index lacks, in
the importer's document shape, under their ``record_key``:

1. **Where to start.** ``--since``, else the source's high-water mark less
   ``--overlap-days`` (14): the newest of the indexed documents'
   ``scraped_at`` and the newest scrape date a complete run listed (kept in
   the index's ``_meta``), else, before any scrape date is known, the newest
   decision. Records decided since the newest decision held (less the same
   overlap) are read too, whatever their scrape date: entscheidsuche stamps
   44 % of its records with the placeholder scrape date ``2023-01-01``.
   Reading by scrape date, not decision date, finds a decision published
   months after it was taken the week it appears.
2. **Listing** (one light request per 1,000 records: id and scrape date
   only): which records the index does not hold, or holds with a text cut
   upstream (``truncated``). entscheidsuche re-scrapes whole courts in waves
   (tens of thousands of records a week); those records are only listed,
   not downloaded, unless ``--refresh-rescraped``.
3. **Reading** the records to write, 100 per request, mapped with
   ``map_hit`` like the importer; a text cut at 100,000 characters is
   completed from the original document (HTML or PDF) when it downloads.
4. **Writing** into the one index behind the source's alias, oldest scraped
   first, so an interrupted run resumes when run again. A source without an
   index is skipped with a message: the update never creates one (import it
   first with ``import_entscheidsuche``).

Requests to entscheidsuche, a volunteer service, are spaced by ``--delay``
seconds (0.5) across all sources and identify themselves like the importer
(``literev-legal-importer/1.0``, plus ``ENTSCHEIDSUCHE_CONTACT_URL``); after
three sources in a row fail upstream the run stops. The Geneva chambers
(``chambre_*``) are updated by ``update_geneva_chambers``.

Examples
--------
What a run would read, per source, without downloading or writing::

    python manage.py update_entscheidsuche --all --dry-run

Weekly, every source (a cron line is in
``docs/federal-court-integration.md``)::

    python manage.py update_entscheidsuche --all

One court, from a given scrape date::

    python manage.py update_entscheidsuche --source vd_tc --since 2026-01-01

The command exits with an error when more sources failed and documents were
rejected than ``--max-failures`` allows (default 0), or when the run stopped
because entscheidsuche kept failing.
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
from django.utils import timezone

from literev.libs.entscheidsuche import (
    DEFAULT_SOURCE_URL,
    EntscheidsucheCourt,
    map_hit,
)
from literev.libs.entscheidsuche_update import (
    LISTING_FIELDS,
    UpdateIndexError,
    bulk_write,
    held_records,
    ids_query,
    iso_day,
    needs_reading,
    newest_decision,
    record_mark,
    scrape_query,
    start_date,
    update_mark,
    writable,
    write_index,
)
from literev.libs.geneva_update import GENEVA_CHAMBER_SOURCES
from literev.management.commands.import_entscheidsuche import (
    CourtStats,
    SourceQueryError,
    Throttle,
    _iso_date,
    _non_negative_float,
    _non_negative_int,
    _positive_int,
    _split,
    complete_text,
    fetch_full_text,
    iter_decisions,
    select_courts,
    source_session,
)
from lr_search import alias_state, iter_batches

logger = logging.getLogger(__name__)

_DEFAULT_OVERLAP_DAYS = 14
_DEFAULT_BATCH_SIZE = 100
_DEFAULT_LIST_SIZE = 1000
_DEFAULT_DELAY_S = 0.5
_REQUEST_TIMEOUT_S = 120
_PREVIEWS = 3
# Sources failing upstream in a row before the run stops.
_UNAVAILABLE_AFTER = 3


@dataclass(slots=True)
class SourceRun:
    """One source's update."""

    source: str
    since: datetime.date | None = None
    decided_since: datetime.date | None = None
    listing: CourtStats = field(default_factory=CourtStats)
    reading: CourtStats = field(default_factory=CourtStats)
    held: int = 0
    to_read: collections.Counter[str] = field(
        default_factory=collections.Counter
    )
    scraped_through: datetime.date | None = None
    new: int = 0
    updated: int = 0
    without_text: int = 0
    full_text: int = 0
    truncated: int = 0
    unchanged_truncated: int = 0
    missing: int = 0
    written: int = 0
    failed: int = 0
    limited: bool = False
    skipped: str = ""
    error: str = ""
    previews: list[str] = field(default_factory=list)


class Command(BaseCommand):
    help = (
        "Add to the entscheidsuche.ch sources the decisions scraped since "
        "their last update (by scrape date, polite, resumable)."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--source",
            action="append",
            help="Source key(s) to update, comma-separated or repeated.",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Update every registered entscheidsuche source.",
        )
        parser.add_argument(
            "--canton",
            action="append",
            help=(
                "Update every registered source of these cantons "
                "(comma-separated or repeated; CH = federal)."
            ),
        )
        parser.add_argument(
            "--level",
            choices=("federal", "cantonal", "administrative", "arbitration"),
            help="Update every registered source of this level.",
        )
        parser.add_argument(
            "--since",
            type=_iso_date,
            default=None,
            help=(
                "Read the records scraped on or after this date (YYYY-MM-DD) "
                "for every selected source (default: each source's "
                "high-water mark less --overlap-days)."
            ),
        )
        parser.add_argument(
            "--overlap-days",
            type=_non_negative_int,
            default=_DEFAULT_OVERLAP_DAYS,
            help=(
                "Days before the high-water mark (and before the newest "
                "decision held) read again, for records entscheidsuche "
                f"indexes after it scraped them (default {_DEFAULT_OVERLAP_DAYS})."
            ),
        )
        parser.add_argument(
            "--refresh-rescraped",
            action="store_true",
            help=(
                "Also download the indexed records entscheidsuche scraped "
                "again since they were indexed (whole courts at a time: "
                "costly)."
            ),
        )
        parser.add_argument(
            "--limit",
            type=_non_negative_int,
            default=0,
            help="Read at most this many records per source (0: no limit).",
        )
        parser.add_argument(
            "--batch-size",
            type=_positive_int,
            default=_DEFAULT_BATCH_SIZE,
            help=(
                "Records downloaded per request, and documents per write "
                f"(default {_DEFAULT_BATCH_SIZE})."
            ),
        )
        parser.add_argument(
            "--list-size",
            type=_positive_int,
            default=_DEFAULT_LIST_SIZE,
            help=(
                "Records per listing request (id and scrape date only; "
                f"default {_DEFAULT_LIST_SIZE})."
            ),
        )
        parser.add_argument(
            "--delay",
            type=_non_negative_float,
            default=_DEFAULT_DELAY_S,
            help=(
                "Seconds between requests to entscheidsuche, across all "
                f"sources (default {_DEFAULT_DELAY_S})."
            ),
        )
        parser.add_argument(
            "--max-failures",
            type=_non_negative_int,
            default=0,
            help=(
                "Failed sources plus rejected documents tolerated before "
                "exiting non-zero (default 0)."
            ),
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
                "List and compare, download and write nothing: per source, "
                "how many records are listed, already indexed and would be "
                "read."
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

    def _courts(self, options: dict[str, Any]) -> list[EntscheidsucheCourt]:
        sources = _split(options["source"])
        cantons = _split(options["canton"])
        if not (sources or cantons or options["level"] or options["all"]):
            raise CommandError(
                "Choose the sources to update: --source, --canton, --level "
                "or --all."
            )
        chambers = [key for key in sources if key in GENEVA_CHAMBER_SOURCES]
        if chambers:
            raise CommandError(
                f"{', '.join(chambers)}: the Geneva chambers are updated by "
                "update_geneva_chambers."
            )
        try:
            return select_courts(
                sources=sources,
                cantons=cantons,
                level=options["level"] or "",
                every=options["all"],
            )
        except ValueError as error:
            raise CommandError(str(error)) from error

    def handle(self, *args: Any, **options: Any) -> None:
        from elasticsearch import ApiError, TransportError

        courts = self._courts(options)
        client = self._client()
        if not client.ping():
            raise CommandError(
                f"Elasticsearch is not reachable at {settings.ES_HOST_URL}."
            )
        session = source_session()
        # One pace for every request of the run, whatever the source.
        throttle = Throttle(options["delay"])
        dry_run: bool = options["dry_run"]
        self.stdout.write(
            f"Updating {len(courts)} source(s) from entscheidsuche.ch "
            f"(overlap {options['overlap_days']} days, "
            f"{options['delay']} s between requests"
            + (", dry run" if dry_run else "")
            + ")."
        )
        runs: list[SourceRun] = []
        in_a_row = 0
        stopped = ""
        for court in courts:
            run = SourceRun(court.source)
            runs.append(run)
            try:
                self._update(court, run, client, session, throttle, options)
            except (requests.RequestException, SourceQueryError) as error:
                run.error = f"entscheidsuche: {error}"
                in_a_row += 1
            except (UpdateIndexError, ApiError, TransportError) as error:
                run.error = str(error)
                in_a_row = 0
            else:
                in_a_row = 0
            self._report(run, dry_run)
            if in_a_row >= _UNAVAILABLE_AFTER:
                stopped = (
                    f"entscheidsuche failed for {in_a_row} sources in a row; "
                    f"stopped before the other {len(courts) - len(runs)}. "
                    "Run again later: each source resumes from its mark."
                )
                self.stderr.write(stopped)
                break
        self._summary(runs, throttle, dry_run)
        problems = [f"{run.source}: {run.error}" for run in runs if run.error]
        failed_writes = sum(run.failed for run in runs)
        if failed_writes:
            problems.append(f"{failed_writes} document(s) rejected")
        failures = sum(bool(run.error) for run in runs) + failed_writes
        if stopped or failures > options["max_failures"]:
            raise CommandError(
                (f"{stopped} " if stopped else "")
                + f"{len(problems)} problem(s) "
                f"(--max-failures {options['max_failures']}): "
                + "; ".join(problems)
            )

    def _update(
        self,
        court: EntscheidsucheCourt,
        run: SourceRun,
        client: Any,
        session: requests.Session,
        throttle: Throttle,
        options: dict[str, Any],
    ) -> None:
        if not alias_state(client, court.source).exists:
            run.skipped = (
                "no index; import it first with import_entscheidsuche "
                f"--source {court.source}"
            )
            return
        index = write_index(client, court.source)
        overlap = datetime.timedelta(days=options["overlap_days"])
        run.since = options["since"] or start_date(
            client,
            index,
            options["overlap_days"],
            mark=update_mark(client, index),
        )
        newest = newest_decision(client, index)
        run.decided_since = newest - overlap if newest else None
        search_url = options["source_url"].rstrip("/") + "/_search"
        listing = iter_decisions(
            session,
            search_url,
            scrape_query(
                court.es_filter(),
                run.since,
                decided_since=run.decided_since,
            ),
            batch_size=options["list_size"],
            verify=True,
            stats=run.listing,
            throttle=throttle,
            fields=LISTING_FIELDS,
            stop_at_total=True,
        )
        wanted = self._to_read(listing, client, index, run, options)
        if options["dry_run"]:
            for record_key, reason in wanted:
                if len(run.previews) < _PREVIEWS:
                    run.previews.append(f"would read {record_key} ({reason})")
            return

        def fetch(url: str) -> str | None:
            return fetch_full_text(
                session, url, verify=True, throttle=throttle
            )

        documents = self._documents(
            wanted, court, run, session, search_url, throttle, fetch, options
        )
        with writable(client, index):
            run.written, run.failed = bulk_write(
                client,
                index,
                documents,
                chunk_size=options["batch_size"],
                on_failure=lambda item: logger.warning(
                    "Bulk index action failed: %s", item
                ),
            )
            if run.written:
                client.indices.refresh(index=index)
            complete = not (run.limited or run.failed or run.missing)
            if complete and run.scraped_through is not None:
                record_mark(client, index, run.scraped_through)

    def _to_read(
        self,
        listing: Iterator[dict[str, Any]],
        client: Any,
        index: str,
        run: SourceRun,
        options: dict[str, Any],
    ) -> Iterator[tuple[str, str]]:
        """The listed records to download, with the reason, in order."""
        today = timezone.localdate()
        limit: int = options["limit"]
        for page in iter_batches(listing, options["list_size"]):
            keys = [str(record.get("id") or "") for record in page]
            held = held_records(client, index, [key for key in keys if key])
            for key, record in zip(keys, page):
                scraped = iso_day(record.get("scrapedate"))
                if scraped and scraped <= today:
                    run.scraped_through = max(
                        scraped, run.scraped_through or scraped
                    )
                if not key:
                    continue
                reason = needs_reading(
                    held.get(key),
                    record,
                    rescraped=options["refresh_rescraped"],
                )
                if not reason:
                    run.held += 1
                    continue
                run.to_read[reason] += 1
                yield key, reason
                if limit and sum(run.to_read.values()) >= limit:
                    run.limited = True
                    return

    def _documents(
        self,
        wanted: Iterator[tuple[str, str]],
        court: EntscheidsucheCourt,
        run: SourceRun,
        session: requests.Session,
        search_url: str,
        throttle: Throttle,
        fetch: Any,
        options: dict[str, Any],
    ) -> Iterator[dict[str, Any]]:
        """Download the ``wanted`` records and map them for writing."""
        for chunk in iter_batches(wanted, options["batch_size"]):
            reasons = dict(chunk)
            returned: set[str] = set()
            records = iter_decisions(
                session,
                search_url,
                ids_query(court.es_filter(), list(reasons)),
                batch_size=options["batch_size"],
                verify=True,
                stats=run.reading,
                throttle=throttle,
                stop_at_total=True,
            )
            for record in records:
                key = str(record.get("id") or "")
                returned.add(key)
                reason = reasons.get(key, "new")
                document = map_hit(
                    record, collector_name=court.source, court=court
                )
                if document is None:
                    run.without_text += 1
                    continue
                if document["truncated"]:
                    document = complete_text(
                        document,
                        lambda text, record=record: map_hit(
                            record,
                            collector_name=court.source,
                            court=court,
                            full_text=text,
                        ),
                        fetch,
                    )
                    if not document["truncated"]:
                        run.full_text += 1
                    elif reason == "truncated":
                        # Indexed cut already, and the original still does
                        # not download: nothing new to write.
                        run.unchanged_truncated += 1
                        continue
                    else:
                        run.truncated += 1
                if reason == "new":
                    run.new += 1
                else:
                    run.updated += 1
                yield document
            run.missing += len(set(reasons) - returned)

    def _report(self, run: SourceRun, dry_run: bool) -> None:
        if run.skipped:
            self.stdout.write(f"{run.source}: skipped, {run.skipped}.")
            return
        since = run.since.isoformat() if run.since else "-"
        window = f"since {since}" + (
            f", decided since {run.decided_since.isoformat()}"
            if run.decided_since
            else ""
        )
        listed = f"{run.listing.seen} listed, {run.held} already indexed"
        reasons = ", ".join(
            f"{count} {reason}" for reason, count in run.to_read.most_common()
        )
        if dry_run:
            line = (
                f"{run.source}: {window}: {listed}, would read "
                f"{sum(run.to_read.values())}"
                + (f" ({reasons})" if reasons else "")
            )
        else:
            line = (
                f"{run.source}: {window}: {listed}; {run.new} new, "
                f"{run.updated} updated, {run.without_text} skipped without "
                f"text"
                + (
                    f", full text downloaded for {run.full_text}, "
                    f"{run.truncated + run.unchanged_truncated} left "
                    "truncated"
                    if run.full_text
                    or run.truncated
                    or run.unchanged_truncated
                    else ""
                )
                + f", {run.failed} failed"
                + (
                    f", {run.missing} listed but not returned (read again "
                    "next run)"
                    if run.missing
                    else ""
                )
            )
        line += " (--limit reached)." if run.limited else "."
        if run.error:
            self.stdout.write(self.style.WARNING(line))
            self.stderr.write(f"{run.source}: update failed: {run.error}")
        elif run.failed or run.missing:
            self.stdout.write(self.style.WARNING(line))
        else:
            self.stdout.write(self.style.SUCCESS(line))
        for preview in run.previews:
            self.stdout.write(f"  {preview}")
        if (
            not run.error
            and not run.limited
            and run.listing.seen != run.listing.matching
        ):
            self.stderr.write(
                f"{run.source}: warning: entscheidsuche reported "
                f"{run.listing.matching} matching records but listed "
                f"{run.listing.seen}."
            )

    def _summary(
        self, runs: list[SourceRun], throttle: Throttle, dry_run: bool
    ) -> None:
        done = [run for run in runs if not run.skipped and not run.error]
        skipped = sum(bool(run.skipped) for run in runs)
        failed = sum(bool(run.error) for run in runs)
        if dry_run:
            totals = (
                f"{sum(run.listing.seen for run in done)} listed, "
                f"{sum(sum(run.to_read.values()) for run in done)} would "
                "be read"
            )
        else:
            totals = (
                f"{sum(run.new for run in done)} new, "
                f"{sum(run.updated for run in done)} updated, "
                f"{sum(run.without_text for run in done)} skipped without "
                f"text, {sum(run.failed for run in runs)} failed"
            )
        line = (
            f"{len(runs)} source(s): {len(done)} checked, {skipped} skipped "
            f"(no index), {failed} failed; {totals}; "
            f"{throttle.calls} requests to entscheidsuche, "
            f"{sum(run.listing.seen + run.reading.seen for run in runs)} "
            "records received."
        )
        self.stdout.write(
            self.style.WARNING(line) if failed else self.style.SUCCESS(line)
        )
