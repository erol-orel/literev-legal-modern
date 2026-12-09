"""Import Swiss court decisions from entscheidsuche.ch into Elasticsearch.

Pages through the public entscheidsuche search endpoint for each selected
court, maps every decision into the app's document schema (see
``literev.libs.entscheidsuche.map_hit``) and bulk-indexes it into the index
named after the court's source key, so the decisions flow through the normal
search / cluster / RAG pipeline and the research assistant.

The endpoint only accepts ``POST /_search``: there is no scroll, so pages are
fetched with ``search_after`` on a stable sort (date, then id). Every query is
limited to the decision indexes (``--index-prefix``), because the endpoint
also serves embedding chunks. A page that reports a timeout or a failed
decision shard is retried, then fails the court; paging stops only on an
empty page.

entscheidsuche cuts the stored text at 100,000 characters; for those
decisions the original document (HTML or PDF) is downloaded and its full text
extracted. Only ``https`` URLs on the entscheidsuche hosts are fetched
(:data:`DOCUMENT_HOSTS`), and redirects only within the same host. When that
fails the cut text is indexed with ``truncated: true``.

Examples
--------
Preview 5 French Federal Supreme Court decisions without writing anything::

    python manage.py import_entscheidsuche --language fr --limit 5 --dry-run

Import a targeted French sample from two courts::

    python manage.py import_entscheidsuche --source bundesgericht,atf \
        --language fr --query "429 CPP détention indemnité tort moral"

Import every registered court and authority of Vaud and Geneva, decided
since 2020::

    python manage.py import_entscheidsuche --canton VD,GE --from-date 2020-01-01

Import the published practice of the federal and cantonal authorities (the
Federal Council, the JAAC/VPB, governments and departments), then the Swiss
sports tribunals::

    python manage.py import_entscheidsuche --level administrative
    python manage.py import_entscheidsuche --level arbitration

Rebuild the Valais indexes from scratch, swapping them in atomically
(``--migrate-concrete-index`` lets the first rebuild replace an index created
before aliases were used)::

    python manage.py import_entscheidsuche --canton VS --recreate-index \
        --migrate-concrete-index

A rebuild is swapped in only when its listing reached the count
entscheidsuche gave, and carries over the state ``update_entscheidsuche``
keeps in the index's ``_meta`` (mark, records to read again, baseline day);
a rebuild with a subset (``--allow-partial-recreate``) starts without it.
An import of a whole court into a new index (a first import, a rebuild)
that listed and wrote every record is recorded as the update's baseline.
The documents an import into a source's index had rejected (within
``--max-failures``) are kept in that state for ``update_entscheidsuche`` to
read again by id (beyond 100, by their dates).

Documents are indexed under their ``record_key``, so a re-run overwrites
rather than duplicates. The command exits with an error when a court fails
or when more bulk actions failed than ``--max-failures`` allows.
"""

from __future__ import annotations

import collections
import dataclasses
import datetime
import json
import logging
import time

from dataclasses import dataclass
from typing import Any, Iterable, Iterator, Sequence
from urllib.parse import urljoin, urlparse

import requests

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)
from django.utils import timezone
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from literev.libs.entscheidsuche import (
    ALL_COURTS,
    COURTS_BY_SOURCE,
    DECISION_INDEX_PREFIX,
    DEFAULT_SOURCE_URL,
    SOURCE_FIELDS,
    SUPPORTED_LANGUAGES,
    UNDATED_PLACEHOLDER,
    EntscheidsucheCourt,
    map_hit,
)
from literev.libs.entscheidsuche_text import document_to_text
from literev.libs.entscheidsuche_update import (
    UpdateIndexError,
    UpdateState,
    carried_update_meta,
    record_failed,
    save_update_state,
)
from literev.libs.sources import SOURCES_BY_KEY
from lr_search import (
    AliasSwapRefused,
    alias_state,
    case_law_index_body,
    swap_alias,
    swap_refusal,
    versioned_index_name,
)

logger = logging.getLogger(__name__)

