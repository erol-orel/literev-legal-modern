"""Tests for keeping the entscheidsuche sources current (by scrape date).

The records are the real fixtures of ``test_entscheidsuche``
(``data/entscheidsuche/``), copied under other ids and dates where a test
needs several records of one court. The entscheidsuche endpoint is a fake
that evaluates the filters, sort, ``search_after``, size and ``_source`` the
update sends; Elasticsearch is a fake cluster, except in the test marked for
a disposable cluster (``TEST_ES_URL``, never ``ES_HOST_URL``).
"""

from __future__ import annotations

import copy
import datetime
import fcntl
import io
import json
import os
import re
import uuid

from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
import requests

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from literev.libs import entscheidsuche_update
from literev.libs.entscheidsuche import (
    COURTS_BY_SOURCE,
    SOURCE_FIELDS,
    map_hit,
)
from literev.libs.entscheidsuche_update import (
    LISTING_FIELDS,
    UPDATE_META_KEY,
    Retry,
    UpdateIndexError,
    UpdateState,
    bulk_write,
    carried_update_meta,
    ids_query,
    needs_reading,
    save_update_state,
    scrape_query,
    start_date,
    update_state,
)
from literev.libs.sources import SOURCES_BY_KEY
from literev.management.commands import reindex_case_law
from literev.management.commands import update_entscheidsuche as command
from lr_search import AliasState, case_law_index_body

DATA = Path(__file__).parent / "data" / "entscheidsuche"


@pytest.fixture(autouse=True)
def lock_directory(settings: Any, tmp_path: Path) -> Path:
    """Each test takes the update's lock in its own directory."""
    settings.LITEREV_CACHE_DIR = tmp_path
    return tmp_path


BGER = "CH_BGer_006_6B-1374-2021_2023-01-18"
ZH_OG = "ZH_OG_002_UH110338_2013-01-08"
LU_RR = "LU_RR_001_RRE-Nr--1191_2025-11-04"
PRACTICE = json.loads((DATA / "practice_records.json").read_text())


def fixture(name: str) -> dict[str, Any]:
    if name in PRACTICE:
        return copy.deepcopy(PRACTICE[name])
    return json.loads((DATA / f"{name}.json").read_text())


def bger(number: int, decided: str, scraped: str) -> dict[str, Any]:
    """The Federal Supreme Court fixture under another id and dates."""
    record = fixture(BGER)
    record["id"] = f"CH_BGer_006_6B-{number}-2026_{decided}"
    record["date"] = decided
    record["scrapedate"] = scraped
    return record


def indexed(record: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """The document an earlier import wrote for ``record``."""
    court = COURTS_BY_SOURCE["bundesgericht"]
    document = map_hit(record, collector_name=court.source, court=court)
    assert document is not None
    return {**document, **changes}


# -- queries ------------------------------------------------------------------


def test_scrape_query_reads_by_scrape_date_or_recent_decision() -> None:
    court = COURTS_BY_SOURCE["bundesgericht"]
    body = scrape_query(
        court.es_filter(),
        datetime.date(2026, 11, 20),
        decided_since=datetime.date(2026, 11, 25),
    )
    prefix, selection, window = body["query"]["bool"]["filter"]
    assert prefix == {"prefix": {"_index": "entscheidsuche.v2-"}}
    assert selection == court.es_filter()
    assert window["bool"]["minimum_should_match"] == 1
    assert window["bool"]["should"] == [
        {"range": {"scrapedate": {"gte": "2026-11-20"}}},
        {"bool": {"must_not": [{"exists": {"field": "scrapedate"}}]}},
        {"range": {"date": {"gte": "2026-11-25"}}},
    ]
    assert body["sort"] == [
        {"scrapedate": {"order": "asc", "unmapped_type": "date"}},
        {"id": "asc"},
    ]
    # No start: every record of the court.
    assert (
        len(scrape_query(court.es_filter(), None)["query"]["bool"]["filter"])
        == 2
    )


def test_ids_query_reads_the_listed_records_in_scrape_order() -> None:
    court = COURTS_BY_SOURCE["zh_og"]
    body = ids_query(court.es_filter(), ["a", "b"])
    assert {"terms": {"id": ["a", "b"]}} in body["query"]["bool"]["filter"]
    assert court.es_filter() in body["query"]["bool"]["filter"]
    assert body["sort"][0] == {
        "scrapedate": {"order": "asc", "unmapped_type": "date"}
    }


CUT = {"scraped_at": "2026-07-03", "truncated": True}


@pytest.mark.parametrize(
    ("held", "rescraped", "expected"),
    [
        (None, False, "new"),
        # Cut by an import (no count): its original is tried again.
        (CUT, False, "truncated"),
        # Cut, tried by an update 10 days ago: not yet; 28 days: again.
        (
            {
                **CUT,
                "full_text_attempts": 1,
                "full_text_attempted": "2026-11-29",
            },
            False,
            "",
        ),
        (
            {
                **CUT,
                "full_text_attempts": 2,
                "full_text_attempted": "2026-11-11",
            },
            False,
            "truncated",
        ),
        # Three tries in all, then never again.
        (
            {
                **CUT,
                "full_text_attempts": 3,
                "full_text_attempted": "2026-01-01",
            },
            False,
            "",
        ),
        ({"scraped_at": "2026-07-03", "truncated": False}, False, ""),
        ({"scraped_at": "2026-07-03", "truncated": False}, True, "rescraped"),
        ({"scraped_at": "2026-12-01", "truncated": False}, True, ""),
        ({"scraped_at": None}, True, "rescraped"),
    ],
)
def test_needs_reading(
    held: dict[str, Any] | None, rescraped: bool, expected: str
) -> None:
    record = {"id": "x", "scrapedate": "2026-12-01T03:00:00"}
    today = datetime.date(2026, 12, 9)
    assert (
        needs_reading(held, record, rescraped=rescraped, today=today)
        == expected
    )


# -- fakes --------------------------------------------------------------------


class FakeResponse:
    def __init__(
        self,
        payload: Any = None,
        status_code: int = 200,
        content: bytes = b"",
        content_type: str = "application/json",
    ) -> None:
        self.payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)
        self.content = content
        self.headers = {"Content-Type": content_type}

    def json(self) -> Any:
        return self.payload


def _matches(clause: dict[str, Any], record: dict[str, Any]) -> bool:
    """The subset of the Elasticsearch query language the update sends."""
    [(kind, spec)] = clause.items()
    if kind == "prefix":
        return True
    if kind == "term":
        [(name, value)] = spec.items()
        assert name == "hierarchy"
        return value in record["hierarchy"]
    if kind == "terms":
        [(name, values)] = spec.items()
        if name == "hierarchy":
            return any(code in record["hierarchy"] for code in values)
        assert name == "id"
        return record["id"] in values
    if kind == "range":
        [(name, bounds)] = spec.items()
        value = str(record.get(name) or "")[:10]
        return bool(value) and value >= bounds["gte"]
    if kind == "exists":
        return spec["field"] in record
    assert kind == "bool", clause
    return (
        all(_matches(c, record) for c in spec.get("filter", []))
        and (
            not spec.get("should")
            or any(_matches(c, record) for c in spec["should"])
        )
        and not any(_matches(c, record) for c in spec.get("must_not", []))
    )


def _sort_key(record: dict[str, Any]) -> tuple[str, str]:
    return (str(record.get("scrapedate") or ""), record["id"])


class FakeEntscheidsuche:
    """The search endpoint over ``records``, and originals by URL."""

    def __init__(
        self,
        records: list[dict[str, Any]],
        documents: dict[str, FakeResponse] | None = None,
        *,
        down: bool = False,
    ) -> None:
        self.records = records
        self.documents = documents or {}
        self.down = down
        self.bodies: list[dict[str, Any]] = []
        self.downloads: list[str] = []

    def post(
        self, url: str, *, json: dict[str, Any], **_: Any
    ) -> FakeResponse:
        self.bodies.append(json)
        if self.down:
            raise requests.ConnectionError("entscheidsuche is down")
        found = sorted(
            (
                r
                for r in self.records
                if all(_matches(c, r) for c in json["query"]["bool"]["filter"])
            ),
            key=_sort_key,
        )
        after = json.get("search_after")
        rest = [r for r in found if not after or _sort_key(r) > tuple(after)]
        fields = json["_source"]
        hits = [
            {
                "_source": (
                    {k: r[k] for k in fields if k in r}
                    if fields == list(LISTING_FIELDS)
                    else copy.deepcopy(r)
                ),
                "sort": list(_sort_key(r)),
            }
            for r in rest[: json["size"]]
        ]
        return FakeResponse(
            {
                "timed_out": False,
                "_shards": {"total": 77, "successful": 77, "failed": 0},
                "hits": {
                    "total": {"value": len(found), "relation": "eq"},
                    "hits": hits,
                },
            }
        )

    def get(self, url: str, **_: Any) -> FakeResponse:
        self.downloads.append(url)
        return self.documents.get(url, FakeResponse(status_code=404))

    def listings(self) -> list[dict[str, Any]]:
        return [b for b in self.bodies if b["_source"] == list(LISTING_FIELDS)]

    def readings(self) -> list[dict[str, Any]]:
        return [b for b in self.bodies if b["_source"] == list(SOURCE_FIELDS)]


