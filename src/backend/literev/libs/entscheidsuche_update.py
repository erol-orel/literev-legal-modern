"""Keep case-law indexes current from entscheidsuche.ch, by scrape date.

Shared by the two incremental commands: ``update_entscheidsuche`` (every
registered source, in the importer's document shape) and
``update_geneva_chambers`` (the Geneva chambers, in the export's shape).

- **Reading by scrape date.** entscheidsuche stamps each record with the day
  it scraped it (``scrapedate``); the mapped document keeps it as
  ``scraped_at``. An update reads the records scraped on or after a start
  date (:func:`scrape_query`), oldest scraped first, so a decision published
  months after it was taken is read the week it appears, whatever its
  decision date. 44 % of the records carry the placeholder scrape date
  ``2023-01-01`` (:data:`PLACEHOLDER_SCRAPE_DATE`), which is no date at all.
- **The high-water mark** of ``update_entscheidsuche`` lives in the index
  mapping's ``_meta`` (:func:`update_state`, :func:`save_update_state`): the
  newest real scrape date a run listed from its default start, seeded on the
  first run from the newest real ``scraped_at`` of the documents (what the
  importer read). Once set, no other writer (the importer, a run with a later
  ``--since``) moves it. Records that failed (rejected, or listed but not
  returned) are kept beside it by id and read again by id, in at most
  :data:`RETRY_RUNS` runs, then given up; beyond :data:`RETRY_MAX`, a floor
  holds the listing back to the oldest of them instead. The importer keeps
  the documents it had rejected the same way (:func:`record_failed`). A
  rebuild carries this state into the new index
  (:func:`carried_update_meta`). The Geneva chambers keep the
  older rule: the newest ``scraped_at`` of the documents written
  (:func:`start_date`).
- **Writing** goes through the source's alias with ``require_alias`` when it
  is one (:func:`write_target`, :func:`bulk_write`), so a rebuild that swaps
  the alias during a run is written into, never re-created as a dynamic
  index; the write block of the index behind it is lifted for the writing
  only (:func:`writable`).
"""

from __future__ import annotations

import datetime

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any, NamedTuple

from literev.libs.entscheidsuche import DECISION_INDEX_PREFIX
from literev.libs.search import FRESHNESS_BODY
from lr_search import alias_state, bulk_index_action

#: Key of the update's state in an index's mapping ``_meta``.
UPDATE_META_KEY = "lr_entscheidsuche_update"
#: The scrape date entscheidsuche gives the records of scrapers that set
#: none (356,865 of 805,147 records in December 2026): not a scrape date.
PLACEHOLDER_SCRAPE_DATE = datetime.date(2023, 1, 1)
#: What the listing of an update reads of each record: enough to tell which
#: records the index lacks and where to retry them, a few hundred bytes
#: instead of the whole text.
LISTING_FIELDS: tuple[str, ...] = ("id", "scrapedate", "date")
#: Fields of an indexed document the update compares with the listing.
HELD_FIELDS: tuple[str, ...] = (
    "scraped_at",
    "truncated",
    "full_text_attempts",
    "full_text_attempted",
)
#: A text cut upstream whose original did not download is tried again at
#: most this often…
FULL_TEXT_RETRY_DAYS = 28
#: …and this many times in all (the import counts as one when it left no
#: count): scanned PDFs without a text layer never download.
FULL_TEXT_MAX_ATTEMPTS = 3
#: Runs in which a record that failed (rejected, or listed but not returned)
#: is read again by its id; failing in all of them, it is given up.
RETRY_RUNS = 3
#: Failed records kept for retry per source. More in one run point at a
#: cause to fix (a mapping conflict, an outage), not at records to chase one
#: by one: the others are not kept by id; the listing starts from the oldest
#: of them instead (the floor, :class:`UpdateState`) until a run reads them.
RETRY_MAX = 100
#: Given-up records kept in ``_meta`` (the latest): named for the operator,
#: and passed over when a later listing holds them again, unless scraped
#: again since they were given up.
GIVEN_UP_KEPT = 20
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


def real_scrape_day(value: Any, today: datetime.date) -> datetime.date | None:
    """The scrape date ``value`` when it is one: not the placeholder
    ``2023-01-01``, not in the future."""
    day = iso_day(value)
    if day is None or day == PLACEHOLDER_SCRAPE_DATE or day > today:
        return None
    return day