DEFAULT_SOURCE = "bundesgericht"
_DEFAULT_BATCH_SIZE = 100
_DEFAULT_BULK_SIZE = 500
_DEFAULT_DELAY_S = 0.2
_REQUEST_TIMEOUT_S = 120
_PAGE_ATTEMPTS = 3
_PAGE_RETRY_BACKOFF_S = 5.0
_FULL_TEXT_MIN_RATIO = 0.9
USER_AGENT = "literev-legal-importer/1.0"
# Hosts of the original decision documents (``attachment.content_url``):
# every sampled record of every court links to one of these, over https.
DOCUMENT_HOSTS = frozenset({"entscheidsuche.ch", "www.entscheidsuche.ch"})
_MAX_REDIRECTS = 3
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
# Same fields and boosts as the entscheidsuche.ch search box.
QUERY_FIELDS: tuple[str, ...] = (
    "title.*^5",
    "abstract.*^3",
    "meta.*^10",
    "attachment.content",
    "reference^3",
)


class SourceQueryError(RuntimeError):
    """The entscheidsuche endpoint answered with an error or partial data."""


class PartialPage(SourceQueryError):
    """A page timed out or missed a decision shard; worth retrying."""


class ImportFailed(RuntimeError):
    """A court's import did not complete; its index was left unchanged."""


def _partial_options(options: dict[str, Any]) -> list[str]:
    """The options that import a subset of a court."""
    return [
        name
        for name, active in (
            ("--query", bool(options["query"])),
            ("--limit", bool(options["limit"])),
            ("--language", options["language"] != "all"),
            ("--from-date", bool(options["from_date"])),
            ("--to-date", bool(options["to_date"])),
        )
        if active
    ]


@dataclass(slots=True)
class CourtStats:
    """Counters for one court's import."""

    matching: int = 0
    seen: int = 0
    mapped: int = 0
    without_text: int = 0
    other_language: int = 0
    outside_dates: int = 0
    full_text: int = 0
    truncated: int = 0
    indexed: int = 0
    failed: int = 0
    limited: bool = False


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
        Two-letter canton codes (``CH`` for the federal courts and
        authorities).
    level
        ``federal``, ``cantonal``, ``administrative`` (governments and
        administrative authorities) or ``arbitration`` (the sports
        tribunals).
    every
        Every registered court and body (narrowed by ``cantons`` and
        ``level``).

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

    The date filter is widened to whole years, and to the following
    1 January, and keeps undated records: upstream stores year-only dates
    as 1 January (an ATF decided in June 2017 is dated 2017-01-01, one
    decided in December 2016 is in the 2017 volume) and undated records as
    ``2021-01-01`` or without date. The importer then filters on the date
    read from each decision.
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
    window: dict[str, str] = {}
    if from_date:
        window["gte"] = f"{from_date.year:04d}-01-01"
    if to_date:
        window["lte"] = f"{to_date.year + 1:04d}-01-01"
    if window:
        filters.append(
            {
                "bool": {
                    "should": [
                        {"range": {"date": window}},
                        {"term": {"date": UNDATED_PLACEHOLDER}},
                        {
                            "bool": {
                                "must_not": [{"exists": {"field": "date"}}]
                            }
                        },
                    ],
                    "minimum_should_match": 1,
                }
            }
        )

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


def in_date_range(
    document: dict[str, Any],
    from_date: datetime.date | None,
    to_date: datetime.date | None,
) -> bool:
    """Whether a mapped decision lies in the date range.

    The exact date is compared when known, else the year; a decision with
    neither cannot be shown to lie in a range.
    """
    day = document.get("decision_date")
    year = document.get("decision_year")
    if day:
        return (not from_date or day >= from_date.isoformat()) and (
            not to_date or day <= to_date.isoformat()
        )
    if year:
        return (not from_date or year >= from_date.year) and (
            not to_date or year <= to_date.year
        )
    return False