class FakeIndices:
    def __init__(self, cluster: FakeCluster) -> None:
        self.cluster = cluster

    def exists_alias(self, name: str) -> bool:
        return name in self.cluster.aliases

    def get_alias(self, name: str) -> dict[str, Any]:
        return {
            index: {"aliases": {name: {}}}
            for index in self.cluster.aliases[name]
        }

    def exists(self, index: str) -> bool:
        return index in self.cluster.store

    def _names(self, index: str | list[str]) -> list[str]:
        """The indexes behind ``index`` (aliases resolved)."""
        names = index if isinstance(index, list) else [index]
        return [
            name
            for each in names
            for name in self.cluster.aliases.get(each, [each])
        ]

    def get_mapping(self, index: str | list[str]) -> dict[str, Any]:
        # Keyed by index, as Elasticsearch answers for an alias.
        answer: dict[str, Any] = {}
        for name in self._names(index):
            mappings: dict[str, Any] = {
                "properties": {"record_key": {"type": "text"}}
            }
            if self.cluster.meta.get(name):
                mappings["_meta"] = copy.deepcopy(self.cluster.meta[name])
            answer[name] = {"mappings": mappings}
        return answer

    def put_mapping(self, index: str, meta: dict[str, Any]) -> None:
        # Elasticsearch replaces _meta as a whole, on every index behind.
        for name in self._names(index):
            self.cluster.meta[name] = copy.deepcopy(meta)

    def get_settings(self, index: str, name: str) -> dict[str, Any]:
        blocked = "true" if index in self.cluster.blocked else "false"
        return {index: {"settings": {"index": {"blocks": {"write": blocked}}}}}

    def put_settings(self, index: str, settings: dict[str, Any]) -> None:
        self.cluster.settings_calls.append((index, settings))
        if settings["index.blocks.write"]:
            self.cluster.blocked.add(index)
        else:
            self.cluster.blocked.discard(index)

    def refresh(self, index: str) -> None:
        self.cluster.refreshed.append(index)


class FakeCluster:
    """Source aliases over one index each, holding ``documents``."""

    def __init__(self, documents: dict[str, list[dict[str, Any]]]) -> None:
        self.store = {
            f"{source}-1": {d["record_key"]: d for d in docs}
            for source, docs in documents.items()
        }
        self.aliases = {source: [f"{source}-1"] for source in documents}
        self.meta: dict[str, dict[str, Any]] = {
            index: {"lr_case_law_mapping": 1} for index in self.store
        }
        self.indices = FakeIndices(self)
        self.blocked: set[str] = set()
        self.settings_calls: list[tuple[str, dict[str, Any]]] = []
        self.refreshed: list[str] = []
        self.written: list[str] = []
        self.rejected: set[str] = set()
        self.timed_out = False
        # Called before the first document is written (a rebuild swapping
        # the alias meanwhile, a cluster going away).
        self.before_writing: Any = None

    def ping(self) -> bool:
        return True

    def _documents(self, index: str) -> dict[str, dict[str, Any]]:
        names = self.aliases.get(index, [index])
        return {k: v for name in names for k, v in self.store[name].items()}

    def search(self, index: str, **kwargs: Any) -> dict[str, Any]:
        documents = self._documents(index)
        today = datetime.date.today().isoformat()
        if "aggs" in kwargs:
            dates = [
                d["decision_date"]
                for d in documents.values()
                if d.get("decision_date") and d["decision_date"] <= today
            ]
            latest = {"value_as_string": max(dates)} if dates else {}
            return {"aggregations": {"decided": {"latest": latest}}}
        query = kwargs["query"]
        if "ids" in query:
            assert kwargs["allow_partial_search_results"] is False
            wanted = query["ids"]["values"]
            return {
                "timed_out": self.timed_out,
                "hits": {
                    "hits": [
                        {
                            "_id": key,
                            "_source": {
                                f: documents[key].get(f)
                                for f in kwargs["source"]
                            },
                        }
                        for key in wanted
                        if key in documents
                    ]
                },
            }
        # newest_scraped: the newest scraped_at that is not in the future
        # (nor the placeholder, real_only).
        newest = {"range": {"scraped_at": {"lte": "now/d"}}}
        real_only = query != newest
        if real_only:
            assert query["bool"]["filter"] == [newest]
            assert query["bool"]["must_not"] == [
                {
                    "range": {
                        "scraped_at": {"gte": "2023-01-01", "lt": "2023-01-02"}
                    }
                }
            ]
        scraped = sorted(
            (
                d
                for d in documents.values()
                if d.get("scraped_at")
                and d["scraped_at"] <= today
                and not (real_only and d["scraped_at"][:10] == "2023-01-01")
            ),
            key=lambda d: d["scraped_at"],
            reverse=True,
        )
        return {
            "hits": {
                "hits": [
                    {"_id": d["record_key"], "_source": d}
                    for d in scraped[: kwargs["size"]]
                ]
            }
        }

    def streaming_bulk(
        self, _client: Any, actions: Iterable[dict[str, Any]], **kwargs: Any
    ) -> Iterator[tuple[bool, dict[str, Any]]]:
        first = True
        for action in actions:
            if first and self.before_writing is not None:
                self.before_writing()
            first = False
            name = action["_index"]
            if kwargs.get("require_alias") and name not in self.aliases:
                # Elasticsearch: index_not_found_exception, nothing created.
                yield False, {"index": {"_id": action["_id"], "status": 404}}
                continue
            [index] = self.aliases.get(name, [name])
            assert index in self.store, "never creates an index"
            assert index not in self.blocked, "write block lifted"
            if action["_id"] in self.rejected:
                yield False, {"index": {"_id": action["_id"], "error": "x"}}
                continue
            self.store[index][action["_id"]] = action["_source"]
            self.written.append(action["_id"])
            yield True, {}


#: The day the tests run on (the fixtures were scraped before it).
TODAY = datetime.date(2026, 12, 9)
WEEK = TODAY + datetime.timedelta(days=7)
MONTH = TODAY + datetime.timedelta(days=28)


def run(
    cluster: Any,
    session: FakeEntscheidsuche,
    *args: str,
    today: datetime.date = TODAY,
) -> tuple[str, str]:
    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(command.Command, "_client", return_value=cluster),
        mock.patch.object(command, "source_session", return_value=session),
        mock.patch(
            "elasticsearch.helpers.streaming_bulk", cluster.streaming_bulk
        ),
        mock.patch.object(command.timezone, "localdate", return_value=today),
    ):
        call_command(
            "update_entscheidsuche",
            "--delay",
            "0",
            *args,
            stdout=out,
            stderr=err,
        )
    return out.getvalue(), err.getvalue()


def federal_cluster() -> FakeCluster:
    """bundesgericht holds one decision of 2026-11-02, scraped 2026-11-10."""
    held = bger(100, "2026-11-02", "2026-11-10T04:00:00")
    return FakeCluster({"bundesgericht": [indexed(held)]})


# -- command ------------------------------------------------------------------


def test_adds_the_new_decisions_and_records_the_mark() -> None:
    cluster = federal_cluster()
    upstream = [
        bger(100, "2026-11-02", "2026-11-10T04:00:00"),  # held
        bger(101, "2026-11-20", "2026-11-28T04:00:00"),
        bger(102, "2026-11-25", "2026-12-01T04:00:00"),
        bger(1, "2026-06-01", "2026-10-01T04:00:00"),  # before the window
    ]
    session = FakeEntscheidsuche(upstream)
    out, err = run(cluster, session, "--source", "bundesgericht")
    assert cluster.written == [upstream[1]["id"], upstream[2]["id"]]
    added = cluster.store["bundesgericht-1"][upstream[2]["id"]]
    assert added["collector_name"] == "bundesgericht"
    assert added["scraped_at"] == "2026-12-01"
    # Since the newest scrape date held less 14 days; recent decisions too.
    assert (
        "bundesgericht: since 2026-10-27, decided since 2026-10-19: "
        "3 listed, 1 already indexed; 2 new, 0 updated, 0 skipped without "
        "text, 0 failed." in out
    )
    assert "1 source(s): 1 checked, 0 skipped (no index), 0 failed" in out
    assert "2 requests to entscheidsuche, 5 records received." in out
    assert err == ""
    # One listing request (the count says it is complete: no empty page),
    # light, then one request for the two records to write.
    [listing] = session.listings()
    assert listing["size"] == 1000
    [reading] = session.readings()
    assert {"terms": {"id": [upstream[1]["id"], upstream[2]["id"]]}} in (
        reading["query"]["bool"]["filter"]
    )
    # The mark: the newest scrape date the complete run listed, beside the
    # mapping's own _meta.
    assert cluster.meta["bundesgericht-1"] == {
        "lr_case_law_mapping": 1,
        UPDATE_META_KEY: {
            "scraped_through": "2026-12-01",
            "recorded_at": mock.ANY,
        },
    }
    assert cluster.refreshed == ["bundesgericht"]

    # The next run starts from the mark less the overlap, finds nothing to
    # read and downloads nothing.
    again = FakeEntscheidsuche(upstream)
    out, _ = run(cluster, again, "--source", "bundesgericht")
    assert cluster.written == [upstream[1]["id"], upstream[2]["id"]]
    assert (
        "since 2026-11-17, decided since 2026-11-11: 2 listed, 2 already "
        "indexed; 0 new" in out
    )
    assert len(again.bodies) == 1


def test_a_decision_published_late_is_read_by_its_scrape_date() -> None:
    # The index's newest decision is of November 2026; entscheidsuche
    # publishes a decision of 2013 in July 2026, after the last import.
    cluster = FakeCluster(
        {
            "zh_og": [
                {
                    "record_key": "ZH_OG_x",
                    "decision_date": "2026-11-02",
                    "scraped_at": "2026-07-01",
                    "truncated": False,
                }
            ]
        }
    )
    session = FakeEntscheidsuche([fixture(ZH_OG)])
    out, _ = run(cluster, session, "--source", "zh_og")
    assert cluster.written == [ZH_OG]
    assert cluster.store["zh_og-1"][ZH_OG]["decision_date"] == "2013-01-08"
    assert "zh_og: since 2026-06-17, decided since 2026-10-19: 1 listed" in out


def test_a_record_with_a_stale_scrape_date_is_read_when_recent() -> None:
    # entscheidsuche stamps every record of this court with the placeholder
    # scrape date 2023-01-01, which the importer stored as scraped_at: the
    # placeholder is no scrape date, so the newest decision sets both
    # windows, and the decision window finds the decision of 2025-11-04.
    record = fixture(LU_RR)
    assert record["scrapedate"] == "2023-01-01"
    cluster = FakeCluster(
        {
            "lu_rr": [
                {
                    "record_key": "LU_RR_x",
                    "decision_date": "2025-11-10",
                    "scraped_at": "2023-01-01",
                    "truncated": False,
                }
            ]
        }
    )
    session = FakeEntscheidsuche([record])
    out, _ = run(cluster, session, "--source", "lu_rr")
    assert cluster.written == [LU_RR]
    assert "lu_rr: since 2025-10-27, decided since 2025-10-27: 1 listed" in out
    # No real scrape date listed: no mark, the next run starts from the
    # newest decision again.
    assert UPDATE_META_KEY not in cluster.meta["lu_rr-1"]


