"""Import European Court of Human Rights case law from HUDOC into ES.

Pages through HUDOC (https://hudoc.echr.coe.int) for the judgments,
decisions and Commission reports concerning a respondent state (default
Switzerland, ``CHE``), in French and English, downloads each document's
text, maps it with ``lr_echr.map_record`` and bulk-indexes it into the
``echr`` case-law index. French and English versions of a case are separate
HUDOC documents and are both imported; German and Italian third-party
translations and summaries can be added with ``--languages ger,ita``.

``--scope leading`` runs the searches of ``lr_echr.leading_scope`` one after
the other instead: every case against Switzerland, then the Court's leading
case law against every State (Grand Chamber, key cases, level 1 judgments,
key-case decisions, Chamber judgments of level 2). A document found by
several of them is imported once.

Examples
--------
Preview five documents concerning Article 5 without writing anything::

    python manage.py import_echr --article 5 --limit 5 --dry-run

Import every Swiss document in French and English::

    python manage.py import_echr

Count, then import, the Swiss cases and the leading case law of every State
(resume an interrupted run with the same command)::

    python manage.py import_echr --scope leading --count-only
    python manage.py import_echr --scope leading --skip-existing

Add what is new on HUDOC (new decisions and newly published translations),
reading the full list but downloading only documents not yet indexed::

    python manage.py import_echr --skip-existing

Weekly from cron, the Swiss documents of the last 45 days (no date
arithmetic in the crontab), and monthly the whole leading scope, which also
finds the translations HUDOC dates with the judgment::

    python manage.py import_echr --since-days 45 --skip-existing
    python manage.py import_echr --scope leading --skip-existing

Re-download documents whose text HUDOC corrected::

    python manage.py import_echr --itemid 001-231077,001-231359

Documents are indexed under their HUDOC ``itemid`` (the ``record_key``), so a
re-run overwrites instead of duplicating. Decisions HUDOC only has as scans
are read from the OCR text layer of their PDF rendition (``ocr: true``).
When HUDOC files one text under two entries (bilingual scans), one document
is kept and the duplicate is removed from the index; so is a document that
no longer has text. Placeholders of untranslated judgments are skipped
without a download. After paging, the list of ids is read again and any
document paging missed is fetched.

A document that fails (download, mapping, indexing) is reported and the run
goes on; so does the next search of a scope when one search fails. The
command exits with an error when a document failed, when HUDOC paging
stopped early or missed documents, and as soon as HUDOC keeps refusing
requests (rate limiting, Cloudflare): what was fetched until then is
indexed, and a re-run with ``--skip-existing`` resumes.

ECHR documents may be reproduced for private use and for information and
education purposes with the credit " © ECHR-CEDH " (stored in the ``credit``
field); commercial use needs the Court's prior written permission. See
``docs/echr-integration.md``.
"""

from __future__ import annotations

import argparse
import datetime
import json
import logging

from collections import Counter
from collections.abc import Iterable
from typing import Any, Iterator

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)
from django.utils import timezone

from lr_echr import (
    COLLECTIONS,
    IMPORTANCE_LEVELS,
    SOURCE_KEY,
    Candidate,
    HudocClient,
    HudocError,
    HudocQuery,
    HudocRecord,
    HudocUnavailable,
    ScopePart,
    leading_scope,
    map_record,
    resolve_twins,
)
from lr_echr.query import DEFAULT_COLLECTIONS, build_itemid_query
from lr_search import case_law_index_body
from lr_search.indexing import bulk_index_action

logger = logging.getLogger(__name__)

_DEFAULT_BULK_SIZE = 100
_DEFAULT_RESPONDENT = "CHE"
_ALL_RESPONDENTS = "all"
_PREVIEW_DOCUMENTS = 3
_PREVIEW_TEXT_CHARS = 600
_REPORTED_ITEMS = 20
# Options a scope sets itself.
_SCOPE_OPTIONS = ("respondent", "collections", "importance")

# What documents() yields: ("index", document) or ("delete", itemid).
Operation = tuple[str, Any]


def _csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _date(value: str | None, option: str) -> datetime.date | None:
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise CommandError(
            f"{option} must be an ISO date (YYYY-MM-DD), got {value!r}."
        ) from exc


def _days(value: str) -> int:
    """A number of days for ``--since-days`` (0 or more)."""
    try:
        days = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"a number of days, got {value!r}"
        ) from exc
    if days < 0:
        raise argparse.ArgumentTypeError(f"must be 0 or more: {value}")
    return days