def check_page(payload: Any, index_prefix: str) -> None:
    """Raise for an error page, or :class:`PartialPage` for a partial one.

    A page is partial when the search timed out or a shard of a decision
    index (``index_prefix``) failed; failures of other indexes on the shared
    endpoint (embedding chunks) do not affect the decisions.
    """
    if not isinstance(payload, dict) or "error" in payload:
        raise SourceQueryError(f"Search failed: {str(payload)[:500]}")
    if payload.get("timed_out"):
        raise PartialPage("Search timed out upstream.")
    shards = payload.get("_shards") or {}
    failures = shards.get("failures") or []
    if shards.get("failed") and not failures:
        raise PartialPage(f"{shards['failed']} shard(s) failed upstream.")
    relevant = [
        failure
        for failure in failures
        if not failure.get("index")
        or str(failure.get("index")).startswith(index_prefix)
    ]
    if relevant:
        reason = relevant[0].get("reason") or relevant[0]
        raise PartialPage(
            f"{len(relevant)} decision shard(s) failed upstream: "
            f"{str(reason)[:300]}"
        )


class Throttle:
    """Keep at least ``delay`` seconds between upstream requests.

    ``calls`` counts the requests it spaced.
    """

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.calls = 0
        self._last = 0.0

    def wait(self) -> None:
        self.calls += 1
        pause = self._last + self.delay - time.monotonic()
        if pause > 0:
            time.sleep(pause)
        self._last = time.monotonic()


def fetch_page(
    session: requests.Session,
    search_url: str,
    body: dict[str, Any],
    *,
    verify: bool,
    index_prefix: str,
    throttle: Throttle,
    attempts: int = _PAGE_ATTEMPTS,
) -> dict[str, Any]:
    """POST one search page, retrying timeouts and decision-shard failures."""
    for attempt in range(1, attempts + 1):
        throttle.wait()
        response = session.post(
            search_url, json=body, timeout=_REQUEST_TIMEOUT_S, verify=verify
        )
        if response.status_code >= 400:
            raise SourceQueryError(
                f"HTTP {response.status_code} from {search_url}: "
                f"{response.text[:500]}"
            )
        payload = response.json()
        try:
            check_page(payload, index_prefix)
        except PartialPage:
            if attempt == attempts:
                raise
            logger.warning(
                "Partial page from %s (attempt %s/%s), retrying.",
                search_url,
                attempt,
                attempts,
            )
            time.sleep(_PAGE_RETRY_BACKOFF_S * attempt)
            continue
        return payload
    raise SourceQueryError("unreachable")  # pragma: no cover


def iter_decisions(
    session: requests.Session,
    search_url: str,
    body: dict[str, Any],
    *,
    batch_size: int,
    verify: bool,
    stats: CourtStats,
    index_prefix: str = DECISION_INDEX_PREFIX,
    throttle: Throttle | None = None,
    fields: Sequence[str] = SOURCE_FIELDS,
    stop_at_total: bool = False,
) -> Iterator[dict[str, Any]]:
    """Yield the decision ``_source`` dicts matching ``body``, page by page.

    Pages with ``search_after`` on the body's sort until a page comes back
    empty. The number of matching decisions is stored in ``stats.matching``
    once the first page arrives and the number of records received in
    ``stats.seen``.

    Parameters
    ----------
    fields
        The ``_source`` fields read (default: what ``map_hit`` reads).
    stop_at_total
        Stop, without asking for the next page, once as many records
        arrived as the first page counted (an exact count): saves the empty
        page that ends every search, the one request of most searches of a
        weekly update. A short page alone never ends the paging.
    """
    throttle = throttle or Throttle(0)
    search_after: list[Any] | None = None
    exact = False
    while True:
        page: dict[str, Any] = {
            **body,
            "size": batch_size,
            "_source": list(fields),
            "track_total_hits": search_after is None,
        }
        if search_after is not None:
            page["search_after"] = search_after
        payload = fetch_page(
            session,
            search_url,
            page,
            verify=verify,
            index_prefix=index_prefix,
            throttle=throttle,
        )
        hits = payload.get("hits", {})
        if search_after is None:
            total = hits.get("total", {})
            stats.matching = int(
                total.get("value", 0) if isinstance(total, dict) else total
            )
            exact = not isinstance(total, dict) or (
                total.get("relation", "eq") == "eq"
            )
        page_hits = hits.get("hits", [])
        if not page_hits:
            return
        for hit in page_hits:
            stats.seen += 1
            source = hit.get("_source")
            if isinstance(source, dict):
                yield source
        if stop_at_total and exact and stats.seen >= stats.matching:
            return
        search_after = page_hits[-1].get("sort")
        if not search_after:
            raise SourceQueryError(
                "A page came back without sort values: cannot page further."
            )