def test_dry_run_lists_and_writes_nothing() -> None:
    cluster = federal_cluster()
    upstream = [
        bger(100, "2026-11-02", "2026-11-10T04:00:00"),
        bger(101, "2026-11-20", "2026-11-28T04:00:00"),
    ]
    session = FakeEntscheidsuche(upstream)
    out, _ = run(cluster, session, "--source", "bundesgericht", "--dry-run")
    assert "2 listed, 1 already indexed, would read 1 (1 new)." in out
    assert f"would read {upstream[1]['id']} (new)" in out
    assert "dry run" in out
    assert session.readings() == []
    assert session.downloads == []
    assert cluster.written == []
    assert UPDATE_META_KEY not in cluster.meta["bundesgericht-1"]


def test_a_source_without_an_index_is_skipped_not_created() -> None:
    cluster = federal_cluster()
    session = FakeEntscheidsuche([fixture(ZH_OG)])
    out, err = run(cluster, session, "--source", "zh_og,bundesgericht")
    assert (
        "zh_og: skipped, no index; import it first with "
        "import_entscheidsuche --source zh_og." in out
    )
    assert "2 source(s): 1 checked, 1 skipped (no index), 0 failed" in out
    assert set(cluster.store) == {"bundesgericht-1"}
    # Nothing was asked upstream for the skipped source.
    assert not any("ZH_OG" in json.dumps(b) for b in session.bodies)
    assert err == ""


def test_truncated_texts_are_completed_and_retried() -> None:
    record = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    record["attachment"]["content_length"] = 100_000
    url = record["attachment"]["content_url"]
    original = FakeResponse(
        content=(
            "<html><body><p>"
            + record["attachment"]["content"].replace("\n", " ")
            + " Fin de l'arrêt complet.</p></body></html>"
        ).encode(),
        content_type="text/html",
    )
    # The original does not download: the cut text is written.
    cluster = federal_cluster()
    session = FakeEntscheidsuche([record])
    out, _ = run(cluster, session, "--source", "bundesgericht")
    assert session.downloads == [url]
    assert cluster.store["bundesgericht-1"][record["id"]]["truncated"] is True
    assert "1 new" in out and "1 left truncated" in out
    held = cluster.store["bundesgericht-1"][record["id"]]
    assert held["full_text_attempts"] == 1
    assert held["full_text_attempted"] == TODAY.isoformat()
    # Next week the original is not due again: listed, not read.
    session = FakeEntscheidsuche([record])
    out, _ = run(cluster, session, "--source", "bundesgericht", today=WEEK)
    assert session.downloads == [] and session.readings() == []
    assert "1 listed, 1 already indexed; 0 new, 0 updated" in out
    assert "1 cut text(s) indexed, original not due again yet" in out
    assert cluster.written == [record["id"]]
    # Four weeks after the try it is, and it downloads: the record is
    # written again with its whole text.
    session = FakeEntscheidsuche([record], {url: original})
    out, _ = run(cluster, session, "--source", "bundesgericht", today=MONTH)
    document = cluster.store["bundesgericht-1"][record["id"]]
    assert document["truncated"] is False
    assert "full_text_attempts" not in document
    assert "Fin de l'arrêt complet." in document["document_text"]
    assert "0 new, 1 updated" in out and "full text downloaded for 1" in out


def test_a_cut_text_is_tried_three_times_at_most() -> None:
    record = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    record["attachment"]["content_length"] = 100_000
    url = record["attachment"]["content_url"]
    cluster = federal_cluster()
    downloads = []
    for days in (0, 7, 28, 35, 56, 84, 365):
        session = FakeEntscheidsuche([record])
        run(
            cluster,
            session,
            "--source",
            "bundesgericht",
            today=TODAY + datetime.timedelta(days=days),
        )
        downloads.append(len(session.downloads))
    # Tried when new, then four and eight weeks later, then never again.
    assert downloads == [1, 0, 1, 0, 1, 0, 0]
    held = cluster.store["bundesgericht-1"][record["id"]]
    assert held["truncated"] is True
    assert held["full_text_attempts"] == 3
    assert held["full_text_attempted"] == "2027-02-03"
    assert session.records[0]["attachment"]["content_url"] == url


def test_rescraped_records_are_only_listed_unless_asked() -> None:
    held = bger(100, "2026-11-02", "2026-11-10T04:00:00")
    rescraped = {**held, "scrapedate": "2026-11-30T04:00:00"}
    cluster = federal_cluster()
    session = FakeEntscheidsuche([rescraped])
    out, _ = run(cluster, session, "--source", "bundesgericht")
    assert session.readings() == []
    assert "1 listed, 1 already indexed; 0 new, 0 updated" in out
    session = FakeEntscheidsuche([rescraped])
    out, _ = run(
        cluster, session, "--source", "bundesgericht", "--refresh-rescraped"
    )
    assert len(session.readings()) == 1
    assert cluster.store["bundesgericht-1"][held["id"]]["scraped_at"] == (
        "2026-11-30"
    )
    assert "0 new, 1 updated" in out


def test_since_limit_and_the_mark() -> None:
    cluster = federal_cluster()
    upstream = [
        bger(101, "2026-11-20", "2026-11-28T04:00:00"),
        bger(102, "2026-11-25", "2026-12-01T04:00:00"),
    ]
    session = FakeEntscheidsuche(upstream)
    out, _ = run(
        cluster,
        session,
        "--source",
        "bundesgericht",
        "--since",
        "2026-11-01",
        "--limit",
        "1",
    )
    [listing] = session.listings()
    window = listing["query"]["bool"]["filter"][2]["bool"]["should"]
    assert window[0] == {"range": {"scrapedate": {"gte": "2026-11-01"}}}
    assert cluster.written == [upstream[0]["id"]]
    assert "(--limit reached)." in out
    # The first run seeded the mark with the newest scrape date held, and,
    # limited, left it there: the next run reads the second record.
    assert update_state(cluster, "bundesgericht-1").mark == datetime.date(
        2026, 11, 10
    )
    out, _ = run(
        cluster, FakeEntscheidsuche(upstream), "--source", "bundesgericht"
    )
    assert "since 2026-10-27" in out and "1 already indexed; 1 new" in out
    assert cluster.written == [upstream[0]["id"], upstream[1]["id"]]


def test_rejected_documents_fail_the_run_above_the_threshold() -> None:
    cluster = federal_cluster()
    record = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    cluster.rejected.add(record["id"])
    with pytest.raises(CommandError, match="1 document"):
        run(cluster, FakeEntscheidsuche([record]), "--source", "bundesgericht")
    assert update_state(cluster, "bundesgericht-1") == UpdateState(
        datetime.date(2026, 11, 28),
        {record["id"]: Retry(1, "2026-11-28T04:00:00")},
    )
    out, _ = run(
        cluster,
        FakeEntscheidsuche([record]),
        "--source",
        "bundesgericht",
        "--max-failures",
        "1",
    )
    assert "0 new" not in out and "1 new" in out and "1 failed" in out
    assert (
        "1 record(s) that failed before: 0 now indexed, 1 failed again."
        in (out)
    )
    assert update_state(cluster, "bundesgericht-1").retries == {
        record["id"]: Retry(2, "2026-11-28T04:00:00")
    }


def test_entscheidsuche_failing_stops_the_run_after_three_sources() -> None:
    sources = ("bundesgericht", "atf", "zh_og", "be_og", "vd_tc")
    cluster = FakeCluster(
        {
            source: [
                {
                    "record_key": f"{source}-x",
                    "decision_date": "2026-11-02",
                    "scraped_at": "2026-11-10",
                }
            ]
            for source in sources
        }
    )
    session = FakeEntscheidsuche([], down=True)
    with pytest.raises(CommandError, match="failed for 3 sources in a row"):
        run(cluster, session, "--source", ",".join(sources))
    # One listing per source (retries are the HTTP session's), then stop.
    assert len(session.bodies) == 3


def test_a_source_that_cannot_be_updated_does_not_stop_the_others() -> None:
    cluster = federal_cluster()
    cluster.store["zh_og-1"] = {}
    cluster.store["zh_og-2"] = {}
    cluster.aliases["zh_og"] = ["zh_og-1", "zh_og-2"]
    session = FakeEntscheidsuche([bger(101, "2026-11-20", "2026-11-28")])
    with pytest.raises(CommandError, match="zh_og: 'zh_og' points at several"):
        run(cluster, session, "--source", "zh_og,bundesgericht")
    assert cluster.written == ["CH_BGer_006_6B-101-2026_2026-11-20"]
    out, _ = run(
        cluster,
        FakeEntscheidsuche([]),
        "--source",
        "zh_og,bundesgericht",
        "--max-failures",
        "1",
    )
    assert "1 failed" in out


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "Choose the sources"),
        (["--source", "chambre_civile"], "update_geneva_chambers"),
        (["--source", "nope"], "Not an entscheidsuche source"),
        (["--source", "atf", "--all"], "cannot be combined"),
    ],
)
def test_bad_selections_are_refused(args: list[str], message: str) -> None:
    session = FakeEntscheidsuche([])
    with pytest.raises(CommandError, match=message):
        run(federal_cluster(), session, *args)
    assert session.bodies == []


