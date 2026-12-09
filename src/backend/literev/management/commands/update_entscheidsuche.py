"""Keep the entscheidsuche.ch sources current, by scrape date.

For each selected source (``--source``, ``--canton``, ``--level``, ``--all``,
as for ``import_entscheidsuche``), reads the records entscheidsuche scraped
since the source was last updated and writes the ones its index lacks, in
the importer's document shape, under their ``record_key``:

1. **Where to start.** ``--since``, else the source's high-water mark less
   ``--overlap-days`` (14). The mark is kept in the index mapping's
   ``_meta``: the newest real scrape date a run listed from its default
   start (never moved back, nor by a run with a later ``--since``), seeded
   on the first run from the newest real ``scraped_at`` the index holds (or,
   with none, its newest decision). Once seeded, no other writer moves it:
   an import that writes recent decisions does not shorten the next update.
   A listing that ends before the count entscheidsuche gave leaves it too
   (and fails the source). Records decided
   since the newest decision held (less the same overlap) are read too,
   whatever their scrape date: entscheidsuche stamps 44 % of its records
   with the placeholder scrape date ``2023-01-01``, which never counts as a
   scrape date. Reading by scrape date, not decision date, finds a decision
   published months after it was taken the week it appears.
2. **Listing** (one light request per 1,000 records: id, scrape and decision
   dates only): which records the index does not hold, or holds with a text
   cut upstream whose original is due again (every 28 days, three tries in
   all). entscheidsuche re-scrapes whole courts in waves (tens of thousands
   of records a week); those records are only listed, not downloaded,
   unless ``--refresh-rescraped``.
3. **Reading** the records to write, 100 per request, mapped with
   ``map_hit`` like the importer; a text cut at 100,000 characters is
   completed from the original document (HTML or PDF) when it downloads,
   and a full text already indexed is never replaced by a cut one. An id
   listed twice is read once, in its newest scrape.
   Records that failed (rejected, or listed but not returned) are kept in
   ``_meta`` by id, with their scrape date, and read again by id by the
   next runs, at most three, then given up: named in the output with the
   ``--since`` that lists them again, kept in ``_meta`` (the latest 20),
   no longer read nor counted when listed again, unless entscheidsuche
   scraped them again since (read again) or they were indexed whole
   meanwhile (off the list). More than 100 failing in one run are not all
   kept by id: the others hold the listing back instead (a floor in
   ``_meta``: their oldest real scrape date, else their oldest decision
   date for the decided window) until a run from it reads them all. A read
   by id that ends before entscheidsuche's count is an upstream glitch, like
   a short listing: the source fails, the mark stays, and its records are
   read again next run without a failed run counted.
   ``--forget-retries`` clears the retries, the given-up list and the floor
   by hand.
4. **Writing** through the source's alias (``require_alias``: a rebuild
   swapping it meanwhile is written into, never re-created), oldest scraped
   first, so an interrupted run resumes when run again. A source without an
   index is skipped with a message: the update never creates one (import it
   first with ``import_entscheidsuche``).

One run at a time: every run that writes (an update, a baseline,
``--since``, ``--forget-retries``) takes an exclusive lock on
``LITEREV_CACHE_DIR/locks/update_entscheidsuche.lock`` without waiting, and
exits with an error naming the lock file (and the process holding it) when
another run holds it. A dry run writes nothing and reads without the lock.
Each save also re-reads ``_meta`` first and keeps the records to read again
and the given-up records the run did not touch (runs from hosts that do not
share the lock file).

Requests to entscheidsuche, a volunteer service, are spaced by ``--delay``
seconds (0.5) across all sources and identify themselves like the importer
(``literev-legal-importer/1.0``, plus ``ENTSCHEIDSUCHE_CONTACT_URL``); after
three sources in a row fail upstream the run stops. The Geneva chambers
(``chambre_*``) are updated by ``update_geneva_chambers``.

Examples
--------
What a run would read, per source, without downloading or writing::

    python manage.py update_entscheidsuche --all --dry-run

The first run on a deployment, from a sound baseline (every record listed
once; ``baseline_completed`` is recorded per source when it finishes), then
weekly (a cron line is in ``docs/federal-court-integration.md``)::

    python manage.py update_entscheidsuche --all --since 2023-01-01
    python manage.py update_entscheidsuche --all

The command exits with an error when failed sources, short listings or
reads, rejected documents and records listed but not returned exceed
``--max-failures`` (default 0; a record given up after its last retry is
not counted), or when the run stopped because entscheidsuche kept failing.
"""