def source_session() -> requests.Session:
    """HTTP session retrying transient entscheidsuche failures.

    It identifies itself with :data:`USER_AGENT`, plus the deployment's
    contact URL when ``ENTSCHEIDSUCHE_CONTACT_URL`` is set.
    """
    retry = Retry(
        total=5,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "POST"}),
        raise_on_status=False,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    contact = str(getattr(settings, "ENTSCHEIDSUCHE_CONTACT_URL", "") or "")
    session.headers["User-Agent"] = (
        f"{USER_AGENT} (+{contact})" if contact else USER_AGENT
    )
    return session


def is_document_url(url: str) -> bool:
    """Whether ``url`` may be fetched as an original decision document.

    Only ``https`` on :data:`DOCUMENT_HOSTS` (default port, no credentials):
    the URL comes from the upstream record, and the importer must not be
    pointed at internal services.
    """
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and parsed.hostname in DOCUMENT_HOSTS
        and port in (None, 443)
        and not parsed.username
        and not parsed.password
    )


def fetch_full_text(
    session: requests.Session,
    url: str,
    *,
    verify: bool,
    throttle: Throttle,
) -> str | None:
    """Download an original decision document and extract its text.

    Only :func:`is_document_url` URLs are fetched; redirects are followed by
    hand, at most :data:`_MAX_REDIRECTS` and only to a document URL on the
    same host. Returns ``None`` when the URL is refused or the download or
    the extraction fails.
    """
    if not is_document_url(url):
        logger.warning(
            "Full text of %s not downloaded: not an entscheidsuche document "
            "URL",
            url,
        )
        return None
    current = url
    for _ in range(_MAX_REDIRECTS + 1):
        throttle.wait()
        try:
            response = session.get(
                current,
                timeout=_REQUEST_TIMEOUT_S,
                verify=verify,
                allow_redirects=False,
            )
        except requests.RequestException as error:
            logger.warning("Full text of %s not downloaded: %s", url, error)
            return None
        if response.status_code not in _REDIRECT_STATUSES:
            break
        location = urljoin(current, response.headers.get("Location", ""))
        if not is_document_url(location) or (
            urlparse(location).hostname != urlparse(current).hostname
        ):
            logger.warning(
                "Full text of %s not downloaded: redirected to %s",
                url,
                location,
            )
            return None
        current = location
    else:
        logger.warning(
            "Full text of %s not downloaded: too many redirects", url
        )
        return None
    if response.status_code >= 400:
        logger.warning(
            "Full text of %s not downloaded: HTTP %s",
            url,
            response.status_code,
        )
        return None
    try:
        return document_to_text(
            response.content, response.headers.get("Content-Type", "")
        )
    except Exception as error:
        logger.warning("Full text of %s not extracted: %s", url, error)
        return None


def is_complete_text(full_text: str, cut_text: str) -> bool:
    """Whether a text extracted from the original can replace the cut one.

    The original is complete by definition, but its extraction may differ in
    layout (whitespace) or miss scanned pages: it is taken when it holds at
    least :data:`_FULL_TEXT_MIN_RATIO` of the cut text's letters.
    """
    letters = sum(char.isalpha() for char in full_text)
    return letters >= _FULL_TEXT_MIN_RATIO * sum(
        char.isalpha() for char in cut_text
    )