def test_the_mark_never_moves_back_and_keeps_the_mapping_meta() -> None:
    cluster = federal_cluster()
    index = "bundesgericht-1"
    save_update_state(
        cluster,
        index,
        UpdateState(
            datetime.date(2026, 12, 1), baseline=datetime.date(2026, 12, 2)
        ),
    )
    save_update_state(
        cluster,
        index,
        UpdateState(
            datetime.date(2026, 11, 1),
            {"a": Retry(2, "2026-11-20T04:00:00"), "c": Retry(0)},
            (("b", "2026-12-01"),),
            dropped_since=datetime.date(2026, 11, 3),
            dropped_decided=datetime.date(2025, 4, 1),
        ),
    )
    assert update_state(cluster, index) == UpdateState(
        datetime.date(2026, 12, 1),
        {"a": Retry(2, "2026-11-20T04:00:00"), "c": Retry(0)},
        (("b", "2026-12-01"),),
        datetime.date(2026, 12, 2),
        datetime.date(2026, 11, 3),
        datetime.date(2025, 4, 1),
    )
    assert cluster.meta[index][UPDATE_META_KEY]["retries"] == [
        {"id": "a", "runs": 2, "scraped": "2026-11-20T04:00:00"},
        {"id": "c", "runs": 0},
    ]
    assert cluster.meta[index]["lr_case_law_mapping"] == 1
    # Without retries, given-up records nor floor, their keys go; the mark
    # and the baseline day stay.
    save_update_state(cluster, index, UpdateState())
    assert cluster.meta[index][UPDATE_META_KEY] == {
        "scraped_through": "2026-12-01",
        "baseline_completed": "2026-12-02",
        "recorded_at": mock.ANY,
    }
    # Only the latest given-up records are kept.
    save_update_state(
        cluster,
        index,
        UpdateState(
            given_up=tuple((f"r{i}", "2026-12-09") for i in range(25))
        ),
    )
    assert [key for key, _ in update_state(cluster, index).given_up] == [
        f"r{i}" for i in range(5, 25)
    ]
    # The Geneva chambers keep the documents' newest scrape date.
    assert start_date(cluster, "bundesgericht", 14) == datetime.date(
        2026, 10, 27
    )


def test_the_state_saved_through_the_alias_lands_on_its_index() -> None:
    cluster = federal_cluster()
    save_update_state(
        cluster, "bundesgericht", UpdateState(datetime.date(2026, 12, 1))
    )
    # Read and written back on the index behind the alias: the case-law
    # mapping version stays beside the state.
    assert cluster.meta["bundesgericht-1"]["lr_case_law_mapping"] == 1
    assert update_state(cluster, "bundesgericht").mark == datetime.date(
        2026, 12, 1
    )
    # An alias over two indexes has no one state: refused, nothing written.
    cluster.store["bundesgericht-2"] = {}
    cluster.aliases["bundesgericht"].append("bundesgericht-2")
    with pytest.raises(UpdateIndexError, match="names 2 indexes"):
        save_update_state(
            cluster, "bundesgericht", UpdateState(datetime.date(2026, 12, 5))
        )
    assert "bundesgericht-2" not in cluster.meta
    assert update_state(cluster, "bundesgericht-1").mark == datetime.date(
        2026, 12, 1
    )


def test_a_rebuild_carries_the_update_state_into_the_new_index() -> None:
    cluster = federal_cluster()
    state = UpdateState(
        datetime.date(2026, 12, 1),
        {"CH_BGer_x": Retry(2, "2026-11-20")},
        (("CH_BGer_y", "2026-11-30"),),
        datetime.date(2026, 11, 2),
        datetime.date(2026, 11, 3),
    )
    save_update_state(cluster, "bundesgericht-1", state)
    plan = reindex_case_law.Plan(
        source="bundesgericht",
        state=AliasState("bundesgericht", ("bundesgericht-1",), False),
        current=False,
    )
    body = reindex_case_law.Command()._index_body(cluster, plan)
    meta = body["mappings"]["_meta"]
    assert meta["lr_case_law_mapping"] >= 1
    cluster.store["bundesgericht-2"] = {}
    cluster.meta["bundesgericht-2"] = meta
    assert update_state(cluster, "bundesgericht-2") == state
    # Indexes holding differing states, or none, carry nothing over.
    cluster.meta["bundesgericht-2"][UPDATE_META_KEY]["scraped_through"] = (
        "2026-11-01"
    )
    assert (
        carried_update_meta(cluster, ["bundesgericht-1", "bundesgericht-2"])
        == {}
    )
    cluster.meta["bundesgericht-1"] = {"lr_case_law_mapping": 1}
    assert carried_update_meta(cluster, ["bundesgericht-1"]) == {}


# -- the mark, retries and resuming -------------------------------------------


def cluster_holding(decided: str, scraped: str) -> FakeCluster:
    """bundesgericht holding one decision, as the importer wrote it."""
    held = bger(100, decided, scraped + "T04:00:00")
    return FakeCluster({"bundesgericht": [indexed(held)]})


class DroppingEntscheidsuche(FakeEntscheidsuche):
    """Lists ``drop`` but does not return it when it is read by id."""

    def __init__(self, records: list[dict[str, Any]], drop: str) -> None:
        super().__init__(records)
        self.drop = drop

    def post(
        self, url: str, *, json: dict[str, Any], **kwargs: Any
    ) -> FakeResponse:
        if json["_source"] == list(LISTING_FIELDS):
            return super().post(url, json=json, **kwargs)
        listed = self.records
        self.records = [r for r in listed if r["id"] != self.drop]
        try:
            return super().post(url, json=json, **kwargs)
        finally:
            self.records = listed


class FailingReads(FakeEntscheidsuche):
    """Lost connection on the ``fail_at``-th read by id."""

    def __init__(self, records: list[dict[str, Any]], fail_at: int) -> None:
        super().__init__(records)
        self.fail_at = fail_at

    def post(
        self, url: str, *, json: dict[str, Any], **kwargs: Any
    ) -> FakeResponse:
        if json["_source"] == list(SOURCE_FIELDS):
            if len(self.readings()) + 1 == self.fail_at:
                self.bodies.append(json)
                raise requests.ConnectionError("connection lost")
        return super().post(url, json=json, **kwargs)


def test_a_later_since_leaves_the_mark_and_the_gap_is_read() -> None:
    cluster = cluster_holding("2026-09-20", "2026-10-01")
    # Decided in June, published (scraped) in October, after the mark.
    late = bger(201, "2026-06-01", "2026-10-20T04:00:00")
    recent = bger(202, "2026-12-01", "2026-12-05T04:00:00")
    out, _ = run(
        cluster,
        FakeEntscheidsuche([late, recent]),
        "--source",
        "bundesgericht",
        "--since",
        "2026-12-01",
    )
    assert cluster.written == [recent["id"]]
    assert (
        "--since is after the default start 2026-09-17: the mark stays "
        "where it was." in out
    )
    # The first run seeded the mark with the newest scrape date held, and
    # the later --since did not move it, though it wrote a newer record.
    assert update_state(cluster, "bundesgericht-1").mark == datetime.date(
        2026, 10, 1
    )
    out, _ = run(
        cluster,
        FakeEntscheidsuche([late, recent]),
        "--source",
        "bundesgericht",
    )
    assert "bundesgericht: since 2026-09-17" in out
    assert cluster.written == [recent["id"], late["id"]]
    assert update_state(cluster, "bundesgericht-1").mark == datetime.date(
        2026, 12, 5
    )


def test_an_import_after_the_update_does_not_shorten_the_next_one() -> None:
    cluster = cluster_holding("2026-09-20", "2026-10-01")
    save_update_state(
        cluster, "bundesgericht-1", UpdateState(datetime.date(2026, 10, 1))
    )
    # Then import_entscheidsuche --from-date wrote a recent decision.
    recent = bger(202, "2026-12-01", "2026-12-07T04:00:00")
    cluster.store["bundesgericht-1"][recent["id"]] = indexed(recent)
    late = bger(201, "2026-06-01", "2026-10-20T04:00:00")
    out, _ = run(
        cluster,
        FakeEntscheidsuche([late, recent]),
        "--source",
        "bundesgericht",
    )
    assert "bundesgericht: since 2026-09-17" in out
    assert cluster.written == [late["id"]]


def test_the_baseline_run_reads_everything_and_records_the_mark() -> None:
    # Before any update, an import wrote a recent decision: the seed would
    # start three weeks back. The baseline run lists every record once.
    held = bger(100, "2026-09-20", "2026-10-01T04:00:00")
    recent = bger(202, "2026-12-01", "2026-12-07T04:00:00")
    cluster = FakeCluster({"bundesgericht": [indexed(held), indexed(recent)]})
    late = bger(201, "2026-06-01", "2026-10-20T04:00:00")
    newer = bger(203, "2026-12-03", "2026-12-08T04:00:00")
    out, _ = run(
        cluster,
        FakeEntscheidsuche([held, late, recent, newer]),
        "--source",
        "bundesgericht",
        "--since",
        "2023-01-01",
    )
    assert "4 listed, 2 already indexed; 2 new" in out
    assert cluster.written == [late["id"], newer["id"]]
    assert "the mark stays" not in out
    assert update_state(cluster, "bundesgericht-1").mark == datetime.date(
        2026, 12, 8
    )


def test_a_rejected_record_is_read_again_by_its_id() -> None:
    cluster = cluster_holding("2026-10-20", "2026-10-25")
    first = bger(301, "2026-06-01", "2026-11-01T04:00:00")
    second = bger(302, "2026-12-01", "2026-12-05T04:00:00")
    cluster.rejected.add(first["id"])
    with pytest.raises(CommandError, match="1 document"):
        run(
            cluster,
            FakeEntscheidsuche([first, second]),
            "--source",
            "bundesgericht",
        )
    assert cluster.written == [second["id"]]
    # The mark moves on; the rejected record is kept to read by its id.
    assert update_state(cluster, "bundesgericht-1") == UpdateState(
        datetime.date(2026, 12, 5),
        {first["id"]: Retry(1, first["scrapedate"])},
    )
    cluster.rejected.clear()
    session = FakeEntscheidsuche([first, second])
    out, _ = run(cluster, session, "--source", "bundesgericht")
    # The listing starts from the mark, not from the failed record.
    assert "bundesgericht: since 2026-11-21, decided since 2026-11-17" in out
    [reading] = session.readings()
    assert {"terms": {"id": [first["id"]]}} in (
        reading["query"]["bool"]["filter"]
    )
    assert cluster.written == [second["id"], first["id"]]
    assert (
        "1 record(s) that failed before: 1 now indexed, 0 failed again."
        in (out)
    )
    assert update_state(cluster, "bundesgericht-1") == UpdateState(
        datetime.date(2026, 12, 5)
    )


