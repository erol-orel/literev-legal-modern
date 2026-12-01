"""Import Swiss court decisions from entscheidsuche.ch into Elasticsearch.

Pages through the public entscheidsuche search endpoint for each selected
court, maps every decision into the app's document schema (see
``literev.libs.entscheidsuche.map_hit``) and bulk-indexes it into the index
named after the court's source key, so the decisions flow through the normal
search / cluster / RAG pipeline and the research assistant.

The endpoint only accepts ``POST /_search``: there is no scroll, so pages are
fetched with ``search_after`` on a stable sort (date, then id). Every query is
limited to the decision indexes (``--index-prefix``), because the endpoint
also serves embedding chunks.

Examples
--------
Preview 5 French Federal Supreme Court decisions without writing anything::

    python manage.py import_entscheidsuche --language fr --limit 5 --dry-run

Import a targeted French sample from two courts::

    python manage.py import_entscheidsuche --source bundesgericht,atf \
        --language fr --query "429 CPP détention indemnité tort moral"

Import every registered court of Vaud and Geneva, decided since 2020::

    python manage.py import_entscheidsuche --canton VD,GE --from-date 2020-01-01

Import every registered court (about 800,000 decisions)::

    python manage.py import_entscheidsuche --all

Documents are indexed under their ``record_key``, so a re-run overwrites
rather than duplicates. A failed bulk action is logged and counted; a court
whose import fails is reported and the run carries on with the next court,
then exits with an error listing the failed courts.
"""

from __future__ import annotations

import dataclasses
import datetime
import json
import logging

from dataclasses import dataclass
from typing import Any, Iterable, Iterator, Sequence

import requests

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from literev.libs.entscheidsuche import (
    ALL_COURTS,
    COURTS_BY_SOURCE,
    DECISION_INDEX_PREFIX,
    DEFAULT_SOURCE_URL,
    SOURCE_FIELDS,
    SUPPORTED_LANGUAGES,
    EntscheidsucheCourt,
    map_hit,
)
from literev.libs.sources import SOURCES_BY_KEY

logger = logging.getLogger(__name__)

DEFAULT_SOURCE = "bundesgericht"
_DEFAULT_BATCH_SIZE = 100
_DEFAULT_BULK_SIZE = 500
_REQUEST_TIMEOUT_S = 120
# Same fields and boosts as the entscheidsuche.ch search box.
QUERY_FIELDS: tuple[str, ...] = (
    "title.*^5",
    "abstract.*^3",
    "meta.*^10",
    "attachment.content",
    "reference^3",
)


class SourceQueryError(RuntimeError):
    """The entscheidsuche endpoint answered with an error."""


@dataclass(slots=True)
class CourtStats:
    """Counters for one court's import."""

    matching: int = 0
    mapped: int = 0
    without_text: int = 0
    other_language: int = 0
    outside_dates: int = 0
    indexed: int = 0
    failed: int = 0


def bulk_actions(
    index: str, documents: Iterable[dict[str, Any]]
) -> Iterator[dict[str, Any]]:
    """Yield Elasticsearch bulk actions for the mapped ``documents``.

    Each action indexes a document under its ``record_key`` so re-running the
    import overwrites rather than duplicates. Pure and unit-tested.
    """
    for document in documents:
        yield {
            "_index": index,
            "_id": document["record_key"],
            "_source": document,
        }


def _split(values: Sequence[str] | None) -> list[str]:
    """Flatten repeated, comma-separated option values."""
    items: list[str] = []
    for value in values or ():
        for item in value.split(","):
            item = item.strip()
            if item and item not in items:
                items.append(item)
    return items