def _placeholder_range(field: str) -> dict[str, Any]:
    # A range, not a term: matches the placeholder whether the field is a
    # date or a keyword ("2023-01-01" or "2023-01-01T00:00:00").
    day = PLACEHOLDER_SCRAPE_DATE
    return {
        "range": {
            field: {
                "gte": day.isoformat(),
                "lt": (day + datetime.timedelta(days=1)).isoformat(),
            }
        }
    }


def newest_scraped(
    client: Any, index: str, *, real_only: bool = False
) -> datetime.date | None:
    """The newest scrape date of the entscheidsuche records in ``index``.

    The documents mapped from entscheidsuche carry it (``scraped_at``); the
    Geneva export's do not. A date in the future is not taken, nor, with
    ``real_only``, the placeholder ``2023-01-01``. ``None`` when no document
    has one.
    """
    query: dict[str, Any] = {"range": {"scraped_at": {"lte": "now/d"}}}
    if real_only:
        query = {
            "bool": {
                "filter": [query],
                "must_not": [_placeholder_range("scraped_at")],
            }
        }
    response = _body(
        client.search(
            index=index,
            size=1,
            query=query,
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


class Retry(NamedTuple):
    """A record kept to read again by its id.

    Attributes
    ----------
    runs
        The runs that failed it (rejected, or listed but not returned); 0
        when it is only owed a read (a read by id that ended short).
    scraped
        Its scrape date as listed (``""`` when unknown): where a ``--since``
        that lists it again starts.
    """

    runs: int
    scraped: str = ""


@dataclass(frozen=True, slots=True)
class UpdateState:
    """Where ``update_entscheidsuche`` stands on one index.

    Attributes
    ----------
    mark
        ``scraped_through``: every record scraped before it (less the
        overlap) was read, or was held when the update first ran, but for
        the records kept below.
    retries
        ``record_key`` → its :class:`Retry`: read again by id by the next
        run, given up after :data:`RETRY_RUNS` more failing runs.
    given_up
        The latest records given up, as ``(record_key, day)``: passed over
        when listed, until scraped again after ``day``, found indexed whole,
        or cleared by ``--forget-retries``.
    baseline
        The day a run listing every record (``--since 2023-01-01``) last
        finished.
    dropped_since, dropped_decided
        The floor (:class:`Floor`) of the failed records beyond the
        :data:`RETRY_MAX` kept by id, listed again by date instead: the
        listing and the decided window start no later than
        ``dropped_since``, the decided window no later than
        ``dropped_decided``, until a run from the floor ends with none left
        over.
    """

    mark: datetime.date | None = None
    retries: Mapping[str, Retry] = field(default_factory=dict)
    given_up: tuple[tuple[str, str], ...] = ()
    baseline: datetime.date | None = None
    dropped_since: datetime.date | None = None
    dropped_decided: datetime.date | None = None


def earliest(*days: datetime.date | None) -> datetime.date | None:
    """The earliest of ``days`` that are set, or ``None``."""
    present = [day for day in days if day is not None]
    return min(present) if present else None


@dataclass(frozen=True, slots=True)
class Floor:
    """Where a listing starts to hold failed records again.

    Attributes
    ----------
    since
        The oldest real scrape date of the records (:func:`real_scrape_day`).
    decided
        The oldest decision date of those without one (placeholder, missing
        or future scrape date).
    undated
        Records with neither: only a baseline run lists them again.
    """

    since: datetime.date | None = None
    decided: datetime.date | None = None
    undated: int = 0


def floor_of(dates: Iterable[tuple[str, str]], today: datetime.date) -> Floor:
    """The :class:`Floor` of records given as ``(scrape date, decision
    date)``."""
    since: list[datetime.date] = []
    decided: list[datetime.date] = []
    undated = 0
    for scraped, decision in dates:
        day = real_scrape_day(scraped, today)
        if day is not None:
            since.append(day)
            continue
        decision_day = iso_day(decision)
        if decision_day is not None and decision_day <= today:
            decided.append(decision_day)
        else:
            undated += 1
    return Floor(earliest(*since), earliest(*decided), undated)


def keep_failed(
    retries: dict[str, Retry], failed: Iterable[tuple[str, Retry]]
) -> list[str]:
    """Keep ``failed`` records in ``retries``, oldest scraped first, up to
    :data:`RETRY_MAX` in all; a record kept already stays as it is.

    Returns
    -------
    list[str]
        The records beyond :data:`RETRY_MAX`, not kept.
    """
    dropped = []
    for key, retry in sorted(
        failed, key=lambda item: (item[1].scraped, item[0])
    ):
        if key in retries:
            continue
        if len(retries) < RETRY_MAX:
            retries[key] = retry
        else:
            dropped.append(key)
    return dropped


def _meta(client: Any, name: str) -> tuple[str, dict[str, Any]]:
    """The one index behind ``name`` (an alias or an index) and its
    ``_meta``.

    Raises
    ------
    UpdateIndexError
        When ``name`` names several indexes or none.
    """
    mappings = _body(client.indices.get_mapping(index=name))
    if len(mappings) != 1:
        raise UpdateIndexError(
            f"'{name}' names {len(mappings)} indexes: the update keeps its "
            "state on one."
        )
    [(index, entry)] = mappings.items()
    meta = ((entry or {}).get("mappings") or {}).get("_meta")
    return index, dict(meta) if isinstance(meta, dict) else {}


def _runs(value: Any) -> int:
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 1


def _state(kept: Any) -> UpdateState:
    if not isinstance(kept, dict):
        return UpdateState()
    retries = {
        str(entry["id"]): Retry(
            _runs(entry.get("runs", 1)), str(entry.get("scraped") or "")
        )
        for entry in kept.get("retries") or []
        if isinstance(entry, dict) and entry.get("id")
    }
    given_up = tuple(
        (str(entry["id"]), str(entry.get("on") or ""))
        for entry in kept.get("given_up") or []
        if isinstance(entry, dict) and entry.get("id")
    )
    return UpdateState(
        mark=iso_day(kept.get("scraped_through")),
        retries=retries,
        given_up=given_up,
        baseline=iso_day(kept.get("baseline_completed")),
        dropped_since=iso_day(kept.get("dropped_since")),
        dropped_decided=iso_day(kept.get("dropped_decided_since")),
    )


def update_state(client: Any, name: str) -> UpdateState:
    """The update's state kept in the ``_meta`` of the index behind
    ``name``."""
    return _state(_meta(client, name)[1].get(UPDATE_META_KEY))


def save_update_state(client: Any, name: str, state: UpdateState) -> None:
    """Keep ``state`` in the ``_meta`` of the index behind ``name``.

    The mark and the baseline day never move back (a state without them
    keeps the held ones); the retries, the given-up records (the latest
    :data:`GIVEN_UP_KEPT`) and the floor are written as given: a writer
    that must keep another's entries merges them first (re-read with
    :func:`update_state`). Elasticsearch replaces
    ``_meta`` as a whole, so its other keys (the case-law mapping version)
    are written back with it; ``name`` is resolved to its index first, so an
    alias never reads an empty ``_meta`` and writes it back without them.
    The write block does not stop a mapping update.
    """
    index, meta = _meta(client, name)
    held = _state(meta.get(UPDATE_META_KEY))
    kept: dict[str, Any] = {}
    marks = [day for day in (held.mark, state.mark) if day]
    if marks:
        kept["scraped_through"] = max(marks).isoformat()
    if state.retries:
        kept["retries"] = [
            {"id": key, "runs": retry.runs}
            | ({"scraped": retry.scraped} if retry.scraped else {})
            for key, retry in sorted(state.retries.items())
        ]
    if state.given_up:
        kept["given_up"] = [
            {"id": key, "on": day}
            for key, day in state.given_up[-GIVEN_UP_KEPT:]
        ]
    baselines = [day for day in (held.baseline, state.baseline) if day]
    if baselines:
        kept["baseline_completed"] = max(baselines).isoformat()
    if state.dropped_since:
        kept["dropped_since"] = state.dropped_since.isoformat()
    if state.dropped_decided:
        kept["dropped_decided_since"] = state.dropped_decided.isoformat()
    previous = meta.get(UPDATE_META_KEY)
    if not isinstance(previous, dict):
        previous = {}
    if {k: v for k, v in previous.items() if k != "recorded_at"} == kept:
        return
    kept["recorded_at"] = datetime.datetime.now(datetime.UTC).isoformat(
        timespec="seconds"
    )
    meta[UPDATE_META_KEY] = kept
    client.indices.put_mapping(index=index, meta=meta)


def record_failed(
    client: Any,
    name: str,
    failed: Mapping[str, tuple[str, str]],
    today: datetime.date,
) -> Floor:
    """Keep the records an import failed to write, for the update to read
    again: by id (:func:`keep_failed`), the others by their floor.

    Parameters
    ----------
    client
        The Elasticsearch client.
    name
        The source's index, or its alias (resolved to its one index).
    failed
        ``record_key`` → ``(scrape date, decision date)`` of the rejected
        documents.
    today
        Scrape dates after it are no dates.

    Returns
    -------
    Floor
        The floor of the records beyond :data:`RETRY_MAX` (empty when all
        were kept by id).
    """
    state = update_state(client, name)
    retries = dict(state.retries)
    dropped = keep_failed(
        retries,
        ((key, Retry(1, scraped)) for key, (scraped, _) in failed.items()),
    )
    floor = floor_of((failed[key] for key in dropped), today)
    save_update_state(
        client,
        name,
        replace(
            state,
            retries=retries,
            dropped_since=earliest(state.dropped_since, floor.since),
            dropped_decided=earliest(state.dropped_decided, floor.decided),
        ),
    )
    return floor


def carried_update_meta(client: Any, indices: Sequence[str]) -> dict[str, Any]:
    """The update's state of ``indices``, for the index that replaces them.

    A rebuild (``reindex_case_law``) copies the documents into a new index
    created with the case-law ``_meta`` only; without this, the update's
    mark, retries and baseline would go with the old index, and the next
    run would seed its mark again from the documents. Read before the copy
    starts, so it claims no more than the copy holds.

    Returns
    -------
    dict[str, Any]
        ``{UPDATE_META_KEY: state}`` to merge into the new index's
        ``_meta``, or ``{}`` when no index, or more than one differing,
        holds a state.
    """
    mappings = _body(client.indices.get_mapping(index=list(indices)))
    states = []
    for entry in mappings.values():
        meta = ((entry or {}).get("mappings") or {}).get("_meta") or {}
        kept = meta.get(UPDATE_META_KEY) if isinstance(meta, dict) else None
        if isinstance(kept, dict) and kept not in states:
            states.append(kept)
    return {UPDATE_META_KEY: states[0]} if len(states) == 1 else {}


def start_date(client: Any, index: str, overlap_days: int) -> datetime.date:
    """Where an update of a Geneva chamber starts reading, as a scrape date.

    The newest ``scraped_at`` of the documents, else the newest decision (a
    decision is scraped after it is taken), less ``overlap_days``.

    Raises
    ------
    UpdateIndexError
        When the index holds no scrape date and no decision date.
    """
    newest = newest_scraped(client, index) or newest_decision(client, index)
    if newest is None:
        raise UpdateIndexError(
            "no dated decision to start from: give --since."
        )
    return newest - datetime.timedelta(days=overlap_days)


@dataclass(frozen=True, slots=True)
class WriteTarget:
    """Where an update writes a source.

    Attributes
    ----------
    name
        The source's alias (or its concrete index, for an index imported
        before aliases were used): what the bulk requests name.
    index
        The one index behind it, whose write block and ``_meta`` the update
        handles.
    through_alias
        ``name`` is an alias: the bulk requests carry ``require_alias``.
    """

    name: str
    index: str
    through_alias: bool


def write_target(client: Any, alias: str) -> WriteTarget:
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
    return WriteTarget(alias, index, not state.concrete)


def still_behind(client: Any, target: WriteTarget) -> bool:
    """Whether ``target.name`` still points at ``target.index`` alone (no
    rebuild swapped it during the run)."""
    return alias_state(client, target.name).indices == (target.index,)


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

    The block is put back afterwards, also when the writing fails, unless
    the index is gone (a rebuild replaced it meanwhile).
    """
    blocked = _write_blocked(client, index)
    if blocked:
        client.indices.put_settings(
            index=index, settings={"index.blocks.write": False}
        )
    try:
        yield
    finally:
        if blocked and client.indices.exists(index=index):
            client.indices.put_settings(
                index=index, settings={"index.blocks.write": True}
            )


def complete_search(client: Any, **request: Any) -> dict[str, Any]:
    """A search whose answer covers every shard, or an error.

    A partial answer would make records the index holds look absent (and
    written again, or taken for new).

    Raises
    ------
    UpdateIndexError
        When the search timed out or a shard failed.
    """
    response = _body(
        client.search(allow_partial_search_results=False, **request)
    )
    failed = (response.get("_shards") or {}).get("failed") or 0
    if response.get("timed_out") or failed:
        raise UpdateIndexError(
            f"a search of '{request.get('index')}' answered for part of the "
            "index only (timed out or a shard failed); run again later."
        )
    return response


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
    response = complete_search(
        client,
        index=index,
        query={"ids": {"values": list(record_keys)}},
        size=len(record_keys),
        source=list(HELD_FIELDS),
    )
    return {
        str(hit.get("_id")): hit.get("_source") or {}
        for hit in response.get("hits", {}).get("hits", [])
    }


def full_text_due(held: dict[str, Any], today: datetime.date) -> bool:
    """Whether the original of a document indexed with a cut text is
    downloaded again now.

    At most :data:`FULL_TEXT_MAX_ATTEMPTS` times in all (an import that left
    no count counts as one), :data:`FULL_TEXT_RETRY_DAYS` apart.
    """
    attempts = held.get("full_text_attempts")
    if not isinstance(attempts, int):
        attempts = 1
    if attempts >= FULL_TEXT_MAX_ATTEMPTS:
        return False
    attempted = iso_day(held.get("full_text_attempted"))
    return attempted is None or (today - attempted).days >= (
        FULL_TEXT_RETRY_DAYS
    )


def needs_reading(
    held: dict[str, Any] | None,
    record: dict[str, Any],
    *,
    rescraped: bool,
    today: datetime.date,
) -> str:
    """Whether a listed record must be downloaded, and why.

    Parameters
    ----------
    held
        The indexed document's :data:`HELD_FIELDS`, or ``None``.
    record
        The listed record (:data:`LISTING_FIELDS`).
    rescraped
        Also download a held record entscheidsuche scraped again since it
        was indexed (re-scrapes come in waves of tens of thousands).
    today
        For the wait between two downloads of a cut text's original.

    Returns
    -------
    str
        ``"new"`` (not in the index), ``"truncated"`` (indexed with its cut
        text, and its original is due again: :func:`full_text_due`),
        ``"rescraped"``, or ``""`` when the indexed document stands.
    """
    if held is None:
        return "new"
    if held.get("truncated"):
        return "truncated" if full_text_due(held, today) else ""
    if rescraped:
        scraped = iso_day(record.get("scrapedate"))
        indexed = iso_day(held.get("scraped_at"))
        if scraped and (indexed is None or scraped > indexed):
            return "rescraped"
    return ""


def bulk_write(
    client: Any,
    target: str,
    documents: Iterable[dict[str, Any]],
    *,
    chunk_size: int,
    on_failure: Any = None,
    require_alias: bool = False,
) -> tuple[int, int]:
    """Write ``documents`` into ``target`` under their ``record_key``.

    A rejected document is counted (and passed to ``on_failure``); a
    transport failure that survives the retries propagates. With
    ``require_alias``, a ``target`` that is no longer an alias rejects the
    documents instead of being created as an index.

    Returns
    -------
    tuple[int, int]
        The documents written and those rejected.
    """
    from elasticsearch.helpers import streaming_bulk

    options: dict[str, Any] = {"require_alias": True} if require_alias else {}
    written = failed = 0
    for ok, item in streaming_bulk(
        client,
        (
            bulk_index_action(target, str(document["record_key"]), document)
            for document in documents
        ),
        chunk_size=chunk_size,
        raise_on_error=False,
        max_retries=3,
        initial_backoff=2,
        request_timeout=_REQUEST_TIMEOUT_S,
        **options,
    ):
        if ok:
            written += 1
        else:
            failed += 1
            if on_failure is not None:
                on_failure(item)
    return written, failed