def test_a_record_failing_every_run_is_given_up_after_three_retries() -> None:
    # Six months of weekly decisions, held; one record of June rejected for
    # good (a mapping conflict).
    weekly = [
        bger(
            200 + week,
            "2026-06-01",
            (
                datetime.date(2026, 6, 2) + datetime.timedelta(weeks=week)
            ).isoformat()
            + "T04:00:00",
        )
        for week in range(26)
    ]
    cluster = FakeCluster({"bundesgericht": [indexed(r) for r in weekly]})
    bad = bger(1, "2026-05-20", "2026-06-01T04:00:00")
    cluster.rejected.add(bad["id"])
    upstream = [bad, *weekly]
    with pytest.raises(CommandError, match="1 document"):
        run(
            cluster,
            FakeEntscheidsuche(upstream),
            "--source",
            "bundesgericht",
            "--since",
            "2026-05-01",
        )
    starts = []
    for week in (1, 2, 3):
        session = FakeEntscheidsuche(upstream)
        day = TODAY + datetime.timedelta(weeks=week)
        if week < 3:
            with pytest.raises(CommandError, match="1 document"):
                run(cluster, session, "--source", "bundesgericht", today=day)
            assert update_state(cluster, "bundesgericht-1").retries == {
                bad["id"]: Retry(week + 1, "2026-06-01T04:00:00")
            }
        else:
            # The third retry fails too: given up, no longer counted.
            out, _ = run(
                cluster, session, "--source", "bundesgericht", today=day
            )
            assert (
                "Given up after 3 more runs, no longer read again nor "
                f"counted: {bad['id']}." in out
            )
            # With the --since that lists it again.
            assert (
                "Once the cause is fixed, update_entscheidsuche --source "
                "bundesgericht --forget-retries, then --source bundesgericht "
                "--since 2026-06-01, reads them again." in out
            )
            assert "1 given up" in out
        [listing] = session.listings()
        window = listing["query"]["bool"]["filter"][2]["bool"]["should"]
        starts.append(window[0]["range"]["scrapedate"]["gte"])
        # Read by its id, never by widening the listing window.
        [reading] = session.readings()
        assert {"terms": {"id": [bad["id"]]}} in (
            reading["query"]["bool"]["filter"]
        )
    assert starts == ["2026-11-10"] * 3
    state = update_state(cluster, "bundesgericht-1")
    assert state.retries == {}
    given_up_on = (TODAY + datetime.timedelta(weeks=3)).isoformat()
    assert state.given_up == ((bad["id"], given_up_on),)
    # Given up: listed again, passed over.
    session = FakeEntscheidsuche(upstream)
    out, _ = run(
        cluster,
        session,
        "--source",
        "bundesgericht",
        "--since",
        "2026-05-01",
        today=TODAY + datetime.timedelta(weeks=4),
    )
    assert session.readings() == []
    assert "1 given-up record(s) listed again and passed over" in out
    # --forget-retries clears the list: the next run reads it again.
    out, _ = run(
        cluster,
        FakeEntscheidsuche([]),
        "--source",
        "bundesgericht",
        "--forget-retries",
    )
    assert update_state(cluster, "bundesgericht-1").given_up == ()


def test_a_record_listed_but_not_returned_fails_and_is_read_again() -> None:
    first = bger(301, "2026-06-01", "2026-11-01T04:00:00")
    second = bger(302, "2026-12-01", "2026-12-05T04:00:00")
    upstream = [first, second]
    cluster = cluster_holding("2026-10-20", "2026-10-25")
    with pytest.raises(CommandError, match=r"1 record\(s\) listed but not"):
        run(
            cluster,
            DroppingEntscheidsuche(upstream, first["id"]),
            "--source",
            "bundesgericht",
        )
    cluster = cluster_holding("2026-10-20", "2026-10-25")
    out, _ = run(
        cluster,
        DroppingEntscheidsuche(upstream, first["id"]),
        "--source",
        "bundesgericht",
        "--max-failures",
        "1",
    )
    assert "1 new, 0 updated" in out and "1 listed but not returned" in out
    assert (
        "1 record(s) that failed (rejected or not returned) are read again "
        "by id next run." in out
    )
    out, _ = run(
        cluster, FakeEntscheidsuche(upstream), "--source", "bundesgericht"
    )
    assert first["id"] in cluster.store["bundesgericht-1"]
    assert update_state(cluster, "bundesgericht-1").retries == {}


def test_a_rejected_record_without_scrape_date_keeps_no_wide_window() -> None:
    cluster = FakeCluster(
        {
            "lu_rr": [
                {
                    "record_key": "LU_RR_x",
                    "decision_date": "2025-11-01",
                    "scraped_at": "2023-01-01",
                    "truncated": False,
                }
            ]
        }
    )
    first = fixture(LU_RR)  # decided 2025-11-04, placeholder scrape date
    later = fixture(LU_RR)
    later["id"] = "LU_RR_001_later_2026-12-01"
    later["date"] = "2026-12-01"
    cluster.rejected.add(first["id"])
    with pytest.raises(CommandError, match="1 document"):
        run(cluster, FakeEntscheidsuche([first, later]), "--source", "lu_rr")
    assert update_state(cluster, "lu_rr-1") == UpdateState(
        retries={first["id"]: Retry(1, "2023-01-01")}
    )
    cluster.rejected.clear()
    # The newest decision is now of December: the decision window follows
    # it, and the rejected record of 2025 is read by its id.
    session = FakeEntscheidsuche([first, later])
    out, _ = run(cluster, session, "--source", "lu_rr")
    assert "lu_rr: since 2026-11-17, decided since 2026-11-17" in out
    [listing] = session.listings()
    assert listing["query"]["bool"]["filter"][2]["bool"]["should"][2] == {
        "range": {"date": {"gte": "2026-11-17"}}
    }
    assert first["id"] in cluster.store["lu_rr-1"]
    assert update_state(cluster, "lu_rr-1") == UpdateState()


class ShortListing(FakeEntscheidsuche):
    """The listing ends with an empty page after its first page, before
    the count it gave: an upstream glitch ``iter_decisions`` cannot tell
    from the end of the records."""

    def post(
        self, url: str, *, json: dict[str, Any], **kwargs: Any
    ) -> FakeResponse:
        response = super().post(url, json=json, **kwargs)
        listing = json["_source"] == list(LISTING_FIELDS)
        if listing and json.get("search_after") is not None:
            response.payload["hits"]["hits"] = []
        return response


def test_a_listing_that_ends_short_keeps_the_mark_and_fails() -> None:
    cluster = cluster_holding("2026-10-20", "2026-10-25")
    # A record that failed before, older than the window.
    failed = bger(300, "2026-08-20", "2026-09-01T04:00:00")
    save_update_state(
        cluster,
        "bundesgericht-1",
        UpdateState(datetime.date(2026, 11, 1), {failed["id"]: Retry(1)}),
    )
    listed = [
        bger(301, "2026-11-01", "2026-11-05T04:00:00"),
        bger(302, "2026-11-25", "2026-12-01T04:00:00"),
        bger(303, "2026-11-30", "2026-12-05T04:00:00"),
    ]
    upstream = [failed, *listed]
    with pytest.raises(CommandError, match="ended after 1 of the 3 records"):
        run(
            cluster,
            ShortListing(upstream),
            "--source",
            "bundesgericht",
            "--list-size",
            "1",
        )
    # What was read is written, the record to retry too (by its id); the
    # mark stays where it was.
    assert cluster.written == [failed["id"], listed[0]["id"]]
    assert update_state(cluster, "bundesgericht-1") == UpdateState(
        datetime.date(2026, 11, 1)
    )
    # Upstream answers whole again: the rest is read, the mark moves.
    out, err = run(
        cluster, FakeEntscheidsuche(upstream), "--source", "bundesgericht"
    )
    assert "since 2026-10-18" in out and "1 already indexed; 2 new" in out
    assert err == ""
    assert update_state(cluster, "bundesgericht-1").mark == datetime.date(
        2026, 12, 5
    )


def test_an_id_listed_twice_is_read_and_written_once() -> None:
    record = bger(60, "2026-11-01", "2026-11-20T04:00:00")
    record["attachment"]["content_length"] = 100_000
    url = record["attachment"]["content_url"]
    original = FakeResponse(
        content=(
            "<html><body><p>"
            + record["attachment"]["content"].replace("\n", " ")
            + " Fin de l'arrêt complet.</p></body></html>"
        ).encode(),
        content_type="text/html",
    )

    class OnceOnly(FakeEntscheidsuche):
        """The original downloads once, then fails."""

        def get(self, url: str, **kwargs: Any) -> FakeResponse:
            if self.downloads:
                self.downloads.append(url)
                return FakeResponse(status_code=503)
            return super().get(url, **kwargs)

    # The same id twice upstream, scraped weeks apart, other records
    # between them: two chunks of the reading would hold it.
    rescraped = copy.deepcopy(record)
    rescraped["scrapedate"] = "2026-12-05T04:00:00"
    between = [
        bger(700 + i, "2026-11-25", "2026-11-25T04:00:00") for i in range(3)
    ]
    session = OnceOnly([record, *between, rescraped], {url: original})
    cluster = federal_cluster()
    out, _ = run(
        cluster, session, "--source", "bundesgericht", "--batch-size", "2"
    )
    assert cluster.written.count(record["id"]) == 1
    assert "5 listed, 0 already indexed; 4 new" in out
    assert session.downloads == [url]
    document = cluster.store["bundesgericht-1"][record["id"]]
    assert document["truncated"] is False
    # The newest scrape of the record is the one written.
    assert document["scraped_at"] == "2026-12-05"


def retry_max(limit: int) -> Any:
    """Keep at most ``limit`` failed records by id."""
    return mock.patch.object(entscheidsuche_update, "RETRY_MAX", limit)


def window_of(session: FakeEntscheidsuche) -> list[dict[str, Any]]:
    """The scrape and decision windows of the session's one listing."""
    [listing] = session.listings()
    return listing["query"]["bool"]["filter"][2]["bool"]["should"]