def select_courts(
    *,
    sources: Sequence[str] = (),
    cantons: Sequence[str] = (),
    level: str = "",
    every: bool = False,
) -> list[EntscheidsucheCourt]:
    """Return the courts a run imports.

    Parameters
    ----------
    sources
        Source keys to import, in order. Exclusive with the other filters.
    cantons
        Two-letter canton codes (``CH`` for the federal courts).
    level
        ``federal`` or ``cantonal``.
    every
        Every registered court (narrowed by ``cantons`` and ``level``).

    Returns
    -------
    list[EntscheidsucheCourt]
        The selected courts; ``bundesgericht`` when nothing is selected.

    Raises
    ------
    ValueError
        For an unknown source key or canton, or a filter matching no court.
    """
    if sources and (cantons or level or every):
        raise ValueError(
            "--source cannot be combined with --all, --canton or --level."
        )
    if sources:
        unknown = [key for key in sources if key not in COURTS_BY_SOURCE]
        if unknown:
            raise ValueError(
                f"Not an entscheidsuche source: {', '.join(unknown)}. "
                f"Valid: {', '.join(sorted(COURTS_BY_SOURCE))}."
            )
        return [COURTS_BY_SOURCE[key] for key in sources]
    if not (cantons or level or every):
        return [COURTS_BY_SOURCE[DEFAULT_SOURCE]]

    wanted = {canton.upper() for canton in cantons}
    known = {SOURCES_BY_KEY[court.source].canton for court in ALL_COURTS}
    unknown_cantons = sorted(wanted - known)
    if unknown_cantons:
        raise ValueError(f"Unknown canton: {', '.join(unknown_cantons)}.")
    selected = [
        court
        for court in ALL_COURTS
        if (not level or SOURCES_BY_KEY[court.source].level == level)
        and (not wanted or SOURCES_BY_KEY[court.source].canton in wanted)
    ]
    if not selected:
        raise ValueError("No registered court matches these filters.")
    return selected


def build_source_query(
    court: EntscheidsucheCourt,
    *,
    language: str = "all",
    query: str = "",
    from_date: datetime.date | None = None,
    to_date: datetime.date | None = None,
    index_prefix: str = DECISION_INDEX_PREFIX,
) -> dict[str, Any]:
    """Build the entscheidsuche search body for one court (without paging).

    The language filter also lets through records whose recorded language is
    not de/fr/it (missing or mis-detected): ``map_hit`` re-detects their
    language from the text and the importer keeps the requested one.
    """
    filters: list[dict[str, Any]] = []
    if index_prefix:
        filters.append({"prefix": {"_index": index_prefix}})
    filters.append(court.es_filter())
    if language != "all":
        filters.append(
            {
                "bool": {
                    "should": [
                        {"term": {"attachment.language": language}},
                        {
                            "bool": {
                                "must_not": [
                                    {
                                        "terms": {
                                            "attachment.language": list(
                                                SUPPORTED_LANGUAGES
                                            )
                                        }
                                    }
                                ]
                            }
                        },
                    ],
                    "minimum_should_match": 1,
                }
            }
        )
    date_range: dict[str, str] = {}
    if from_date:
        date_range["gte"] = from_date.isoformat()
    if to_date:
        date_range["lte"] = to_date.isoformat()
    if date_range:
        filters.append({"range": {"date": date_range}})

    bool_query: dict[str, Any] = {"filter": filters}
    sort: list[dict[str, str]] = [{"date": "desc"}, {"id": "asc"}]
    if query:
        bool_query["must"] = [
            {
                "simple_query_string": {
                    "query": query,
                    "fields": list(QUERY_FIELDS),
                    "default_operator": "and",
                }
            }
        ]
        sort = [{"_score": "desc"}, *sort]
    return {"query": {"bool": bool_query}, "sort": sort}


def iter_decisions(
    session: requests.Session,
    search_url: str,
    body: dict[str, Any],
    *,
    batch_size: int,
    verify: bool,
    stats: CourtStats,
) -> Iterator[dict[str, Any]]:
    """Yield the decision ``_source`` dicts matching ``body``, page by page.

    Pages with ``search_after`` on the body's sort. The total number of
    matching decisions is stored in ``stats.matching`` once the first page
    arrives.
    """
    search_after: list[Any] | None = None
    while True:
        page: dict[str, Any] = {
            **body,
            "size": batch_size,
            "_source": list(SOURCE_FIELDS),
            "track_total_hits": search_after is None,
        }
        if search_after is not None:
            page["search_after"] = search_after
        response = session.post(
            search_url, json=page, timeout=_REQUEST_TIMEOUT_S, verify=verify
        )
        if response.status_code >= 400:
            raise SourceQueryError(
                f"HTTP {response.status_code} from {search_url}: "
                f"{response.text[:500]}"
            )
        payload = response.json()
        if not isinstance(payload, dict) or "error" in payload:
            raise SourceQueryError(f"Search failed: {str(payload)[:500]}")
        hits = payload.get("hits", {})
        if search_after is None:
            total = hits.get("total", {})
            stats.matching = int(
                total.get("value", 0) if isinstance(total, dict) else total
            )
        page_hits = hits.get("hits", [])
        for hit in page_hits:
            source = hit.get("_source")
            if isinstance(source, dict):
                yield source
        if len(page_hits) < batch_size:
            return
        search_after = page_hits[-1].get("sort")
        if not search_after:
            return