from __future__ import annotations

import collections
import dataclasses
import datetime
import fcntl
import logging
import os

from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, NamedTuple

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
    PLACEHOLDER_SCRAPE_DATE,
    RETRY_RUNS,
    Floor,
    Retry,
    UpdateIndexError,
    UpdateState,
    WriteTarget,
    bulk_write,
    earliest,
    floor_of,
    held_records,
    ids_query,
    iso_day,
    keep_failed,
    needs_reading,
    newest_decision,
    newest_scraped,
    real_scrape_day,
    save_update_state,
    scrape_query,
    still_behind,
    update_state,
    writable,
    write_target,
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
# Record keys, or sources, printed in one list.
_LISTED = 20
# Sources failing upstream in a row before the run stops.
_UNAVAILABLE_AFTER = 3
#: The lock of the runs that write, under ``LITEREV_CACHE_DIR``.
LOCK_FILE = Path("locks") / "update_entscheidsuche.lock"


@contextmanager
def update_lock() -> Iterator[Path]:
    """Hold the update's lock for the run, or refuse to start.

    Two runs at once would each write back the records to read again as
    they read them at their start. The lock is an exclusive ``flock`` on
    :data:`LOCK_FILE` under ``LITEREV_CACHE_DIR``, taken without waiting and
    released when the run ends, however it ends (the kernel releases it when
    the process dies). The file names the process holding it.

    Raises
    ------
    CommandError
        When another run holds the lock, the lock file cannot be opened, or
        ``LITEREV_CACHE_DIR`` is not an absolute path (empty in ``.env``, it
        reads as the working directory, which the containers do not share).
    """
    cache = Path(settings.LITEREV_CACHE_DIR)
    if not cache.is_absolute():
        raise CommandError(
            f"LITEREV_CACHE_DIR is {str(settings.LITEREV_CACHE_DIR)!r}, not an "
            "absolute path: the update's lock must be on the cache volume "
            "the app containers share. Set it in .env, or remove the empty "
            "line to keep the image's default."
        )
    path = cache / LOCK_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("a+", encoding="utf-8")
    except OSError as error:
        raise CommandError(
            f"cannot open the lock file {path}: {error}"
        ) from error
    with handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            handle.seek(0)
            holder = handle.read().strip()
            raise CommandError(
                f"another update_entscheidsuche run holds the lock {path}"
                + (f" ({holder})" if holder else "")
                + ": nothing was read or written; run again once it has "
                "finished."
            ) from error
        started = datetime.datetime.now(datetime.UTC).isoformat(
            timespec="seconds"
        )
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid {os.getpid()}, since {started}\n")
        handle.flush()
        try:
            yield path
        finally:
            handle.seek(0)
            handle.truncate()
            handle.flush()
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _floor_text(
    since: datetime.date | None, decided: datetime.date | None
) -> str:
    """``scraped since …, decided since …`` (the parts that are set)."""
    return ", ".join(
        f"{what} since {day.isoformat()}"
        for what, day in (("scraped", since), ("decided", decided))
        if day is not None
    )


class Wanted(NamedTuple):
    """A record to download."""

    record_key: str
    reason: str
    held: dict[str, Any] | None
    # A record that failed in an earlier run, read again by its id.
    retry: bool = False


