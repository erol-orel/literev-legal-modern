"""Keep case-law indexes current from entscheidsuche.ch, by scrape date.

Shared by the two incremental commands: ``update_entscheidsuche`` (every
registered source, in the importer's document shape) and
``update_geneva_chambers`` (the Geneva chambers, in the export's shape).

- **Reading by scrape date.** entscheidsuche stamps each record with the day
  it scraped it (``scrapedate``); the mapped document keeps it as
  ``scraped_at``. An update reads the records scraped on or after a start
  date (:func:`scrape_query`), oldest scraped first, so a decision published
  months after it was taken is read the week it appears, whatever its
  decision date.
- **The high-water mark** lives in the index itself, so it cannot drift from
  the data (a rebuild or a snapshot restore takes it along): the newest
  ``scraped_at`` of the documents written (:func:`newest_scraped`), and for
  ``update_entscheidsuche`` the newest scrape date a complete run listed,
  kept in the index's mapping ``_meta`` (:func:`update_mark`,
  :func:`record_mark`). The next run starts that many ``overlap`` days
  earlier (:func:`start_date`), for records entscheidsuche indexes some days
  after it scraped them. Before any run, the newest decision held stands in.
- **Writing** goes to the one index behind the source's alias
  (:func:`write_index`), with its write block lifted for the writing only
  (:func:`writable`); an alias that names no index is never written to, so
  an update cannot create an index by accident.
"""

from __future__ import annotations

import datetime

from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from literev.libs.entscheidsuche import DECISION_INDEX_PREFIX
from literev.libs.search import FRESHNESS_BODY
from lr_search import alias_state, bulk_index_action

#: Key of the update's mark in an index's mapping ``_meta``.
UPDATE_META_KEY = "lr_entscheidsuche_update"
#: What the listing of an update reads of each record: enough to tell which
#: records the index lacks, a few hundred bytes instead of the whole text.
LISTING_FIELDS: tuple[str, ...] = ("id", "scrapedate")
#: Fields of an indexed document the update compares with the listing.
HELD_FIELDS: tuple[str, ...] = ("scraped_at", "truncated")
_NUMERIC_TYPES = frozenset(
    {"long", "integer", "short", "byte", "double", "float", "unsigned_long"}
)
_REQUEST_TIMEOUT_S = 120


class UpdateIndexError(RuntimeError):
    """An index cannot take the update."""


def _body(response: Any) -> Any:
    return getattr(response, "body", response)


def scrape_query(
    selection: dict[str, Any],
    since: datetime.date | None,
    *,
    decided_since: datetime.date | None = None,
    index_prefix: str = DECISION_INDEX_PREFIX,
) -> dict[str, Any]:
    """The entscheidsuche search for ``selection`` scraped since ``since``.

    Parameters
    ----------
    selection
        The clause selecting the court's records (a court's
        ``es_filter()``, or a ``terms`` on ``hierarchy``).
    since
        First scrape date read; ``None`` reads every record.
    decided_since
        Also read the records decided on or after this date, whatever
        their scrape date: a record entscheidsuche stamps with a stale
        scrape date (``2023-01-01``, the placeholder of 44 % of its records)
        is read when it is recent all the same.
    index_prefix
        The decision indexes of the endpoint.

    Returns
    -------
    dict[str, Any]
        ``query`` and ``sort``: by scrape date, not decision date, so a
        decision published late, or with no date or a placeholder one, is
        read once it is scraped; records without a scrape date on every
        run. Oldest scraped first, then by id: an interrupted run resumes
        from the newest record it wrote, and ``search_after`` pages on a
        stable order.
    """
    filters: list[dict[str, Any]] = [
        {"prefix": {"_index": index_prefix}},
        selection,
    ]
    if since is not None:
        window: list[dict[str, Any]] = [
            {"range": {"scrapedate": {"gte": since.isoformat()}}},
            {"bool": {"must_not": [{"exists": {"field": "scrapedate"}}]}},
        ]
        if decided_since is not None:
            window.append(
                {"range": {"date": {"gte": decided_since.isoformat()}}}
            )
        filters.append({"bool": {"should": window, "minimum_should_match": 1}})
    return {
        "query": {"bool": {"filter": filters}},
        "sort": [
            {"scrapedate": {"order": "asc", "unmapped_type": "date"}},
            {"id": "asc"},
        ],
    }