def complete_text(
    document: dict[str, Any],
    remap: Any,
    fetch: Any,
) -> dict[str, Any]:
    """The document with the full text of a record cut upstream.

    Parameters
    ----------
    document
        The mapped document, ``truncated``.
    remap
        Maps the record again with a full text (``full_text -> document |
        None``).
    fetch
        Downloads and extracts an original (``url -> text | None``).

    Returns
    -------
    dict[str, Any]
        The document mapped from the original's text when it downloads and
        holds the cut text (:func:`is_complete_text`), else ``document``.
    """
    full_text = fetch(document["url"])
    if full_text is None:
        return document
    complete = remap(full_text)
    if complete is not None and is_complete_text(
        complete["document_text"], document["document_text"]
    ):
        return complete
    return document


def _may_replace_concrete(
    court: EntscheidsucheCourt, target: str, options: dict[str, Any]
) -> bool:
    """Only a concrete index named like the court's own source key, and only
    with ``--migrate-concrete-index``."""
    return bool(options["migrate_concrete_index"]) and target == court.source


def _iso_date(value: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"not an ISO date (YYYY-MM-DD): {value}") from error


def _non_negative_int(value: str) -> int:
    number = int(value)
    if number < 0:
        raise ValueError(f"must be 0 or more: {value}")
    return number


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise ValueError(f"must be 1 or more: {value}")
    return number