def test_more_failures_than_kept_hold_the_listing_back_until_read() -> None:
    cluster = cluster_holding("2026-10-20", "2026-10-25")
    failing = [
        bger(400 + i, "2026-10-01", f"2026-11-0{i + 1}T04:00:00")
        for i in range(3)
    ]
    newest = bger(500, "2026-12-05", "2026-12-08T04:00:00")
    upstream = [*failing, newest]
    cluster.rejected.update(record["id"] for record in failing)
    with retry_max(2):
        out, _ = run(
            cluster,
            FakeEntscheidsuche(upstream),
            "--source",
            "bundesgericht",
            "--max-failures",
            "3",
        )
    # The oldest scraped are kept to read again by id; the third holds the
    # listing back to its scrape date, while the mark moves on.
    state = update_state(cluster, "bundesgericht-1")
    assert state.retries == {
        failing[0]["id"]: Retry(1, "2026-11-01T04:00:00"),
        failing[1]["id"]: Retry(1, "2026-11-02T04:00:00"),
    }
    assert state.mark == datetime.date(2026, 12, 8)
    assert state.dropped_since == datetime.date(2026, 11, 3)
    assert (
        "1 failed record(s) beyond the 2 kept to read again by id: the next "
        "runs list from them again (scraped since 2026-11-03) until one "
        "reads them all." in out
    )
    # Still failing: listed again from the floor (the decided window too),
    # whatever the mark; the floor stays.
    session = FakeEntscheidsuche(upstream)
    with retry_max(2), pytest.raises(CommandError, match="3 document"):
        run(cluster, session, "--source", "bundesgericht", today=WEEK)
    window = window_of(session)
    assert window[0] == {"range": {"scrapedate": {"gte": "2026-11-03"}}}
    assert window[2] == {"range": {"date": {"gte": "2026-11-03"}}}
    assert update_state(cluster, "bundesgericht-1").dropped_since == (
        datetime.date(2026, 11, 3)
    )
    # The cause fixed: all three are read, the floor is lifted.
    cluster.rejected.clear()
    session = FakeEntscheidsuche(upstream)
    with retry_max(2):
        out, _ = run(
            cluster, session, "--source", "bundesgericht", today=MONTH
        )
    assert window_of(session)[0] == {
        "range": {"scrapedate": {"gte": "2026-11-03"}}
    }
    assert all(r["id"] in cluster.store["bundesgericht-1"] for r in failing)
    assert (
        "The failed records behind the floor (scraped since 2026-11-03) were "
        "read: the floor is lifted." in out
    )
    assert update_state(cluster, "bundesgericht-1") == UpdateState(
        datetime.date(2026, 12, 8)
    )
    # The next run lists from the mark again.
    session = FakeEntscheidsuche(upstream)
    run(cluster, session, "--source", "bundesgericht", today=MONTH)
    assert window_of(session)[0] == {
        "range": {"scrapedate": {"gte": "2026-11-24"}}
    }


def test_undated_failed_records_hold_the_decided_window_back() -> None:
    cluster = FakeCluster(
        {
            "lu_rr": [
                {
                    "record_key": "LU_RR_x",
                    "decision_date": "2026-11-01",
                    "scraped_at": "2023-01-01",
                    "truncated": False,
                }
            ]
        }
    )
    dated = fixture(LU_RR)  # decided 2025-11-04, placeholder scrape date
    undated = fixture(LU_RR)
    undated["id"] = "LU_RR_001_undated"
    del undated["date"]
    upstream = [dated, undated]
    cluster.rejected.update({dated["id"], undated["id"]})
    with retry_max(0):
        out, _ = run(
            cluster,
            FakeEntscheidsuche(upstream),
            "--source",
            "lu_rr",
            "--since",
            "2023-01-01",
            "--max-failures",
            "2",
        )
    # No real scrape date: the decision date holds the decided window back;
    # a record with neither is named, and no date is made up for it.
    assert (
        "2 failed record(s) beyond the 0 kept to read again by id: the next "
        "runs list from them again (decided since 2025-11-04) until one "
        "reads them all; 1 carry neither a real scrape date nor a decision "
        "date: only a baseline run lists them again." in out
    )
    state = update_state(cluster, "lu_rr-1")
    assert (state.dropped_since, state.dropped_decided) == (
        None,
        datetime.date(2025, 11, 4),
    )
    assert state.baseline is None
    cluster.rejected.clear()
    session = FakeEntscheidsuche(upstream)
    out, _ = run(cluster, session, "--source", "lu_rr")
    assert window_of(session)[2] == {"range": {"date": {"gte": "2025-11-04"}}}
    assert dated["id"] in cluster.store["lu_rr-1"]
    assert "the floor is lifted" in out
    assert update_state(cluster, "lu_rr-1") == UpdateState()


def test_forget_retries_clears_them_by_hand() -> None:
    cluster = federal_cluster()
    state = UpdateState(
        datetime.date(2026, 12, 1),
        {"CH_BGer_a": Retry(2), "CH_BGer_b": Retry(1)},
        (("CH_BGer_c", "2026-12-01"),),
        datetime.date(2026, 11, 30),
        datetime.date(2026, 11, 3),
    )
    save_update_state(cluster, "bundesgericht-1", state)
    session = FakeEntscheidsuche([])
    out, _ = run(
        cluster,
        session,
        "--source",
        "bundesgericht,zh_og",
        "--forget-retries",
        "--dry-run",
    )
    assert (
        "bundesgericht: would forget 2 record(s) to read again (CH_BGer_a, "
        "CH_BGer_b), 1 given up and the floor (scraped since 2026-11-03)."
        in out
    )
    assert "zh_og: skipped, no index." in out
    assert update_state(cluster, "bundesgericht-1") == state
    out, _ = run(
        cluster, session, "--source", "bundesgericht", "--forget-retries"
    )
    assert "bundesgericht: forgot 2 record(s) to read again" in out
    # The mark and the baseline day are kept.
    assert update_state(cluster, "bundesgericht-1") == UpdateState(
        datetime.date(2026, 12, 1), baseline=datetime.date(2026, 11, 30)
    )
    out, _ = run(
        cluster, session, "--source", "bundesgericht", "--forget-retries"
    )
    assert "bundesgericht: nothing to forget." in out
    assert session.bodies == []


@pytest.mark.parametrize("cache", ["", "relative/cache"])
def test_a_relative_cache_directory_refuses_to_run(
    settings: Any, cache: str
) -> None:
    # Review of #125: « LITEREV_CACHE_DIR= » in .env put the lock in the
    # working directory, which the containers do not share.
    settings.LITEREV_CACHE_DIR = Path(cache)
    session = FakeEntscheidsuche(
        [bger(101, "2026-11-20", "2026-11-28T04:00:00")]
    )
    with pytest.raises(CommandError, match="not an absolute path"):
        run(federal_cluster(), session, "--source", "bundesgericht")
    assert session.bodies == []


def test_a_second_run_is_refused_while_the_lock_is_held(
    lock_directory: Path,
) -> None:
    cluster = federal_cluster()
    upstream = [bger(101, "2026-11-20", "2026-11-28T04:00:00")]
    session = FakeEntscheidsuche(upstream)
    lock = lock_directory / "locks" / "update_entscheidsuche.lock"
    lock.parent.mkdir()
    meta = copy.deepcopy(cluster.meta)
    with lock.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.write("pid 4242, since 2026-12-09T03:17:00+00:00\n")
        handle.flush()
        # An update, a baseline, a --since run and --forget-retries: each
        # refused before asking anything, the lock file named.
        for args in (
            [],
            ["--since", "2023-01-01"],
            ["--since", "2026-11-01"],
            ["--forget-retries"],
        ):
            with pytest.raises(
                CommandError,
                match=re.escape(
                    "another update_entscheidsuche run holds the lock "
                    f"{lock} (pid 4242, since 2026-12-09T03:17:00+00:00): "
                    "nothing was read or written"
                ),
            ):
                run(cluster, session, "--source", "bundesgericht", *args)
        assert session.bodies == []
        assert cluster.meta == meta
        # A dry run writes nothing: it reads without the lock.
        out, _ = run(
            cluster, session, "--source", "bundesgericht", "--dry-run"
        )
        assert "would read 1 (1 new)" in out
    # Released: the update runs, then leaves the lock free and empty.
    out, _ = run(
        cluster, FakeEntscheidsuche(upstream), "--source", "bundesgericht"
    )
    assert "1 new" in out
    assert lock.read_text() == ""
    with lock.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    # Released when the run fails too.
    rejected = bger(102, "2026-12-01", "2026-12-05T04:00:00")
    cluster.rejected.add(rejected["id"])
    with pytest.raises(CommandError, match="1 document"):
        run(
            cluster,
            FakeEntscheidsuche([rejected]),
            "--source",
            "bundesgericht",
        )
    with lock.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_a_run_saving_after_another_keeps_its_records_to_read_again(
    lock_directory: Path,
) -> None:
    cluster = cluster_holding("2026-10-01", "2026-10-20")
    listed = bger(600, "2026-10-25", "2026-10-28T04:00:00")
    rejected = bger(601, "2026-10-30", "2026-11-01T04:00:00")
    newest = bger(602, "2026-12-05", "2026-12-08T04:00:00")
    cluster.rejected.add(rejected["id"])
    other = [listed, rejected, newest]

    def another_host() -> None:
        # A run from a host that does not share the lock file starts and
        # saves while the first one writes.
        cluster.before_writing = None
        with (
            override_settings(LITEREV_CACHE_DIR=lock_directory / "other"),
            pytest.raises(CommandError, match="1 document"),
        ):
            run(
                cluster, FakeEntscheidsuche(other), "--source", "bundesgericht"
            )

    cluster.before_writing = another_host
    run(cluster, FakeEntscheidsuche([listed]), "--source", "bundesgericht")
    # The first run saved last: the other's record to read again and its
    # later mark stay.
    state = update_state(cluster, "bundesgericht-1")
    assert state.retries == {rejected["id"]: Retry(1, rejected["scrapedate"])}
    assert state.mark == datetime.date(2026, 12, 8)
    cluster.rejected.clear()
    run(cluster, FakeEntscheidsuche(other), "--source", "bundesgericht")
    assert rejected["id"] in cluster.store["bundesgericht-1"]
    assert update_state(cluster, "bundesgericht-1").retries == {}