def ids_query(
    selection: dict[str, Any],
    ids: Sequence[str],
    *,
    index_prefix: str = DECISION_INDEX_PREFIX,
) -> dict[str, Any]:
    """The entscheidsuche search for the records ``ids`` of a court.

    In the order of :func:`scrape_query`, so the records are written oldest
    scraped first.
    """
    return {
        "query": {
            "bool": {
                "filter": [
                    {"prefix": {"_index": index_prefix}},
                    selection,
                    {"terms": {"id": list(ids)}},
                ]
            }
        },
        "sort": [
            {"scrapedate": {"order": "asc", "unmapped_type": "date"}},
            {"id": "asc"},
        ],
    }


def newest_decision(client: Any, index: str) -> datetime.date | None:
    """The newest decision date in ``index`` that is not in the future."""
    response = _body(client.search(index=index, **FRESHNESS_BODY))
    latest = (
        ((response.get("aggregations") or {}).get("decided") or {}).get(
            "latest"
        )
        or {}
    ).get("value_as_string")
    return datetime.date.fromisoformat(latest[:10]) if latest else None


def iso_day(value: Any) -> datetime.date | None:
    """The day of an ISO date or timestamp (``2026-12-04T08:15:00``), or
    ``None``."""
    try:
        return datetime.date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def newest_scraped(client: Any, index: str) -> datetime.date | None:
    """The newest scrape date of the entscheidsuche records in ``index``.

    The documents mapped from entscheidsuche carry it (``scraped_at``); the
    Geneva export's do not. A date in the future is not taken. ``None``
    when no document has one.
    """
    response = _body(
        client.search(
            index=index,
            size=1,
            query={"range": {"scraped_at": {"lte": "now/d"}}},
            sort=[
                {
                    "scraped_at": {
                        "order": "desc",
                        "unmapped_type": "date",
                    }
                }
            ],
            source=["scraped_at"],
        )
    )
    hits = response.get("hits", {}).get("hits", [])
    if not hits:
        return None
    return iso_day((hits[0].get("_source") or {}).get("scraped_at"))


def _meta(client: Any, index: str) -> dict[str, Any]:
    mappings = _body(client.indices.get_mapping(index=index))
    meta = ((mappings.get(index) or {}).get("mappings") or {}).get("_meta")
    return dict(meta) if isinstance(meta, dict) else {}


def update_mark(client: Any, index: str) -> datetime.date | None:
    """The newest scrape date a complete update of ``index`` listed."""
    mark = _meta(client, index).get(UPDATE_META_KEY)
    if not isinstance(mark, dict):
        return None
    return iso_day(mark.get("scraped_through"))


def record_mark(client: Any, index: str, day: datetime.date) -> None:
    """Remember in ``index``'s ``_meta`` that every record scraped until
    ``day`` was read; the mark never moves back.

    Elasticsearch replaces ``_meta`` as a whole, so the other keys (the
    case-law mapping version) are written back with it.
    """
    meta = _meta(client, index)
    held = update_mark(client, index)
    if held is not None and held >= day:
        return
    meta[UPDATE_META_KEY] = {
        "scraped_through": day.isoformat(),
        "recorded_at": datetime.datetime.now(datetime.UTC).isoformat(
            timespec="seconds"
        ),
    }
    client.indices.put_mapping(index=index, meta=meta)


def start_date(
    client: Any,
    index: str,
    overlap_days: int,
    *,
    mark: datetime.date | None = None,
) -> datetime.date:
    """Where an update of ``index`` starts reading, as a scrape date.

    The newest of the documents' ``scraped_at`` and ``mark``, else the
    newest decision (a decision is scraped after it is taken), less
    ``overlap_days``.

    Raises
    ------
    UpdateIndexError
        When the index holds no scrape date and no decision date.
    """
    known = [day for day in (newest_scraped(client, index), mark) if day]
    newest = max(known) if known else newest_decision(client, index)
    if newest is None:
        raise UpdateIndexError(
            "no dated decision to start from: give --since."
        )
    return newest - datetime.timedelta(days=overlap_days)