def _non_negative_float(value: str) -> float:
    number = float(value)
    if number < 0:
        raise ValueError(f"must be 0 or more: {value}")
    return number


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
            help=(
                "Import every registered entscheidsuche court and body "
                "(administrative authorities and sports tribunals included)."
            ),
        )
        parser.add_argument(
            "--canton",
            action="append",
            help=(
                "Import every registered court and authority of these "
                "cantons (comma-separated or repeated; CH = federal)."
            ),
        )
        parser.add_argument(
            "--level",
            choices=("federal", "cantonal", "administrative", "arbitration"),
            help=(
                "Import every registered court (federal, cantonal) or body "
                "that is not a court (administrative, arbitration) of this "
                "level."
            ),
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
            type=_positive_int,
            default=_DEFAULT_BATCH_SIZE,
            help="Decisions per search page (1 or more).",
        )
        parser.add_argument(
            "--bulk-size",
            type=_positive_int,
            default=_DEFAULT_BULK_SIZE,
            help="Documents per Elasticsearch _bulk request (1 or more).",
        )
        parser.add_argument(
            "--limit",
            type=_non_negative_int,
            default=0,
            help="Stop after N documents per court (0 = no limit).",
        )
        parser.add_argument(
            "--max-failures",
            type=_non_negative_int,
            default=0,
            help=(
                "Bulk actions allowed to fail before the run fails "
                "(default 0)."
            ),
        )
        parser.add_argument(
            "--delay",
            type=_non_negative_float,
            default=_DEFAULT_DELAY_S,
            help=(
                "Seconds between requests to entscheidsuche "
                f"(default {_DEFAULT_DELAY_S})."
            ),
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
                "Import into a new index and swap it in (alias named after "
                "the source key) once the court imported without errors, "
                "dropping documents that no longer belong to the court."
            ),
        )
        parser.add_argument(
            "--allow-partial-recreate",
            action="store_true",
            help=(
                "Allow --recreate-index with --query, --limit, --language or "
                "dates, replacing the whole index with that subset."
            ),
        )
        parser.add_argument(
            "--migrate-concrete-index",
            action="store_true",
            help=(
                "Allow --recreate-index to replace a concrete index named "
                "like the source key (created before aliases were used): it "
                "is deleted when the new index is swapped in. Without it the "
                "import refuses to touch such an index."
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
    ) -> dict[str, tuple[str, str]]:
        """Index ``documents`` via the ES ``_bulk`` helper in chunks.

        Individual failed actions (e.g. a mapping conflict) are logged and
        counted; a transport failure that survives the retries aborts this
        court.

        Returns
        -------
        dict[str, tuple[str, str]]
            ``record_key`` → ``(scrape date, decision date)`` of the
            documents rejected.
        """
        from elasticsearch.helpers import streaming_bulk

        rejected: dict[str, tuple[str, str]] = {}
        # The dates of the documents sent lately: a rejected action is
        # answered with its chunk, never chunks later.
        dates: collections.OrderedDict[str, tuple[str, str]] = (
            collections.OrderedDict()
        )

        def remembered() -> Iterator[dict[str, Any]]:
            for document in documents:
                dates[str(document["record_key"])] = (
                    str(document.get("scraped_at") or ""),
                    str(document.get("decision_date") or ""),
                )
                while len(dates) > 4 * bulk_size:
                    dates.popitem(last=False)
                yield document

        for ok, item in streaming_bulk(
            client,
            bulk_actions(index, remembered()),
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
                # {"index": {"_id": …, "error": …}}
                for result in item.values():
                    if isinstance(result, dict) and result.get("_id"):
                        key = str(result["_id"])
                        rejected[key] = dates.get(key, ("", ""))
        return rejected

    # -- one court -------------------------------------------------------

    def _mapped_documents(
        self,
        decisions: Iterator[dict[str, Any]],
        court: EntscheidsucheCourt,
        index: str,
        options: dict[str, Any],
        stats: CourtStats,
        fetch: Any,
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
            if (from_date or to_date) and not in_date_range(
                document, from_date, to_date
            ):
                stats.outside_dates += 1
                continue
            if document["truncated"]:
                document = complete_text(
                    document,
                    lambda text, source=source: map_hit(
                        source,
                        collector_name=index,
                        court=court,
                        full_text=text,
                    ),
                    fetch,
                )
                if document["truncated"]:
                    stats.truncated += 1
                else:
                    stats.full_text += 1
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
                stats.limited = True
                return

    def _import_court(
        self,
        court: EntscheidsucheCourt,
        target: str,
        session: requests.Session,
        client: Any,
        options: dict[str, Any],
    ) -> CourtStats:
        stats = CourtStats()
        verify = not options["insecure"]
        throttle = Throttle(options["delay"])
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
            verify=verify,
            stats=stats,
            index_prefix=options["index_prefix"],
            throttle=throttle,
        )

        def fetch(url: str) -> str | None:
            return fetch_full_text(
                session, url, verify=verify, throttle=throttle
            )

        documents = self._mapped_documents(
            decisions, court, target, options, stats, fetch
        )
        rebuild = bool(options["recreate_index"])
        if client is None:
            for _ in documents:
                pass
        elif not rebuild and alias_state(client, target).exists:
            rejected = self._bulk_index(
                client, target, documents, options["bulk_size"], stats
            )
            self._record_failed(client, court, target, target, rejected)
        else:
            # A rebuild, or the first import: fill a new version of the
            # index and point the alias named after the source at it, so
            # the importer never creates a concrete index under that name.
            # The version gets the case-law text analyzer (elision).
            write_index = versioned_index_name(target)
            removed: list[str] = []
            index_body = case_law_index_body()
            index_body["mappings"]["_meta"].update(
                self._carried_meta(client, court, target, options)
            )
            try:
                client.indices.create(index=write_index, **index_body)
                rejected = self._bulk_index(
                    client,
                    write_index,
                    documents,
                    options["bulk_size"],
                    stats,
                )
                if rebuild and stats.failed > options["max_failures"]:
                    raise ImportFailed(
                        f"{stats.failed} bulk action(s) failed; "
                        f"'{target}' was left unchanged."
                    )
                if not stats.indexed and rebuild:
                    raise ImportFailed(
                        f"nothing was imported; '{target}' was left unchanged."
                    )
                if (
                    rebuild
                    and not stats.limited
                    and stats.seen < stats.matching
                ):
                    # The paging stops at the first empty page: an upstream
                    # glitch would drop the rest of the court.
                    raise ImportFailed(
                        f"the listing ended after {stats.seen} of the "
                        f"{stats.matching} decisions entscheidsuche counted; "
                        f"'{target}' was left unchanged."
                    )
                if stats.indexed:
                    client.indices.refresh(index=write_index)
                    self._record_failed(
                        client, court, target, write_index, rejected
                    )
                    self._record_baseline(
                        client, court, target, write_index, stats, options
                    )
                    removed = swap_alias(
                        client,
                        target,
                        write_index,
                        replace_concrete=_may_replace_concrete(
                            court, target, options
                        ),
                    )
            except BaseException:
                client.indices.delete(
                    index=write_index, ignore_unavailable=True
                )
                raise
            if stats.indexed:
                self.stdout.write(
                    f"{target}: alias now points to {write_index}"
                    + (f" (removed {', '.join(removed)})" if removed else "")
                    + "."
                )
            else:
                client.indices.delete(
                    index=write_index, ignore_unavailable=True
                )
        if not stats.limited and stats.seen != stats.matching:
            self.stderr.write(
                f"{target}: warning: entscheidsuche reported "
                f"{stats.matching} matching decisions but sent {stats.seen}."
            )
        return stats

    # -- the scheduled update's state ---------------------------------------

    def _carried_meta(
        self,
        client: Any,
        court: EntscheidsucheCourt,
        target: str,
        options: dict[str, Any],
    ) -> dict[str, Any]:
        """The state ``update_entscheidsuche`` keeps in the ``_meta`` of the
        index a rebuild replaces, for the new index.

        A full rebuild reads every record of the court again, and is swapped
        in only when its listing was complete: the update's mark (every
        record scraped before it was read) and its records to read again
        hold for the new index as they held for the old one. A rebuild with
        a subset (``--allow-partial-recreate``) starts without state: its
        index holds what the operator chose, not what the mark vouches for,
        and the next update seeds the mark from its documents, as after a
        first import.
        """
        if target != court.source or _partial_options(options):
            return {}
        state = alias_state(client, target)
        if not state.exists:
            return {}
        return carried_update_meta(client, list(state.indices))

    def _record_failed(
        self,
        client: Any,
        court: EntscheidsucheCourt,
        target: str,
        index: str,
        rejected: dict[str, tuple[str, str]],
    ) -> None:
        """Keep the documents rejected by the import into a source's index
        for ``update_entscheidsuche`` to read again: a rebuild swapped in
        under ``--max-failures`` carries the update's mark, which vouches
        for records the new index lacks."""
        if not rejected or target != court.source:
            return
        from elasticsearch import ApiError, TransportError

        try:
            floor = record_failed(
                client, index, rejected, timezone.localdate()
            )
        except (UpdateIndexError, ApiError, TransportError) as error:
            scraped = sorted(s for s, _ in rejected.values() if s)
            self.stderr.write(
                f"{target}: the {len(rejected)} rejected record(s) are not "
                f"kept for update_entscheidsuche: {error}. "
                + (
                    f"update_entscheidsuche --source {target} --since "
                    f"{scraped[0][:10]} lists them again. "
                    if scraped
                    else ""
                )
                + "Ids: "
                + ", ".join(sorted(rejected))
            )
            return
        self.stdout.write(
            f"{target}: {len(rejected)} rejected record(s) kept for "
            "update_entscheidsuche to read again"
            + (
                " (by id, and those beyond the records kept by id by their "
                "dates)"
                if floor.since or floor.decided or floor.undated
                else ""
            )
            + "."
        )

    def _record_baseline(
        self,
        client: Any,
        court: EntscheidsucheCourt,
        target: str,
        index: str,
        stats: CourtStats,
        options: dict[str, Any],
    ) -> None:
        """Record a complete import of the whole court as the update's
        baseline: every record was listed and written, so the records left
        to read again are cleared too. Partial or incomplete imports record
        nothing."""
        if (
            target != court.source
            or _partial_options(options)
            or stats.limited
            or stats.failed
            or stats.seen != stats.matching
        ):
            return
        save_update_state(
            client, index, UpdateState(baseline=timezone.localdate())
        )

    # -- entry point -----------------------------------------------------

    def _check_options(
        self, courts: list[EntscheidsucheCourt], options: dict[str, Any]
    ) -> None:
        if options["index"] and len(courts) != 1:
            raise CommandError("--index needs exactly one court.")
        if (
            options["index"]
            and options["index"] in SOURCES_BY_KEY
            and options["index"] != courts[0].source
        ):
            raise CommandError(
                f"--index {options['index']} is the index of another source; "
                f"{courts[0].source} must not be written into it."
            )
        if options["migrate_concrete_index"] and not options["recreate_index"]:
            raise CommandError(
                "--migrate-concrete-index only applies to --recreate-index."
            )
        if (
            options["from_date"]
            and options["to_date"]
            and options["from_date"] > options["to_date"]
        ):
            raise CommandError("--from-date is after --to-date.")
        partial = _partial_options(options)
        if (
            options["recreate_index"]
            and partial
            and not options["allow_partial_recreate"]
        ):
            raise CommandError(
                "--recreate-index with "
                + ", ".join(partial)
                + " would replace the whole index with a subset; add "
                "--allow-partial-recreate if that is intended."
            )

    def _check_targets(
        self,
        client: Any,
        courts: list[EntscheidsucheCourt],
        options: dict[str, Any],
    ) -> None:
        """Refuse, before fetching anything, a rebuild that would delete an
        index this importer did not create."""
        problems = []
        for court in courts:
            target = options["index"] or court.source
            state = alias_state(client, target)
            allowed = _may_replace_concrete(court, target, options)
            refusal = swap_refusal(state, replace_concrete=allowed)
            if not refusal:
                continue
            if state.concrete and target == court.source:
                refusal += (
                    " If it holds this source's decisions, add "
                    "--migrate-concrete-index."
                )
            problems.append(refusal)
        if problems:
            raise CommandError(" ".join(problems))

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
        self._check_options(courts, options)

        from elasticsearch import ApiError, TransportError

        dry_run: bool = options["dry_run"]
        session = source_session()
        client = None if dry_run else self._destination_client()
        if client is not None and not client.ping():
            raise CommandError(
                f"Elasticsearch is not reachable at {settings.ES_HOST_URL}."
            )
        if client is not None and options["recreate_index"]:
            self._check_targets(client, courts, options)
        failures: list[str] = []
        totals = CourtStats()
        for court in courts:
            target = options["index"] or court.source
            try:
                stats = self._import_court(
                    court, target, session, client, options
                )
            except (
                requests.RequestException,
                SourceQueryError,
                ImportFailed,
                AliasSwapRefused,
                ApiError,
                TransportError,
            ) as error:
                failures.append(f"{court.source}: {error}")
                self.stderr.write(f"{court.source}: import failed: {error}")
                continue
            for counter in dataclasses.fields(CourtStats):
                if counter.name == "limited":
                    continue
                name = counter.name
                setattr(
                    totals, name, getattr(totals, name) + getattr(stats, name)
                )
            self.stdout.write(self._summary(target, stats, dry_run))

        if len(courts) > 1:
            self.stdout.write(
                self._summary(f"{len(courts)} courts", totals, dry_run)
            )
        if totals.failed > options["max_failures"]:
            failures.append(
                f"{totals.failed} bulk action(s) failed "
                f"(--max-failures {options['max_failures']})"
            )
        if failures:
            raise CommandError(
                f"{len(failures)} problem(s): " + "; ".join(failures)
            )

    def _summary(self, target: str, stats: CourtStats, dry_run: bool) -> str:
        verb = "would import" if dry_run else "imported"
        count = stats.mapped if dry_run else stats.indexed
        skipped = (
            f"skipped {stats.without_text} without text, "
            f"{stats.other_language} in another language, "
            f"{stats.outside_dates} outside the dates"
        )
        extras = ""
        if stats.full_text or stats.truncated:
            extras += (
                f"; full text downloaded for {stats.full_text}, "
                f"{stats.truncated} left truncated"
            )
        if stats.failed:
            extras += f"; {stats.failed} failed"
        line = (
            f"{target}: {stats.matching} matching, {verb} {count} "
            f"({skipped}{extras})."
        )
        if stats.failed or stats.truncated:
            return self.style.WARNING(line)
        return self.style.SUCCESS(line)