def test_a_given_up_record_scraped_again_or_indexed_leaves_the_list() -> None:
    cluster = cluster_holding("2026-10-20", "2026-10-25")
    corrected = bger(800, "2026-11-01", "2026-11-05T04:00:00")
    imported = bger(801, "2026-11-02", "2026-11-06T04:00:00")
    still = bger(802, "2026-11-03", "2026-11-07T04:00:00")
    gone = bger(803, "2026-11-04", "2026-11-08T04:00:00")
    save_update_state(
        cluster,
        "bundesgericht-1",
        UpdateState(
            datetime.date(2026, 11, 10),
            given_up=tuple(
                (record["id"], "2026-11-20")
                for record in (corrected, imported, still, gone)
            ),
        ),
    )
    # entscheidsuche scraped one again since (corrected upstream?); an
    # import wrote another whole meanwhile; the third is listed as it was;
    # the fourth is not listed, but indexed whole too.
    corrected["scrapedate"] = "2026-12-07T04:00:00"
    cluster.store["bundesgericht-1"][imported["id"]] = indexed(imported)
    cluster.store["bundesgericht-1"][gone["id"]] = indexed(gone)
    session = FakeEntscheidsuche([corrected, imported, still])
    out, _ = run(cluster, session, "--source", "bundesgericht")
    assert cluster.written == [corrected["id"]]
    assert (
        "1 given-up record(s) scraped again since they were given up: off "
        "the list, read again." in out
    )
    assert (
        "2 given-up record(s) now indexed with their full text: off the "
        "list." in out
    )
    assert "1 given-up record(s) listed again and passed over" in out
    assert update_state(cluster, "bundesgericht-1").given_up == (
        (still["id"], "2026-11-20"),
    )


class ShortReads(FakeEntscheidsuche):
    """The first read by id answers an empty page under its count."""

    def post(
        self, url: str, *, json: dict[str, Any], **kwargs: Any
    ) -> FakeResponse:
        response = super().post(url, json=json, **kwargs)
        if (
            json["_source"] == list(SOURCE_FIELDS)
            and len(self.readings()) == 1
        ):
            response.payload["hits"]["hits"] = []
        return response


def test_a_read_by_id_that_ends_short_counts_no_failed_run() -> None:
    cluster = cluster_holding("2026-10-20", "2026-10-25")
    failed = bger(300, "2026-08-20", "2026-09-01T04:00:00")
    new = bger(301, "2026-11-20", "2026-11-28T04:00:00")
    save_update_state(
        cluster,
        "bundesgericht-1",
        UpdateState(
            datetime.date(2026, 11, 1),
            {failed["id"]: Retry(2, failed["scrapedate"])},
        ),
    )
    with pytest.raises(
        CommandError,
        match=r"1 read\(s\) by id ended before the count entscheidsuche gave",
    ):
        run(cluster, ShortReads([failed, new]), "--source", "bundesgericht")
    # No record is counted as failed, nor any retry spent; the mark stays;
    # the new record is owed a read by id.
    assert cluster.written == []
    assert update_state(cluster, "bundesgericht-1") == UpdateState(
        datetime.date(2026, 11, 1),
        {
            failed["id"]: Retry(2, failed["scrapedate"]),
            new["id"]: Retry(0, new["scrapedate"]),
        },
    )
    out, _ = run(
        cluster, FakeEntscheidsuche([failed, new]), "--source", "bundesgericht"
    )
    assert (
        "2 record(s) that failed before: 2 now indexed, 0 failed again." in out
    )
    assert set(cluster.written) == {failed["id"], new["id"]}
    assert update_state(cluster, "bundesgericht-1") == UpdateState(
        datetime.date(2026, 11, 28)
    )


@pytest.mark.parametrize("where", ["listing", "reading", "index"])
def test_a_run_failing_before_its_save_spends_no_retry(where: str) -> None:
    cluster = cluster_holding("2026-10-20", "2026-10-25")
    failed = bger(700, "2026-10-01", "2026-10-10T04:00:00")
    state = UpdateState(
        datetime.date(2026, 11, 1), {failed["id"]: Retry(2, "2026-10-10")}
    )
    save_update_state(cluster, "bundesgericht-1", state)
    session = FakeEntscheidsuche([failed])
    if where == "listing":
        session.down = True
    elif where == "reading":
        session = FailingReads([failed], fail_at=1)
    else:
        cluster.timed_out = True
    with pytest.raises(CommandError):
        run(cluster, session, "--source", "bundesgericht")
    assert update_state(cluster, "bundesgericht-1") == state


def test_only_a_finished_baseline_run_is_recorded() -> None:
    held = bger(100, "2026-09-20", "2026-10-01T04:00:00")
    upstream = [
        held,
        bger(201, "2026-06-01", "2026-10-20T04:00:00"),
        bger(202, "2026-12-01", "2026-12-07T04:00:00"),
    ]
    cluster = FakeCluster({"bundesgericht": [indexed(held)]})
    missing = (
        "1 source(s) without a completed baseline run (update_entscheidsuche "
        "--since 2023-01-01 lists every record once): bundesgericht."
    )
    # Interrupted (--limit): not recorded, and the summary says so.
    out, _ = run(
        cluster,
        FakeEntscheidsuche(upstream),
        "--source",
        "bundesgericht",
        "--since",
        "2023-01-01",
        "--limit",
        "1",
    )
    assert update_state(cluster, "bundesgericht-1").baseline is None
    assert "Baseline completed" not in out
    assert missing in out
    # Run again to the end: recorded.
    out, _ = run(
        cluster,
        FakeEntscheidsuche(upstream),
        "--source",
        "bundesgericht",
        "--since",
        "2023-01-01",
    )
    assert "Baseline completed 2026-12-09: every record listed." in out
    assert "without a completed baseline" not in out
    assert update_state(cluster, "bundesgericht-1").baseline == TODAY
    # The weekly runs keep it.
    out, _ = run(
        cluster, FakeEntscheidsuche(upstream), "--source", "bundesgericht"
    )
    assert "without a completed baseline" not in out
    assert update_state(cluster, "bundesgericht-1").baseline == TODAY


def test_a_run_stopped_midway_resumes() -> None:
    cluster = federal_cluster()
    save_update_state(
        cluster, "bundesgericht-1", UpdateState(datetime.date(2026, 11, 10))
    )
    upstream = [
        bger(101, "2026-11-20", "2026-11-28T04:00:00"),
        bger(102, "2026-11-21", "2026-11-29T04:00:00"),
        bger(103, "2026-11-22", "2026-11-30T04:00:00"),
    ]
    with pytest.raises(CommandError, match="connection lost"):
        run(
            cluster,
            FailingReads(upstream, fail_at=2),
            "--source",
            "bundesgericht",
            "--batch-size",
            "1",
        )
    assert cluster.written == [upstream[0]["id"]]
    assert update_state(cluster, "bundesgericht-1").mark == datetime.date(
        2026, 11, 10
    )
    out, _ = run(
        cluster, FakeEntscheidsuche(upstream), "--source", "bundesgericht"
    )
    assert "3 listed, 1 already indexed; 2 new" in out
    assert cluster.written == [r["id"] for r in upstream]
    assert update_state(cluster, "bundesgericht-1").mark == datetime.date(
        2026, 11, 30
    )


def test_a_rescraped_cut_text_never_replaces_the_indexed_full_text() -> None:
    record = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    record["attachment"]["content_length"] = 100_000
    full = indexed(record, truncated=False)
    full["document_text"] += " FULL TAIL FROM THE ORIGINAL."
    cluster = FakeCluster({"bundesgericht": [full]})
    rescraped = copy.deepcopy(record)
    rescraped["scrapedate"] = "2026-12-03T04:00:00"
    # The original does not download.
    session = FakeEntscheidsuche([rescraped])
    out, _ = run(
        cluster, session, "--source", "bundesgericht", "--refresh-rescraped"
    )
    assert session.downloads == [record["attachment"]["content_url"]]
    assert cluster.written == []
    document = cluster.store["bundesgericht-1"][record["id"]]
    assert document["truncated"] is False
    assert "FULL TAIL" in document["document_text"]
    assert "0 new, 0 updated" in out
    assert "1 kept with their indexed full text" in out


def test_sources_without_an_index_do_not_break_the_failure_streak() -> None:
    sources = ("bundesgericht", "atf", "zh_og", "be_og", "vd_tc", "ag_og")
    imported = ("bundesgericht", "zh_og", "vd_tc")
    cluster = FakeCluster(
        {
            source: [
                {
                    "record_key": f"{source}-x",
                    "decision_date": "2026-11-02",
                    "scraped_at": "2026-11-10",
                }
            ]
            for source in imported
        }
    )
    session = FakeEntscheidsuche([], down=True)
    with pytest.raises(CommandError, match="failed for 3 sources in a row"):
        run(cluster, session, "--source", ",".join(sources))
    assert len(session.bodies) == 3


def test_each_read_pages_on_its_own_count_and_the_listing_pages() -> None:
    cluster = federal_cluster()
    first = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    second = bger(102, "2026-11-21", "2026-11-29T04:00:00")
    third = bger(103, "2026-11-22", "2026-11-30T04:00:00")
    fourth = bger(104, "2026-11-23", "2026-12-01T04:00:00")
    # The third id twice upstream, the copy with stale dates (outside the
    # listing window): its read by id counts three hits for two ids.
    copy_of_third = copy.deepcopy(third)
    copy_of_third["scrapedate"] = "2023-01-01T00:00:00"
    copy_of_third["date"] = "2020-01-01"
    session = FakeEntscheidsuche([first, second, third, fourth, copy_of_third])
    out, _ = run(
        cluster,
        session,
        "--source",
        "bundesgericht",
        "--batch-size",
        "2",
        "--list-size",
        "2",
    )
    assert "4 listed, 0 already indexed; 4 new" in out
    assert cluster.written == [
        first["id"],
        second["id"],
        third["id"],
        fourth["id"],
    ]
    # The newest scrape of the record twice upstream is written.
    assert cluster.store["bundesgericht-1"][third["id"]]["scraped_at"] == (
        "2026-11-30"
    )
    # Two listing pages; one read for the first two ids, two for the next.
    assert len(session.listings()) == 2
    assert len(session.readings()) == 3