def _flag(value: str) -> bool:
    """``true``/``false`` after a flag that also stands alone, so the makim
    form (``--skip-existing true``) works on the command too."""
    word = value.strip().lower()
    if word in {"true", "yes", "1"}:
        return True
    if word in {"false", "no", "0"}:
        return False
    raise argparse.ArgumentTypeError(f"true or false, got {value!r}")


def since_date(options: dict[str, Any]) -> datetime.date | None:
    """The first date ``--since`` or ``--since-days`` asks for.

    ``--since-days N`` is today (the server's date) less N days, so a
    crontab needs no date arithmetic.

    Raises
    ------
    CommandError
        For an invalid ``--since``, or both options.
    """
    since = _date(options["since"], "--since")
    days = options.get("since_days")
    if days is None:
        return since
    if since is not None:
        raise CommandError("--since-days cannot be combined with --since.")
    return timezone.localdate() - datetime.timedelta(days=days)


def _respondents(value: str | None) -> tuple[str, ...]:
    """ISO codes of ``--respondent``; ``all`` means no respondent filter."""
    if value is None:
        return (_DEFAULT_RESPONDENT,)
    if value.strip().lower() == _ALL_RESPONDENTS:
        return ()
    codes = tuple(code.upper() for code in _csv(value))
    if not codes:
        raise CommandError(
            "--respondent needs ISO alpha-3 codes such as CHE, or 'all'."
        )
    return codes


def _importance(value: str | None) -> tuple[int, ...]:
    """HUDOC importance codes of ``--importance`` (empty: any)."""
    levels = []
    for item in _csv(value or ""):
        if not item.isdigit():
            raise CommandError(
                "--importance takes HUDOC importance codes separated by "
                f"commas (1 = key case, 2 to 4 = levels 1 to 3), got {item!r}."
            )
        levels.append(int(item))
    return tuple(levels)


def build_parts(options: dict[str, Any]) -> tuple[ScopePart, ...]:
    """Return the HUDOC searches described by the command ``options``.

    ``--scope leading`` gives the searches of :func:`lr_echr.leading_scope`
    (``--languages``, ``--since`` or ``--since-days``, ``--until`` and
    ``--article`` apply to each); otherwise one search built from the
    filter options.

    Raises
    ------
    CommandError
        When an option value is invalid, or a scope is combined with an
        option it sets itself.
    """
    languages = tuple(code.upper() for code in _csv(options["languages"]))
    since = since_date(options)
    until = _date(options["until"], "--until")
    articles = _csv(options["article"] or "")
    try:
        if options["scope"]:
            given = [
                f"--{name}"
                for name in _SCOPE_OPTIONS
                if options[name] is not None
            ]
            if given:
                raise CommandError(
                    f"--scope {options['scope']} chooses the respondents, "
                    "collections and importance itself; drop "
                    f"{', '.join(given)}."
                )
            return leading_scope(
                languages=languages,
                since=since,
                until=until,
                articles=articles,
            )
        collections = (
            tuple(name.upper() for name in _csv(options["collections"]))
            if options["collections"] is not None
            else DEFAULT_COLLECTIONS
        )
        query = HudocQuery(
            respondents=_respondents(options["respondent"]),
            collections=collections,
            languages=languages,
            since=since,
            until=until,
            articles=articles,
            importance=_importance(options["importance"]),
        )
    except ValueError as exc:
        raise CommandError(str(exc)) from exc
    return (ScopePart("query", "documents matching the options", query),)


def _by_date(records: Iterable[HudocRecord]) -> Iterator[list[HudocRecord]]:
    """Group consecutive records of the same date (HUDOC sorts by date).

    When paging fails, the records read so far are still yielded before the
    error propagates.
    """
    group: list[HudocRecord] = []
    try:
        for record in records:
            if group and record.decision_date != group[-1].decision_date:
                yield group
                group = []
            group.append(record)
    except HudocError:
        if group:
            yield group
        raise
    if group:
        yield group


class _Run:
    """Counters and messages of one import run.

    ``seen`` holds every document read from HUDOC in the run, whichever
    search found it, so a document found again by a later search of a scope
    is handled once.
    """

    def __init__(self) -> None:
        self.stats: Counter[str] = Counter()
        self.failures: list[str] = []
        self.no_text: list[str] = []
        self.unreadable: list[str] = []
        self.seen: set[str] = set()
        self.missing: list[str] = []
        self.vanished: list[str] = []
        self.stopped = ""
        self.limited = False