def source_session() -> requests.Session:
    """HTTP session retrying transient entscheidsuche failures."""
    retry = Retry(
        total=5,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"POST"}),
        raise_on_status=False,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    return session


def _iso_date(value: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"not an ISO date (YYYY-MM-DD): {value}") from error


class Command(BaseCommand):
    help = (
        "Import decisions from entscheidsuche.ch into the Elasticsearch "
        "indexes of the registered courts."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--source",
            action="append",
            help=(
                "Source key(s) to import, comma-separated or repeated "
                f"(default {DEFAULT_SOURCE}). See literev.libs.sources."
            ),
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="Import every registered entscheidsuche court.",
        )
        parser.add_argument(
            "--canton",
            action="append",
            help=(
                "Import every registered court of these cantons "
                "(comma-separated or repeated; CH = federal courts)."
            ),
        )
        parser.add_argument(
            "--level",
            choices=("federal", "cantonal"),
            help="Import every registered court of this level.",
        )
        parser.add_argument(
            "--index",
            default=None,
            help=(
                "Write into this index instead of the source key "
                "(only with a single court)."
            ),
        )
        parser.add_argument(
            "--language",
            default="all",
            choices=("all", *SUPPORTED_LANGUAGES),
            help="Restrict to a single language (de/fr/it) or 'all'.",
        )
        parser.add_argument(
            "--query",
            default="",
            help=(
                'Full-text filter (all words required; "phrase", OR with '
                "|, exclude with -), best matches first."
            ),
        )
        parser.add_argument(
            "--from-date",
            type=_iso_date,
            default=None,
            help="Only decisions on/after this date (YYYY-MM-DD).",
        )
        parser.add_argument(
            "--to-date",
            type=_iso_date,
            default=None,
            help="Only decisions on/before this date (YYYY-MM-DD).",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=_DEFAULT_BATCH_SIZE,
            help="Decisions per search page.",
        )
        parser.add_argument(
            "--bulk-size",
            type=int,
            default=_DEFAULT_BULK_SIZE,
            help="Documents per Elasticsearch _bulk request.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Stop after N documents per court (0 = no limit).",
        )
        parser.add_argument(
            "--source-url",
            default=DEFAULT_SOURCE_URL,
            help="entscheidsuche Elasticsearch base URL (POST <url>/_search).",
        )
        parser.add_argument(
            "--index-prefix",
            default=DECISION_INDEX_PREFIX,
            help=(
                "Only search source indexes starting with this prefix "
                "('' to search all indexes of --source-url)."
            ),
        )
        parser.add_argument(
            "--recreate-index",
            action="store_true",
            help=(
                "Delete each target index before importing, dropping "
                "documents that no longer belong to the court."
            ),
        )
        parser.add_argument(
            "--insecure",
            action="store_true",
            help="Skip TLS verification for the source (public data).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Map and print documents without indexing them.",
        )

    # -- destination -----------------------------------------------------

    def _destination_client(self) -> Any:
        from elasticsearch import Elasticsearch

        return Elasticsearch(
            [getattr(settings, "ES_HOST_URL", "")],
            basic_auth=(
                getattr(settings, "ES_USERNAME", ""),
                getattr(settings, "ES_PASSWORD", ""),
            ),
            verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
        )

    def _bulk_index(
        self,
        client: Any,
        index: str,
        documents: Iterator[dict[str, Any]],
        bulk_size: int,
        stats: CourtStats,
    ) -> None:
        """Index ``documents`` via the ES ``_bulk`` helper in chunks.

        Individual failed actions (e.g. a mapping conflict) are logged and
        counted rather than aborting the import; a transport failure that
        survives the retries aborts this court.
        """
        from elasticsearch.helpers import streaming_bulk

        for ok, item in streaming_bulk(
            client,
            bulk_actions(index, documents),
            chunk_size=bulk_size,
            raise_on_error=False,
            max_retries=3,
            initial_backoff=2,
            request_timeout=_REQUEST_TIMEOUT_S,
        ):
            if ok:
                stats.indexed += 1
                if stats.indexed % 1000 == 0:
                    logger.info(
                        "%s: indexed %s documents…", index, stats.indexed
                    )
            else:
                stats.failed += 1
                logger.warning("Bulk index action failed: %s", item)

    # -- one court -------------------------------------------------------

    def _mapped_documents(
        self,
        decisions: Iterator[dict[str, Any]],
        court: EntscheidsucheCourt,
        index: str,
        options: dict[str, Any],
        stats: CourtStats,
    ) -> Iterator[dict[str, Any]]:
        language: str = options["language"]
        from_date: datetime.date | None = options["from_date"]
        to_date: datetime.date | None = options["to_date"]
        limit: int = options["limit"]
        for source in decisions:
            document = map_hit(source, collector_name=index, court=court)
            if document is None:
                stats.without_text += 1
                continue
            if language != "all" and document["language"] != language:
                stats.other_language += 1
                continue
            date = document["decision_date"]
            if (from_date or to_date) and (
                date is None
                or (from_date and date < from_date.isoformat())
                or (to_date and date > to_date.isoformat())
            ):
                stats.outside_dates += 1
                continue
            if options["dry_run"] and stats.mapped < 3:
                preview = {
                    **document,
                    "document_text": document["document_text"][:300] + "…",
                }
                self.stdout.write(
                    json.dumps(preview, ensure_ascii=False, indent=2)
                )
            stats.mapped += 1
            yield document
            if limit and stats.mapped >= limit:
                return

    def _import_court(
        self,
        court: EntscheidsucheCourt,
        index: str,
        session: requests.Session,
        client: Any,
        options: dict[str, Any],
    ) -> CourtStats:
        stats = CourtStats()
        body = build_source_query(
            court,
            language=options["language"],
            query=options["query"],
            from_date=options["from_date"],
            to_date=options["to_date"],
            index_prefix=options["index_prefix"],
        )
        decisions = iter_decisions(
            session,
            options["source_url"].rstrip("/") + "/_search",
            body,
            batch_size=options["batch_size"],
            verify=not options["insecure"],
            stats=stats,
        )
        documents = self._mapped_documents(
            decisions, court, index, options, stats
        )
        if client is None:
            for _ in documents:
                pass
        else:
            if options["recreate_index"]:
                client.indices.delete(index=index, ignore_unavailable=True)
            self._bulk_index(
                client, index, documents, options["bulk_size"], stats
            )
        return stats

    # -- entry point -----------------------------------------------------

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            courts = select_courts(
                sources=_split(options["source"]),
                cantons=_split(options["canton"]),
                level=options["level"] or "",
                every=options["all"],
            )
        except ValueError as error:
            raise CommandError(str(error)) from error
        if options["index"] and len(courts) != 1:
            raise CommandError("--index needs exactly one court.")
        if (
            options["from_date"]
            and options["to_date"]
            and options["from_date"] > options["to_date"]
        ):
            raise CommandError("--from-date is after --to-date.")

        from elasticsearch import ApiError, TransportError

        dry_run: bool = options["dry_run"]
        session = source_session()
        client = None if dry_run else self._destination_client()
        if client is not None and not client.ping():
            raise CommandError(
                f"Elasticsearch is not reachable at {settings.ES_HOST_URL}."
            )
        failures: list[str] = []
        totals = CourtStats()
        for court in courts:
            index = options["index"] or court.source
            try:
                stats = self._import_court(
                    court, index, session, client, options
                )
            except (
                requests.RequestException,
                SourceQueryError,
                ApiError,
                TransportError,
            ) as error:
                failures.append(f"{court.source}: {error}")
                self.stderr.write(f"{court.source}: import failed: {error}")
                continue
            for counter in dataclasses.fields(CourtStats):
                name = counter.name
                setattr(
                    totals, name, getattr(totals, name) + getattr(stats, name)
                )
            self.stdout.write(self._summary(index, stats, dry_run))

        if len(courts) > 1:
            self.stdout.write(
                self._summary(f"{len(courts)} courts", totals, dry_run)
            )
        if failures:
            raise CommandError(
                f"{len(failures)} court(s) failed: " + "; ".join(failures)
            )

    def _summary(self, target: str, stats: CourtStats, dry_run: bool) -> str:
        verb = "would import" if dry_run else "imported"
        count = stats.mapped if dry_run else stats.indexed
        skipped = (
            f"skipped {stats.without_text} without text, "
            f"{stats.other_language} in another language, "
            f"{stats.outside_dates} outside the dates"
        )
        failed = f", {stats.failed} failed" if stats.failed else ""
        line = (
            f"{target}: {stats.matching} matching, {verb} {count} "
            f"({skipped}{failed})."
        )
        return (
            self.style.SUCCESS(line)
            if not failed
            else self.style.WARNING(line)
        )