def test_a_placeholder_only_source_lists_only_its_recent_decisions() -> None:
    # Every record of this court carries the placeholder scrape date, as
    # the importer stored it: neither a mark nor a scrape window from it.
    old = fixture(LU_RR)
    old["id"] = "LU_RR_001_old_2019-01-01"
    old["date"] = "2019-01-01"
    cut = fixture(LU_RR)
    cut["id"] = "LU_RR_001_cut_2020-01-01"
    cut["date"] = "2020-01-01"
    cut["attachment"]["content_length"] = 100_000
    court = COURTS_BY_SOURCE["lu_rr"]
    held = [
        map_hit(record, collector_name="lu_rr", court=court)
        for record in (fixture(LU_RR), old, cut)
    ]
    assert {d["scraped_at"] for d in held if d} == {"2023-01-01"}
    cluster = FakeCluster({"lu_rr": [d for d in held if d]})
    for week in range(3):
        session = FakeEntscheidsuche([fixture(LU_RR), old, cut])
        out, _ = run(
            cluster,
            session,
            "--source",
            "lu_rr",
            today=TODAY + datetime.timedelta(weeks=week),
        )
        assert (
            "lu_rr: since 2025-10-21, decided since 2025-10-21: 1 listed, "
            "1 already indexed; 0 new" in out
        )
        assert session.downloads == [] and session.readings() == []
    assert UPDATE_META_KEY not in cluster.meta["lu_rr-1"]


# -- writing ------------------------------------------------------------------


def test_the_write_block_is_lifted_for_the_writing_only() -> None:
    cluster = federal_cluster()
    cluster.blocked.add("bundesgericht-1")
    record = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    run(cluster, FakeEntscheidsuche([record]), "--source", "bundesgericht")
    assert cluster.written == [record["id"]]
    assert cluster.settings_calls == [
        ("bundesgericht-1", {"index.blocks.write": False}),
        ("bundesgericht-1", {"index.blocks.write": True}),
    ]
    assert cluster.blocked == {"bundesgericht-1"}
    assert update_state(cluster, "bundesgericht-1").mark == datetime.date(
        2026, 11, 28
    )


def test_a_rebuild_during_the_run_is_written_into_never_recreated() -> None:
    record = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    cluster = federal_cluster()

    def rebuilt() -> None:
        # import_entscheidsuche --recreate-index swaps the alias and
        # deletes the version it replaces.
        cluster.store["bundesgericht-2"] = {}
        cluster.aliases["bundesgericht"] = ["bundesgericht-2"]
        del cluster.store["bundesgericht-1"]

    cluster.before_writing = rebuilt
    with pytest.raises(CommandError, match="no longer points at"):
        run(cluster, FakeEntscheidsuche([record]), "--source", "bundesgericht")
    assert set(cluster.store) == {"bundesgericht-2"}
    assert record["id"] in cluster.store["bundesgericht-2"]

    cluster = federal_cluster()

    def dropped() -> None:
        del cluster.aliases["bundesgericht"]
        del cluster.store["bundesgericht-1"]

    cluster.before_writing = dropped
    with pytest.raises(CommandError, match="1 document"):
        run(cluster, FakeEntscheidsuche([record]), "--source", "bundesgericht")
    # require_alias: the bulk request refused, no index created.
    assert cluster.store == {} and cluster.written == []


def test_a_concrete_index_is_written_by_its_name() -> None:
    # A source imported before aliases were used: no alias to require.
    cluster = federal_cluster()
    cluster.store["bundesgericht"] = cluster.store.pop("bundesgericht-1")
    cluster.meta["bundesgericht"] = cluster.meta.pop("bundesgericht-1")
    del cluster.aliases["bundesgericht"]
    record = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    run(cluster, FakeEntscheidsuche([record]), "--source", "bundesgericht")
    assert record["id"] in cluster.store["bundesgericht"]
    assert update_state(cluster, "bundesgericht").mark == datetime.date(
        2026, 11, 28
    )


def test_a_partial_answer_of_the_index_fails_the_source() -> None:
    cluster = federal_cluster()
    cluster.timed_out = True
    record = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    with pytest.raises(CommandError, match="answered for part of the index"):
        run(cluster, FakeEntscheidsuche([record]), "--source", "bundesgericht")
    assert cluster.written == []


# -- real Elasticsearch -------------------------------------------------------


def _local_es_or_skip() -> Any:
    """A client for a disposable test cluster, or skip.

    Only ``TEST_ES_URL`` is used, never ``ES_HOST_URL``.
    """
    from elasticsearch import Elasticsearch

    url = os.environ.get("TEST_ES_URL", "")
    if not url:
        pytest.skip("TEST_ES_URL is not set")
    es = Elasticsearch(url, request_timeout=10)
    if not es.ping():
        pytest.skip(f"No Elasticsearch at {url}")
    return es


@pytest.fixture
def source_alias() -> Iterator[tuple[Any, str, str]]:
    """``bundesgericht``'s documents under a throwaway alias.

    The command updates a registered source, so the test points the source
    key at a unique alias for its duration.
    """
    es = _local_es_or_skip()
    alias = f"test-update-{uuid.uuid4().hex[:8]}"
    index = f"{alias}-20261201000000000000"
    es.indices.create(index=index, **case_law_index_body())
    es.indices.put_alias(index=index, name=alias)
    held = indexed(bger(100, "2026-11-02", "2026-11-10T04:00:00"))
    es.index(index=index, id=held["record_key"], document=held)
    es.indices.refresh(index=index)
    # As es-legal-setup leaves the production indexes.
    es.indices.put_settings(index=index, settings={"index.blocks.write": True})
    try:
        yield es, alias, index
    finally:
        es.indices.delete(index=index, ignore_unavailable=True)


def test_update_on_a_real_index(source_alias: tuple[Any, str, str]) -> None:
    es, alias, index = source_alias
    court = COURTS_BY_SOURCE["bundesgericht"]
    renamed = type(court)(
        alias,
        court.selectors,
        name=court.name,
        citation_style=court.citation_style,
    )
    upstream = [
        bger(100, "2026-11-02", "2026-11-10T04:00:00"),
        bger(101, "2026-11-20", "2026-11-28T04:00:00"),
    ]
    session = FakeEntscheidsuche(upstream)
    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(command.Command, "_client", return_value=es),
        mock.patch.object(command, "source_session", return_value=session),
        mock.patch.dict(COURTS_BY_SOURCE, {alias: renamed}),
        mock.patch.dict(
            SOURCES_BY_KEY, {alias: SOURCES_BY_KEY["bundesgericht"]}
        ),
    ):
        call_command(
            "update_entscheidsuche",
            "--source",
            alias,
            "--delay",
            "0",
            stdout=out,
            stderr=err,
        )
    assert (
        f"{alias}: since 2026-10-27, decided since 2026-10-19: 2 listed, "
        "1 already indexed; 1 new, 0 updated" in out.getvalue()
    )
    assert es.count(index=alias)["count"] == 2
    document = es.get(index=alias, id=upstream[1]["id"])["_source"]
    assert document["collector_name"] == alias
    meta = es.indices.get_mapping(index=index)[index]["mappings"]["_meta"]
    assert meta[UPDATE_META_KEY]["scraped_through"] == "2026-11-28"
    # The case-law mapping version is kept beside the mark.
    assert meta["lr_case_law_mapping"] >= 1
    assert update_state(es, index) == UpdateState(datetime.date(2026, 11, 28))
    # The write block was lifted for the writing only.
    settings = es.indices.get_settings(index=index)[index]["settings"]
    assert settings["index"]["blocks"]["write"] == "true"


def test_the_update_state_survives_reindex_case_law() -> None:
    es = _local_es_or_skip()
    alias = f"test-update-{uuid.uuid4().hex[:8]}"
    index = f"{alias}-20261201000000000000"
    es.indices.create(index=index, **case_law_index_body())
    es.indices.put_alias(index=index, name=alias)
    held = indexed(bger(100, "2026-11-02", "2026-11-10T04:00:00"))
    es.index(index=index, id=held["record_key"], document=held, refresh=True)
    state = UpdateState(
        datetime.date(2026, 11, 28),
        {"CH_BGer_x": Retry(2, "2026-11-20T04:00:00")},
        (("CH_BGer_y", "2026-11-30"),),
        datetime.date(2026, 11, 2),
        datetime.date(2026, 11, 3),
        datetime.date(2025, 4, 1),
    )
    try:
        # Saved through the alias, beside the case-law mapping version.
        save_update_state(es, alias, state)
        meta = es.indices.get_mapping(index=index)[index]["mappings"]["_meta"]
        assert meta["lr_case_law_mapping"] >= 1
        assert update_state(es, alias) == state
        rebuild = reindex_case_law.Command()
        rebuild._rebuild(es, rebuild._plan(es, alias, False), False)
        [new_index] = list(es.indices.get_alias(name=alias).body)
        assert new_index != index
        assert update_state(es, new_index) == state
        new_meta = es.indices.get_mapping(index=new_index)[new_index][
            "mappings"
        ]["_meta"]
        assert new_meta["lr_case_law_mapping"] >= 1
        assert es.count(index=alias)["count"] == 1
    finally:
        # Named indexes: a cluster refuses wildcard deletes by default
        # (action.destructive_requires_name).
        created = list(es.indices.get(index=f"{alias}-*").body)
        if created:
            es.indices.delete(index=created, ignore_unavailable=True)


def test_bulk_write_requires_the_alias_on_a_real_cluster() -> None:
    es = _local_es_or_skip()
    alias = f"test-update-gone-{uuid.uuid4().hex[:8]}"
    written, failed = bulk_write(
        es,
        alias,
        [{"record_key": "x", "document_text": "t"}],
        chunk_size=10,
        require_alias=True,
    )
    assert (written, failed) == (0, 1)
    assert not es.indices.exists(index=alias)