class Command(BaseCommand):
    help = (
        "Import ECtHR judgments, decisions and Commission reports from "
        "HUDOC into the echr Elasticsearch index."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--scope",
            choices=("leading",),
            default=None,
            help=(
                "Import a predefined scope instead of one search: 'leading' "
                "is every case against Switzerland plus, for every State, "
                "the Grand Chamber judgments and decisions, key-case and "
                "level 1 judgments, key-case decisions and Chamber judgments "
                "of level 2. Not combinable with --respondent, --collections "
                "or --importance."
            ),
        )
        parser.add_argument(
            "--respondent",
            default=None,
            help=(
                "Respondent state(s), ISO alpha-3 codes separated by commas, "
                "or 'all' for every State (default CHE)."
            ),
        )
        levels = ", ".join(
            f"{code} = {label}" for code, label in IMPORTANCE_LEVELS.items()
        )
        parser.add_argument(
            "--importance",
            default=None,
            help=(
                "HUDOC importance codes separated by commas "
                f"({levels}; default: any)."
            ),
        )
        parser.add_argument(
            "--languages",
            default="fre,eng",
            help=(
                "HUDOC languages separated by commas: fre, eng; ger and ita "
                "add unofficial translations and summaries."
            ),
        )
        collections = ", ".join(sorted(name.lower() for name in COLLECTIONS))
        parser.add_argument(
            "--collections",
            default=None,
            help=(
                "HUDOC collections separated by commas (default "
                f"judgments,decisions,reports; one of {collections})."
            ),
        )
        parser.add_argument(
            "--since",
            default=None,
            help="Only documents dated on or after this ISO date.",
        )
        parser.add_argument(
            "--since-days",
            type=_days,
            default=None,
            help=(
                "Only documents dated in the last N days (today less N; "
                "for scheduled runs, not with --since)."
            ),
        )
        parser.add_argument(
            "--until",
            default=None,
            help="Only documents dated on or before this ISO date.",
        )
        parser.add_argument(
            "--article",
            default="",
            help=(
                "Convention article(s) in HUDOC notation separated by "
                "commas, e.g. 5 or 5-5,P1-1 (default: all)."
            ),
        )
        parser.add_argument(
            "--itemid",
            default="",
            help=(
                "Only these HUDOC documents (ids separated by commas), "
                "e.g. to re-download corrected texts."
            ),
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Stop after N imported documents (0 = no limit).",
        )
        parser.add_argument(
            "--index",
            default=SOURCE_KEY,
            help=f"Target Elasticsearch index (default {SOURCE_KEY}).",
        )
        parser.add_argument(
            "--skip-existing",
            nargs="?",
            const=True,
            default=False,
            type=_flag,
            help=(
                "Skip documents already in the index (no re-download); "
                "also --skip-existing true/false."
            ),
        )
        parser.add_argument(
            "--bulk-size",
            type=int,
            default=_DEFAULT_BULK_SIZE,
            help="Documents per Elasticsearch _bulk request.",
        )
        parser.add_argument(
            "--min-interval",
            type=float,
            default=1.0,
            help="Minimum seconds between two HUDOC requests (default 1).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Fetch and map documents and print a preview; write nothing.",
        )
        parser.add_argument(
            "--count-only",
            action="store_true",
            help=(
                "Print how many documents each search matches and stop "
                "(one HUDOC request per search; nothing is downloaded)."
            ),
        )

    # -- Elasticsearch ----------------------------------------------------

    def _client(self) -> Any:
        from elasticsearch import Elasticsearch

        return Elasticsearch(
            [getattr(settings, "ES_HOST_URL", "")],
            basic_auth=(
                getattr(settings, "ES_USERNAME", ""),
                getattr(settings, "ES_PASSWORD", ""),
            ),
            verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
        )

    def _hudoc(self, min_interval: float) -> HudocClient:
        return HudocClient(min_interval=min_interval)

    @staticmethod
    def _existing_ids(client: Any, index: str) -> set[str]:
        """Return the ids already handled in ``index`` (empty if absent).

        These are the indexed documents and the duplicates they replace
        (``duplicate_itemids``), which must not come back as new documents.
        """
        from elasticsearch.helpers import scan

        if not client.indices.exists(index=index):
            return set()
        ids: set[str] = set()
        for hit in scan(
            client,
            index=index,
            query={"query": {"match_all": {}}},
            _source=["duplicate_itemids"],
        ):
            ids.add(hit["_id"])
            ids.update(hit.get("_source", {}).get("duplicate_itemids") or ())
        return ids

    def _bulk_index(
        self,
        client: Any,
        index: str,
        operations: Iterator[Operation],
        bulk_size: int,
        run: _Run,
    ) -> int:
        """Apply ``operations`` with the ``_bulk`` helper; return the count
        of indexed documents.

        Deleting a document that is not in the index is not a failure; any
        other failed action is recorded in ``run.failures``. A missing index
        is created, with the case-law text analyzer, before the first
        document is indexed.
        """
        from elasticsearch.helpers import streaming_bulk

        def actions() -> Iterator[dict[str, Any]]:
            checked = False
            for kind, payload in operations:
                if kind == "index":
                    if not checked and not client.indices.exists(index=index):
                        client.indices.create(
                            index=index, **case_law_index_body()
                        )
                    checked = True
                    yield bulk_index_action(
                        index, payload["record_key"], payload
                    )
                else:
                    yield {
                        "_op_type": "delete",
                        "_index": index,
                        "_id": payload,
                    }

        indexed = 0
        for ok, item in streaming_bulk(
            client,
            actions(),
            chunk_size=max(1, bulk_size),
            raise_on_error=False,
            max_retries=3,
            initial_backoff=2,
            request_timeout=120,
        ):
            operation, info = next(iter(item.items()))
            if operation == "delete":
                if ok or info.get("status") == 404:
                    run.stats["deleted"] += int(bool(ok))
                    continue
            elif ok:
                indexed += 1
                continue
            run.failures.append(
                f"{info.get('_id', '?')}: {operation} failed: "
                f"{info.get('error', info)}"
            )
            logger.warning("Bulk action failed: %s", item)
        return indexed

    # -- documents ----------------------------------------------------------

    def _operations(
        self,
        hudoc: HudocClient,
        records: Iterable[HudocRecord],
        *,
        seen: set[str],
        index: str,
        existing: set[str],
        limit: int,
        run: _Run,
    ) -> Iterator[Operation]:
        """Fetch, map and de-duplicate ``records``, one date at a time.

        Every record's id is added to ``seen`` (the ids the current search
        returned); a record an earlier search of the run already handled is
        not fetched again.
        """
        for group in _by_date(records):
            candidates: list[Candidate] = []
            for record in group:
                seen.add(record.itemid)
                if record.itemid in run.seen:
                    run.stats["overlap"] += 1
                    continue
                run.seen.add(record.itemid)
                run.stats["read"] += 1
                if record.itemid in existing:
                    run.stats["existing"] += 1
                    continue
                if record.placeholder:
                    # Announced translation without text: nothing to fetch.
                    run.stats["placeholders"] += 1
                    continue
                try:
                    content = hudoc.fetch_text(record.itemid)
                    document = map_record(
                        record,
                        content.text,
                        collector_name=index,
                        ocr=content.ocr,
                    )
                except HudocUnavailable:
                    raise
                except Exception as exc:  # one bad document must not stop
                    run.failures.append(f"{record.itemid}: {exc}")
                    logger.warning(
                        "Skipping %s: %s", record.itemid, exc, exc_info=True
                    )
                    continue
                if document is None:
                    if content.unreadable_scan:
                        run.unreadable.append(record.itemid)
                    else:
                        run.no_text.append(record.itemid)
                    # An earlier run may have indexed a text since rejected.
                    yield ("delete", record.itemid)
                    continue
                candidates.append(Candidate(record, document))
            kept, duplicates = resolve_twins(candidates)
            for duplicate in duplicates:
                run.stats["twins"] += 1
                yield ("delete", duplicate.record.itemid)
            for candidate in kept:
                document = candidate.document
                run.stats["mapped"] += 1
                run.stats["ocr"] += int(bool(document.get("ocr")))
                run.stats["truncated"] += int(bool(document.get("truncated")))
                if run.stats["mapped"] % 100 == 0:
                    self.stdout.write(
                        f"  {run.stats['mapped']} documents fetched "
                        f"({run.stats['read']} read)\u2026"
                    )
                yield ("index", document)
                if limit and run.stats["mapped"] >= limit:
                    run.limited = True
                    return

    def _search(
        self,
        hudoc: HudocClient,
        part: ScopePart,
        label: str,
        *,
        index: str,
        existing: set[str],
        limit: int,
        run: _Run,
    ) -> Iterator[Operation]:
        """Operations of one search, then its completeness check.

        A search that fails is recorded in ``run.failures`` and the run goes
        on with the next one; only :class:`HudocUnavailable` propagates.
        """
        seen: set[str] = set()
        try:
            try:
                yield from self._operations(
                    hudoc,
                    hudoc.iter_records(part.query),
                    seen=seen,
                    index=index,
                    existing=existing,
                    limit=limit,
                    run=run,
                )
            except HudocUnavailable:
                raise
            except HudocError as exc:
                # The check below fetches what paging did not reach.
                self.stdout.write(
                    self.style.WARNING(f"Search stopped early{label}: {exc}")
                )
            if run.limited:
                return
            # Paging can miss documents (a document withdrawn or added during
            # the run shifts the pages): compare with the list of ids.
            expected = hudoc.list_itemids(part.query)
            run.vanished += sorted(seen - expected)
            missed = sorted(expected - seen)
            if missed:
                self.stdout.write(
                    f"  {len(missed)} documents missed by paging; "
                    "fetching them."
                )
                yield from self._operations(
                    hudoc,
                    hudoc.iter_records_by_ids(missed),
                    seen=seen,
                    index=index,
                    existing=existing,
                    limit=limit,
                    run=run,
                )
            run.missing += sorted(expected - seen)
        except HudocUnavailable:
            raise
        except HudocError as exc:
            run.failures.append(
                f"HUDOC search failed, documents may be missing{label}: {exc}"
            )

    def _documents(
        self,
        hudoc: HudocClient,
        parts: tuple[ScopePart, ...],
        itemids: tuple[str, ...],
        *,
        index: str,
        existing: set[str],
        limit: int,
        run: _Run,
    ) -> Iterator[Operation]:
        """All operations of the run, one search after the other."""
        try:
            if itemids:
                seen: set[str] = set()
                yield from self._operations(
                    hudoc,
                    hudoc.iter_records_by_ids(itemids),
                    seen=seen,
                    index=index,
                    existing=existing,
                    limit=limit,
                    run=run,
                )
                run.missing = sorted(set(itemids) - seen)
                return
            for number, part in enumerate(parts, start=1):
                label = ""
                if len(parts) > 1:
                    label = f" ({part.name})"
                    self.stdout.write(
                        f"Part {number}/{len(parts)}, {part.name}: "
                        f"{part.description}."
                    )
                yield from self._search(
                    hudoc,
                    part,
                    label,
                    index=index,
                    existing=existing,
                    limit=limit,
                    run=run,
                )
                if run.limited:
                    return
        except HudocUnavailable as exc:
            run.stopped = str(exc)
        except HudocError as exc:
            run.failures.append(
                f"HUDOC search failed, documents may be missing: {exc}"
            )

    # -- entry point ------------------------------------------------------

    def _count(self, hudoc: HudocClient, parts: tuple[ScopePart, ...]) -> None:
        """Print how many documents each search of ``parts`` matches."""
        counts = []
        try:
            for part in parts:
                counts.append(hudoc.count(part.query))
                if len(parts) > 1:
                    self.stdout.write(
                        f"HUDOC, {part.name}: {counts[-1]} documents match "
                        f"({part.description})."
                    )
        except HudocError as exc:
            raise CommandError(f"HUDOC is unavailable: {exc}") from exc
        if len(parts) > 1:
            self.stdout.write(
                f"HUDOC: {sum(counts)} documents match in all "
                "(a document found by several searches is imported once)."
            )
        else:
            self.stdout.write(f"HUDOC: {counts[0]} documents match.")

    def handle(self, *args: Any, **options: Any) -> None:
        parts = build_parts(options)
        if options["since_days"] is not None:
            self.stdout.write(
                f"Documents dated on or after {since_date(options)} "
                f"(--since-days {options['since_days']})."
            )
        itemids = _csv(options["itemid"] or "")
        if itemids:
            try:
                build_itemid_query(itemids)
            except ValueError as exc:
                raise CommandError(str(exc)) from exc
        if options["count_only"]:
            if itemids:
                raise CommandError(
                    "--count-only counts searches, not --itemid."
                )
            self._count(self._hudoc(options["min_interval"]), parts)
            return
        index: str = options["index"]
        limit: int = max(0, options["limit"])
        dry_run: bool = options["dry_run"]
        skip_existing: bool = options["skip_existing"]
        hudoc = self._hudoc(options["min_interval"])
        # Only a dry run without --skip-existing leaves Elasticsearch alone.
        client: Any = self._client() if skip_existing or not dry_run else None
        if client is not None:
            # Fail before downloading anything rather than at the first bulk.
            try:
                client.info()
            except Exception as exc:
                raise CommandError(
                    f"Elasticsearch is unavailable: {exc}"
                ) from exc

        if not itemids:
            self._count(hudoc, parts)

        existing: set[str] = set()
        if skip_existing:
            existing = self._existing_ids(client, index)
            self.stdout.write(
                f"{len(existing)} documents already in '{index}'."
            )

        run = _Run()
        operations = self._documents(
            hudoc,
            parts,
            itemids,
            index=index,
            existing=existing,
            limit=limit,
            run=run,
        )
        if dry_run:
            for kind, payload in operations:
                if (
                    kind == "index"
                    and run.stats["mapped"] <= _PREVIEW_DOCUMENTS
                ):
                    preview = {
                        **payload,
                        "document_text": payload["document_text"][
                            :_PREVIEW_TEXT_CHARS
                        ],
                    }
                    self.stdout.write(
                        json.dumps(preview, ensure_ascii=False, indent=2)
                    )
            indexed = 0
        else:
            indexed = self._bulk_index(
                client, index, operations, options["bulk_size"], run
            )
            if client.indices.exists(index=index):
                client.indices.refresh(index=index)

        self._report(index, dry_run, run, indexed)
        if run.stopped:
            raise CommandError(
                f"Import stopped: {run.stopped} What was fetched until then "
                "is indexed; re-run with --skip-existing to resume."
            )
        problems = len(run.failures) + len(run.missing)
        if problems:
            raise CommandError(
                f"{len(run.failures)} failures and {len(run.missing)} "
                "documents missing; see above."
            )

    def _report(
        self, index: str, dry_run: bool, run: _Run, indexed: int
    ) -> None:
        stats = run.stats
        if dry_run:
            summary = (
                f"Dry run: {stats['mapped']} documents would be imported "
                f"into '{index}'"
            )
        else:
            summary = f"Imported {indexed} documents into '{index}'"
        summary += (
            f" ({stats['ocr']} of them OCR text of scans, "
            f"{stats['truncated']} truncated; {stats['read']} read from "
            f"HUDOC, {stats['existing']} already indexed, "
            f"{stats['placeholders']} untranslated placeholders, "
            f"{stats['twins']} duplicate language twins, "
            f"{len(run.no_text)} without text, "
            f"{len(run.unreadable)} unreadable scans, "
            f"{len(run.failures)} failed)."
        )
        bad = run.failures or run.missing or run.stopped
        style = self.style.WARNING if bad else self.style.SUCCESS
        self.stdout.write(style(summary))
        if stats["overlap"]:
            self.stdout.write(
                f"{stats['overlap']} documents found again by a later search "
                "of the scope were handled once."
            )
        if stats["deleted"]:
            self.stdout.write(
                f"Removed {stats['deleted']} documents from '{index}' "
                "(duplicates or texts no longer available)."
            )
        if run.no_text:
            self.stdout.write(
                "No text on HUDOC yet (re-run later): "
                + ", ".join(run.no_text)
            )
        if run.unreadable:
            self.stdout.write(
                "Scans without a text layer (need OCR, never imported): "
                + ", ".join(run.unreadable)
            )
        if run.vanished:
            self.stdout.write(
                "No longer listed by HUDOC (withdrawn during the run): "
                + ", ".join(run.vanished)
            )
        for label, items in (
            ("failed", run.failures),
            ("missing", run.missing),
        ):
            for item in items[:_REPORTED_ITEMS]:
                self.stdout.write(self.style.WARNING(f"  {label}: {item}"))
            if len(items) > _REPORTED_ITEMS:
                self.stdout.write(
                    self.style.WARNING(
                        f"  \u2026 and {len(items) - _REPORTED_ITEMS} more {label}."
                    )
                )