@dataclass(slots=True)
class SourceRun:
    """One source's update."""

    source: str
    since: datetime.date | None = None
    decided_since: datetime.date | None = None
    default_start: datetime.date | None = None
    listing: CourtStats = field(default_factory=CourtStats)
    reading: CourtStats = field(default_factory=CourtStats)
    held: int = 0
    cut_waiting: int = 0
    to_read: collections.Counter[str] = field(
        default_factory=collections.Counter
    )
    # record_key → scrape and decision dates of the listed records to
    # read: the order and the floor of those that fail.
    dates: dict[str, str] = field(default_factory=dict)
    decided: dict[str, str] = field(default_factory=dict)
    # Records rejected or listed but not returned in this run.
    problems: set[str] = field(default_factory=set)
    # Records not returned by a read by id that ended short (no failed run
    # counted), and the reads that ended short.
    unread: set[str] = field(default_factory=set)
    short_reads: int = 0
    # Records of earlier runs read again by id, and those held meanwhile.
    retried: set[str] = field(default_factory=set)
    settled: set[str] = field(default_factory=set)
    # Records given up after their last retry (not counted) and the
    # --since that lists them again; given-up records listed again and
    # passed over, scraped again since (read again), or indexed whole
    # meanwhile (off the list).
    given_up: list[str] = field(default_factory=list)
    given_up_floor: Floor = field(default_factory=Floor)
    passed_over: int = 0
    revived: set[str] = field(default_factory=set)
    given_up_held: set[str] = field(default_factory=set)
    # Failed records beyond the retries kept (counted): the floor of their
    # dates, the floor the run started from, and the one it saved.
    dropped: list[str] = field(default_factory=list)
    dropped_floor: Floor = field(default_factory=Floor)
    floor: Floor = field(default_factory=Floor)
    next_floor: Floor = field(default_factory=Floor)
    pending: int = 0
    scraped_through: datetime.date | None = None
    new: int = 0
    updated: int = 0
    without_text: int = 0
    full_text: int = 0
    truncated: int = 0
    kept_full: int = 0
    missing: int = 0
    written: int = 0
    failed: int = 0
    limited: bool = False
    mark_kept: bool = False
    # Why the listing, or a read by id, is incomplete (it ended before the
    # count), or "".
    short: str = ""
    short_read: str = ""
    # The day this run finished a baseline; whether the source has one.
    baseline: datetime.date | None = None
    has_baseline: bool = False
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
                "high-water mark less --overlap-days). A date after that "
                "default leaves the mark where it is."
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
                "Records per listing request (id and dates only; "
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
                "Failed sources, short listings, rejected documents and "
                "records listed but not returned tolerated before exiting "
                "non-zero (default 0); a record given up after its last "
                "retry is not counted."
            ),
        )
        parser.add_argument(
            "--forget-retries",
            action="store_true",
            help=(
                "Only clear the selected sources' records to read again "
                "(failed in earlier runs) and given-up list, then stop; "
                "with --dry-run, say what would be cleared."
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
        courts = self._courts(options)
        if options["dry_run"]:
            # A dry run writes nothing: it reads beside a running update.
            self._run(courts, options)
            return
        with update_lock():
            self._run(courts, options)

    def _run(
        self, courts: list[EntscheidsucheCourt], options: dict[str, Any]
    ) -> None:
        from elasticsearch import ApiError, TransportError

        client = self._client()
        if not client.ping():
            raise CommandError(
                f"Elasticsearch is not reachable at {settings.ES_HOST_URL}."
            )
        dry_run: bool = options["dry_run"]
        if options["forget_retries"]:
            self._forget(courts, client, dry_run)
            return
        session = source_session()
        # One pace for every request of the run, whatever the source.
        throttle = Throttle(options["delay"])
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
                # A source skipped without asking entscheidsuche anything
                # says nothing of whether it answers.
                if not run.skipped:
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
        problems += [f"{run.source}: {run.short}" for run in runs if run.short]
        problems += [
            f"{run.source}: {run.short_read}" for run in runs if run.short_read
        ]
        failed_writes = sum(run.failed for run in runs)
        if failed_writes:
            problems.append(f"{failed_writes} document(s) rejected")
        missing = sum(run.missing for run in runs)
        if missing:
            problems.append(f"{missing} record(s) listed but not returned")
        # A record given up after its last retry is reported, not counted:
        # it no longer fails the run week after week.
        given_up = sum(len(run.given_up) for run in runs)
        if given_up:
            problems.append(f"{given_up} given up, not counted")
        failures = sum(
            bool(run.error) + bool(run.short) + bool(run.short_read)
            for run in runs
        )
        failures += failed_writes + missing - given_up
        if stopped or failures > options["max_failures"]:
            raise CommandError(
                (f"{stopped} " if stopped else "")
                + f"{len(problems)} problem(s) "
                f"(--max-failures {options['max_failures']}): "
                + "; ".join(problems)
            )

    def _forget(
        self,
        courts: list[EntscheidsucheCourt],
        client: Any,
        dry_run: bool,
    ) -> None:
        """Clear the records to read again, the given-up list and the
        floor."""
        from elasticsearch import ApiError, TransportError

        failures: list[str] = []
        for court in courts:
            if not alias_state(client, court.source).exists:
                self.stdout.write(f"{court.source}: skipped, no index.")
                continue
            try:
                target = write_target(client, court.source)
                state = update_state(client, target.index)
                floor = _floor_text(state.dropped_since, state.dropped_decided)
                if not state.retries and not state.given_up and not floor:
                    self.stdout.write(f"{court.source}: nothing to forget.")
                    continue
                keys = ", ".join(sorted(state.retries))
                self.stdout.write(
                    f"{court.source}: "
                    + ("would forget " if dry_run else "forgot ")
                    + f"{len(state.retries)} record(s) to read again"
                    + (f" ({keys})" if keys else "")
                    + f", {len(state.given_up)} given up"
                    + (f" and the floor ({floor})" if floor else "")
                    + "."
                )
                if not dry_run:
                    # The mark and the baseline day are kept.
                    save_update_state(client, target.index, UpdateState())
            except (UpdateIndexError, ApiError, TransportError) as error:
                failures.append(f"{court.source}: {error}")
                self.stderr.write(f"{court.source}: {error}")
        if failures:
            raise CommandError(
                f"{len(failures)} problem(s): " + "; ".join(failures)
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
        target = write_target(client, court.source)
        today = timezone.localdate()
        state = self._start(client, target, run, options)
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
        wanted = self._to_read(
            listing, state, client, target.index, run, options, today
        )
        if options["dry_run"]:
            for item in wanted:
                if len(run.previews) < _PREVIEWS:
                    run.previews.append(
                        f"would read {item.record_key} "
                        f"({'retried' if item.retry else item.reason})"
                    )
            self._check_listing(run)
            return

        def fetch(url: str) -> str | None:
            return fetch_full_text(
                session, url, verify=True, throttle=throttle
            )

        def rejected(item: dict[str, Any]) -> None:
            logger.warning("Bulk index action failed: %s", item)
            # {"index": {"_id": …, "error": …}}
            for result in item.values():
                if isinstance(result, dict):
                    run.problems.add(str(result.get("_id")))

        documents = self._documents(
            wanted, court, run, session, search_url, throttle, fetch, options
        )
        with writable(client, target.index):
            run.written, run.failed = bulk_write(
                client,
                target.name,
                documents,
                chunk_size=options["batch_size"],
                on_failure=rejected,
                require_alias=target.through_alias,
            )
        if run.written:
            client.indices.refresh(index=target.name)
        self._check_listing(run)
        if run.short_reads:
            run.short_read = (
                f"{run.short_reads} read(s) by id ended before the count "
                f"entscheidsuche gave; the {len(run.unread)} record(s) not "
                "returned are read again next run, no failed run counted; "
                "the mark stays where it was"
            )
        if not still_behind(client, target):
            raise UpdateIndexError(
                f"'{target.name}' no longer points at {target.index} alone "
                "(rebuilt during the run?): its mark is left as it was; run "
                "again."
            )
        self._save(client, target, run, state, today)

    def _check_listing(self, run: SourceRun) -> None:
        """A listing that ended before entscheidsuche's count is short.

        ``iter_decisions`` stops at the first empty page: an upstream glitch
        would look like the end of the records. Such a run is treated like
        one stopped by ``--limit`` (the mark stays) and fails the source.
        """
        if not run.limited and run.listing.seen < run.listing.matching:
            run.short = (
                f"the listing ended after {run.listing.seen} of the "
                f"{run.listing.matching} records entscheidsuche counted; the "
                "mark stays where it was, run again"
            )

    def _start(
        self,
        client: Any,
        target: WriteTarget,
        run: SourceRun,
        options: dict[str, Any],
    ) -> UpdateState:
        """Set the run's windows; seed the mark on a first run."""
        state = update_state(client, target.index)
        run.has_baseline = state.baseline is not None
        overlap = datetime.timedelta(days=options["overlap_days"])
        mark = state.mark
        if mark is None:
            # First run: take what the index holds as read (the importer's
            # newest real scrape date), and keep it, so that no later write
            # (an import, a run with a later --since) moves it.
            mark = newest_scraped(client, target.index, real_only=True)
            if mark is not None and not options["dry_run"]:
                save_update_state(
                    client, target.index, dataclasses.replace(state, mark=mark)
                )
        newest = newest_decision(client, target.index)
        # Before any real scrape date, the newest decision stands in: a
        # decision is scraped after it is taken.
        base = mark or newest
        run.default_start = base - overlap if base else None
        # The floor of the failed records not kept by id holds both windows
        # back until a run from it reads them all.
        run.floor = Floor(state.dropped_since, state.dropped_decided)
        run.decided_since = earliest(
            newest - overlap if newest else None,
            state.dropped_since,
            state.dropped_decided,
        )
        run.since = options["since"] or earliest(
            run.default_start, state.dropped_since
        )
        if run.since is None:
            raise UpdateIndexError(
                "no dated decision to start from: give --since."
            )
        run.mark_kept = (
            options["since"] is not None
            and run.default_start is not None
            and options["since"] > run.default_start
        )
        return state

    def _save(
        self,
        client: Any,
        target: WriteTarget,
        run: SourceRun,
        state: UpdateState,
        today: datetime.date,
    ) -> None:
        """Move the mark, keep the records that failed to read them again
        by id (the others behind the floor), and the given-up ones.

        ``_meta`` is read again just before saving: the records to read
        again and the given-up records this run did not touch stay as
        another writer left them (a run from a host that does not share the
        lock), and the later mark wins.
        """
        current = update_state(client, target.index)
        retries = dict(current.retries)
        for key in run.settled:
            retries.pop(key, None)
        given_up: list[Retry] = []
        # A record a read that ended short did not return is not counted.
        for key in sorted(run.retried - run.unread):
            if key not in run.problems:
                retries.pop(key, None)
                continue
            before = state.retries.get(key, Retry(0))
            if before.runs + 1 > RETRY_RUNS:
                retries.pop(key, None)
                run.given_up.append(key)
                given_up.append(before)
            else:
                retries[key] = before._replace(runs=before.runs + 1)
        run.given_up_floor = floor_of(
            ((retry.scraped, "") for retry in given_up), today
        )
        run.dropped = keep_failed(
            retries,
            [
                (key, Retry(1, run.dates.get(key, "")))
                for key in run.problems - run.retried
            ]
            + [
                (key, Retry(0, run.dates.get(key, "")))
                for key in run.unread - run.retried
            ],
        )
        run.dropped_floor = floor_of(
            (
                (run.dates.get(key, ""), run.decided.get(key, ""))
                for key in run.dropped
            ),
            today,
        )
        run.pending = len(retries)
        complete = not (
            run.limited or run.mark_kept or run.short or run.short_read
        )
        self._next_floor(run, state, current, complete)
        if (
            complete
            and not run.dropped
            and run.since is not None
            and run.since <= PLACEHOLDER_SCRAPE_DATE
        ):
            # Every record was listed: the baseline run finished.
            run.baseline = today
            run.has_baseline = True
        day = today.isoformat()
        off = run.revived | run.given_up_held
        save_update_state(
            client,
            target.index,
            UpdateState(
                mark=run.scraped_through if complete else None,
                retries=retries,
                given_up=tuple(
                    entry for entry in current.given_up if entry[0] not in off
                )
                + tuple((key, day) for key in run.given_up),
                baseline=run.baseline,
                dropped_since=run.next_floor.since,
                dropped_decided=run.next_floor.decided,
            ),
        )

    def _next_floor(
        self,
        run: SourceRun,
        state: UpdateState,
        current: UpdateState,
        complete: bool,
    ) -> None:
        """The floor to save: lifted, or replaced by what this run left
        over, once a complete run listed from it; else the earliest of the
        held floor and this run's."""
        from_floor = state.dropped_since is None or (
            run.since is not None and run.since <= state.dropped_since
        )
        if complete and from_floor:
            # Every record owed since the floor was listed again: what is
            # left over is this run's.
            since, decided = run.dropped_floor.since, run.dropped_floor.decided
        else:
            since = earliest(state.dropped_since, run.dropped_floor.since)
            decided = earliest(
                state.dropped_decided, run.dropped_floor.decided
            )
        # A floor another writer moved meanwhile is kept, never lifted.
        if current.dropped_since != state.dropped_since:
            since = earliest(current.dropped_since, since)
        if current.dropped_decided != state.dropped_decided:
            decided = earliest(current.dropped_decided, decided)
        run.next_floor = Floor(since, decided)

    def _to_read(
        self,
        listing: Iterator[dict[str, Any]],
        state: UpdateState,
        client: Any,
        index: str,
        run: SourceRun,
        options: dict[str, Any],
        today: datetime.date,
    ) -> Iterator[Wanted]:
        """The records to download, with the reason, in order: first those
        that failed in earlier runs (by id), then the listed ones."""
        limit: int = options["limit"]
        # Each id once per run: an id listed twice upstream is read once
        # (the read by id returns its newest scrape).
        wanted: set[str] = set()
        given_up = dict(state.given_up)

        def enough() -> bool:
            if limit and sum(run.to_read.values()) >= limit:
                run.limited = True
            return run.limited

        retries = sorted(state.retries)
        held = held_records(client, index, sorted({*retries, *given_up}))
        for key in given_up:
            indexed = held.get(key)
            if indexed is not None and not indexed.get("truncated"):
                # Indexed whole meanwhile (an import, a rebuild).
                run.given_up_held.add(key)
        passed = set(given_up) - run.given_up_held
        for key in retries:
            wanted.add(key)
            reason = needs_reading(
                held.get(key), {}, rescraped=False, today=today
            )
            if not reason:
                run.settled.add(key)  # held meanwhile (an import, a rerun)
                continue
            run.to_read["retried"] += 1
            run.retried.add(key)
            yield Wanted(key, reason, held.get(key), retry=True)
            if enough():
                return
        for page in iter_batches(listing, options["list_size"]):
            keys = [str(record.get("id") or "") for record in page]
            for key, record in zip(keys, page):
                scraped = real_scrape_day(record.get("scrapedate"), today)
                since = iso_day(given_up.get(key))
                if key in passed and scraped and since and scraped > since:
                    # Scraped again since it was given up (corrected
                    # upstream?): read again.
                    passed.discard(key)
                    run.revived.add(key)
            held = held_records(
                client,
                index,
                [
                    key
                    for key in keys
                    if key and key not in wanted and key not in passed
                ],
            )
            for key, record in zip(keys, page):
                scraped = real_scrape_day(record.get("scrapedate"), today)
                if scraped:
                    run.scraped_through = max(
                        scraped, run.scraped_through or scraped
                    )
                if not key or key in wanted:
                    continue
                if key in passed:
                    run.passed_over += 1
                    continue
                indexed = held.get(key)
                reason = needs_reading(
                    indexed,
                    record,
                    rescraped=options["refresh_rescraped"],
                    today=today,
                )
                if not reason:
                    run.held += 1
                    if indexed and indexed.get("truncated"):
                        run.cut_waiting += 1
                    continue
                wanted.add(key)
                run.to_read[reason] += 1
                run.dates[key] = str(record.get("scrapedate") or "")
                run.decided[key] = str(record.get("date") or "")
                yield Wanted(key, reason, indexed)
                if enough():
                    return

    def _documents(
        self,
        wanted: Iterator[Wanted],
        court: EntscheidsucheCourt,
        run: SourceRun,
        session: requests.Session,
        search_url: str,
        throttle: Throttle,
        fetch: Any,
        options: dict[str, Any],
    ) -> Iterator[dict[str, Any]]:
        """Download the ``wanted`` records and map them for writing."""
        today = timezone.localdate().isoformat()
        for chunk in iter_batches(wanted, options["batch_size"]):
            items = {item.record_key: item for item in chunk}
            # Each read counts its own hits: the paging stops at its count.
            stats = CourtStats()
            returned: dict[str, dict[str, Any]] = {}
            for record in iter_decisions(
                session,
                search_url,
                ids_query(court.es_filter(), list(items)),
                batch_size=options["batch_size"],
                verify=True,
                stats=stats,
                throttle=throttle,
                stop_at_total=True,
            ):
                key = str(record.get("id") or "")
                if key in items:
                    # One id twice upstream: the newest scrape wins.
                    returned[key] = record
            run.reading.matching += stats.matching
            run.reading.seen += stats.seen
            lost = set(items) - set(returned)
            if stats.seen < stats.matching:
                # The paging stopped at an empty page before the count: an
                # upstream glitch, as for a listing that ends short. Its
                # records are not counted as failed; read again next run.
                run.short_reads += 1
                run.unread.update(lost)
            else:
                run.missing += len(lost)
                run.problems.update(lost)
            for key, record in returned.items():
                document = self._document(
                    record, items[key], court, run, fetch, today
                )
                if document is not None:
                    yield document

    def _document(
        self,
        record: dict[str, Any],
        item: Wanted,
        court: EntscheidsucheCourt,
        run: SourceRun,
        fetch: Any,
        today: str,
    ) -> dict[str, Any] | None:
        """The document to write for ``record``, or ``None``."""
        document = map_hit(record, collector_name=court.source, court=court)
        if document is None:
            run.without_text += 1
            return None
        if document["truncated"]:
            document = complete_text(
                document,
                lambda text: map_hit(
                    record,
                    collector_name=court.source,
                    court=court,
                    full_text=text,
                ),
                fetch,
            )
            if not document["truncated"]:
                run.full_text += 1
        if document["truncated"]:
            if item.held is not None and not item.held.get("truncated"):
                # Indexed whole: a cut text never replaces it.
                run.kept_full += 1
                return None
            attempts = 1
            if item.held is not None:
                previous = item.held.get("full_text_attempts")
                attempts = (previous if isinstance(previous, int) else 1) + 1
            document = {
                **document,
                "full_text_attempts": attempts,
                "full_text_attempted": today,
            }
            run.truncated += 1
            if item.reason == "new":
                run.new += 1
            return document
        if item.reason == "new":
            run.new += 1
        else:
            run.updated += 1
        return document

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
                    f"{run.truncated} left truncated"
                    if run.full_text or run.truncated
                    else ""
                )
                + (
                    f", {run.kept_full} kept with their indexed full text"
                    if run.kept_full
                    else ""
                )
                + f", {run.failed} failed"
                + (
                    f", {run.missing} listed but not returned"
                    if run.missing
                    else ""
                )
            )
        line += " (--limit reached)." if run.limited else "."
        if run.error:
            self.stdout.write(self.style.WARNING(line))
            self.stderr.write(f"{run.source}: update failed: {run.error}")
        elif run.failed or run.missing or run.short or run.short_read:
            self.stdout.write(self.style.WARNING(line))
        else:
            self.stdout.write(self.style.SUCCESS(line))
        for preview in run.previews:
            self.stdout.write(f"  {preview}")
        if run.cut_waiting:
            self.stdout.write(
                f"  {run.cut_waiting} cut text(s) indexed, original not due "
                "again yet (every 28 days, three tries in all)."
            )
        if run.error:
            return
        if run.short_read:
            self.stderr.write(f"{run.source}: {run.short_read}.")
        if run.short:
            self.stderr.write(f"{run.source}: {run.short}.")
        elif not run.limited and run.listing.seen > run.listing.matching:
            self.stderr.write(
                f"{run.source}: warning: entscheidsuche reported "
                f"{run.listing.matching} matching records but listed "
                f"{run.listing.seen}."
            )
        if dry_run:
            return
        if run.mark_kept:
            self.stdout.write(
                f"  --since is after the default start "
                f"{run.default_start}: the mark stays where it was."
            )
        self._report_retries(run)
        if run.baseline:
            self.stdout.write(
                f"  Baseline completed {run.baseline}: every record listed."
            )

    def _report_retries(self, run: SourceRun) -> None:
        """What became of the records that failed."""
        if run.retried or run.settled:
            indexed = len(run.retried - run.problems - run.unread)
            unread = len(run.retried & run.unread)
            self.stdout.write(
                f"  {len(run.retried) + len(run.settled)} record(s) that "
                f"failed before: {indexed + len(run.settled)} now indexed, "
                f"{len(run.retried & run.problems)} failed again"
                + (
                    f", {unread} not returned by a read that ended short"
                    if unread
                    else ""
                )
                + "."
            )
        if run.given_up:
            self._report_given_up(run)
        if run.passed_over:
            self.stdout.write(
                f"  {run.passed_over} given-up record(s) listed again and "
                "passed over (update_entscheidsuche --forget-retries reads "
                "them again)."
            )
        if run.revived:
            self.stdout.write(
                f"  {len(run.revived)} given-up record(s) scraped again since "
                "they were given up: off the list, read again."
            )
        if run.given_up_held:
            self.stdout.write(
                f"  {len(run.given_up_held)} given-up record(s) now indexed "
                "with their full text: off the list."
            )
        self._report_floor(run)
        if run.pending:
            self.stdout.write(
                f"  {run.pending} record(s) that failed (rejected or not "
                "returned) are read again by id next run."
            )

    def _report_given_up(self, run: SourceRun) -> None:
        """The records given up, and how to read them again."""
        shown = ", ".join(run.given_up[:_LISTED])
        more = len(run.given_up) - _LISTED
        self.stdout.write(
            self.style.WARNING(
                f"  Given up after {RETRY_RUNS} more runs, no longer read "
                f"again nor counted: {shown}"
                + (f" and {more} more" if more > 0 else "")
                + "."
            )
        )
        floor = run.given_up_floor
        if floor.since is None:
            self.stdout.write(
                "  None of them carries a real scrape date: after "
                "update_entscheidsuche --forget-retries, only a baseline run "
                "lists them again."
            )
            return
        self.stdout.write(
            "  Once the cause is fixed, update_entscheidsuche --source "
            f"{run.source} --forget-retries, then --source {run.source} "
            f"--since {floor.since.isoformat()}, reads them again"
            + (
                f" ({floor.undated} without a real scrape date: only a "
                "baseline run lists those)"
                if floor.undated
                else ""
            )
            + "."
        )

    def _report_floor(self, run: SourceRun) -> None:
        """The failed records not kept by id, and the floor."""
        if run.dropped:
            floor = _floor_text(run.next_floor.since, run.next_floor.decided)
            undated = run.dropped_floor.undated
            self.stdout.write(
                self.style.WARNING(
                    f"  {len(run.dropped)} failed record(s) beyond the "
                    f"{run.pending} kept to read again by id"
                    + (
                        f": the next runs list from them again ({floor}) "
                        "until one reads them all"
                        if floor
                        else ""
                    )
                    + (
                        f"; {undated} carry neither a real scrape date nor "
                        "a decision date: only a baseline run lists them "
                        "again"
                        if undated
                        else ""
                    )
                    + "."
                )
            )
        elif (run.floor.since or run.floor.decided) and not (
            run.next_floor.since or run.next_floor.decided
        ):
            self.stdout.write(
                "  The failed records behind the floor ("
                + _floor_text(run.floor.since, run.floor.decided)
                + ") were read: the floor is lifted."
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
            missing = sum(run.missing for run in runs)
            given_up = sum(len(run.given_up) for run in runs)
            totals = (
                f"{sum(run.new for run in done)} new, "
                f"{sum(run.updated for run in done)} updated, "
                f"{sum(run.without_text for run in done)} skipped without "
                f"text, {sum(run.failed for run in runs)} failed"
                + (f", {missing} not returned" if missing else "")
                + (f", {given_up} given up" if given_up else "")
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
        without = [run.source for run in done if not run.has_baseline]
        if without:
            self.stdout.write(
                f"{len(without)} source(s) without a completed baseline run "
                "(update_entscheidsuche --since 2023-01-01 lists every "
                "record once): "
                + ", ".join(without[:_LISTED])
                + (" …" if len(without) > _LISTED else "")
                + "."
            )