def write_index(client: Any, alias: str) -> str:
    """The one index behind ``alias``, which the update writes.

    Raises
    ------
    UpdateIndexError
        When the alias names no index or several, or the index keys its
        records as numbers (``record_key`` mapped as a number would refuse
        entscheidsuche's ids).
    """
    state = alias_state(client, alias)
    if not state.exists:
        raise UpdateIndexError(f"'{alias}' has no index.")
    if len(state.indices) != 1:
        raise UpdateIndexError(
            f"'{alias}' points at several indexes "
            f"({', '.join(state.indices)}): update one at a time."
        )
    [index] = state.indices
    mappings = _body(client.indices.get_mapping(index=index))
    properties = (
        (mappings.get(index) or {}).get("mappings", {}).get("properties", {})
    )
    kind = (properties.get("record_key") or {}).get("type")
    if kind in _NUMERIC_TYPES:
        raise UpdateIndexError(
            f"'{index}' maps record_key as {kind}: entscheidsuche ids would "
            "be refused."
        )
    return index


def _write_blocked(client: Any, index: str) -> bool:
    settings = _body(
        client.indices.get_settings(index=index, name="index.blocks.write")
    )
    value = (
        ((settings.get(index) or {}).get("settings") or {})
        .get("index", {})
        .get("blocks", {})
        .get("write")
    )
    return str(value).lower() == "true"


@contextmanager
def writable(client: Any, index: str) -> Iterator[None]:
    """Lift the write block of ``index`` (``es-legal-setup``) while writing.

    The block is put back afterwards, also when the writing fails.
    """
    blocked = _write_blocked(client, index)
    if blocked:
        client.indices.put_settings(
            index=index, settings={"index.blocks.write": False}
        )
    try:
        yield
    finally:
        if blocked:
            client.indices.put_settings(
                index=index, settings={"index.blocks.write": True}
            )


def held_records(
    client: Any, index: str, record_keys: Sequence[str]
) -> dict[str, dict[str, Any]]:
    """The documents of ``record_keys`` that ``index`` holds.

    Returns
    -------
    dict[str, dict[str, Any]]
        ``record_key`` → its :data:`HELD_FIELDS`.
    """
    if not record_keys:
        return {}
    response = _body(
        client.search(
            index=index,
            query={"ids": {"values": list(record_keys)}},
            size=len(record_keys),
            source=list(HELD_FIELDS),
        )
    )
    return {
        str(hit.get("_id")): hit.get("_source") or {}
        for hit in response.get("hits", {}).get("hits", [])
    }


def needs_reading(
    held: dict[str, Any] | None,
    record: dict[str, Any],
    *,
    rescraped: bool,
) -> str:
    """Whether a listed record must be downloaded, and why.

    Parameters
    ----------
    held
        The indexed document's :data:`HELD_FIELDS`, or ``None``.
    record
        The listed record (``id``, ``scrapedate``).
    rescraped
        Also download a held record entscheidsuche scraped again since it
        was indexed (re-scrapes come in waves of tens of thousands).

    Returns
    -------
    str
        ``"new"`` (not in the index), ``"truncated"`` (indexed with its cut
        text: its original is downloaded again), ``"rescraped"``, or ``""``
        when the indexed document stands.
    """
    if held is None:
        return "new"
    if held.get("truncated"):
        return "truncated"
    if rescraped:
        scraped = iso_day(record.get("scrapedate"))
        indexed = iso_day(held.get("scraped_at"))
        if scraped and (indexed is None or scraped > indexed):
            return "rescraped"
    return ""


def bulk_write(
    client: Any,
    index: str,
    documents: Iterable[dict[str, Any]],
    *,
    chunk_size: int,
    on_failure: Any = None,
) -> tuple[int, int]:
    """Write ``documents`` into ``index`` under their ``record_key``.

    A rejected document is counted (and passed to ``on_failure``); a
    transport failure that survives the retries propagates.

    Returns
    -------
    tuple[int, int]
        The documents written and those rejected.
    """
    from elasticsearch.helpers import streaming_bulk

    written = failed = 0
    for ok, item in streaming_bulk(
        client,
        (
            bulk_index_action(index, str(document["record_key"]), document)
            for document in documents
        ),
        chunk_size=chunk_size,
        raise_on_error=False,
        max_retries=3,
        initial_backoff=2,
        request_timeout=_REQUEST_TIMEOUT_S,
    ):
        if ok:
            written += 1
        else:
            failed += 1
            if on_failure is not None:
                on_failure(item)
    return written, failed
