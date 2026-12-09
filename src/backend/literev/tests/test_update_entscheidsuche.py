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
import io
import json
import os
import uuid

from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
import requests

from django.core.management import call_command
from django.core.management.base import CommandError

from literev.libs.entscheidsuche import (
    COURTS_BY_SOURCE,
    SOURCE_FIELDS,
    map_hit,
)
from literev.libs.entscheidsuche_update import (
    LISTING_FIELDS,
    UPDATE_META_KEY,
    ids_query,
    needs_reading,
    record_mark,
    scrape_query,
    start_date,
    update_mark,
)
from literev.libs.sources import SOURCES_BY_KEY
from literev.management.commands import update_entscheidsuche as command
from lr_search import case_law_index_body

DATA = Path(__file__).parent / "data" / "entscheidsuche"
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


@pytest.mark.parametrize(
    ("held", "rescraped", "expected"),
    [
        (None, False, "new"),
        ({"scraped_at": "2026-07-03", "truncated": True}, False, "truncated"),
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
    assert needs_reading(held, record, rescraped=rescraped) == expected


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

    def get_mapping(self, index: str) -> dict[str, Any]:
        mappings: dict[str, Any] = {
            "properties": {"record_key": {"type": "text"}}
        }
        if self.cluster.meta.get(index):
            mappings["_meta"] = dict(self.cluster.meta[index])
        return {index: {"mappings": mappings}}

    def put_mapping(self, index: str, meta: dict[str, Any]) -> None:
        # Elasticsearch replaces _meta as a whole.
        self.cluster.meta[index] = dict(meta)

    def get_settings(self, index: str, name: str) -> dict[str, Any]:
        return {index: {"settings": {"index": {"blocks": {"write": "false"}}}}}

    def put_settings(self, index: str, settings: dict[str, Any]) -> None:
        raise AssertionError("no write block to lift")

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
        self.refreshed: list[str] = []
        self.written: list[str] = []
        self.rejected: set[str] = set()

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
            wanted = query["ids"]["values"]
            return {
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
                }
            }
        # newest_scraped: the newest scraped_at that is not in the future.
        assert query == {"range": {"scraped_at": {"lte": "now/d"}}}
        scraped = sorted(
            (
                d
                for d in documents.values()
                if d.get("scraped_at") and d["scraped_at"] <= today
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
        self, _client: Any, actions: Iterable[dict[str, Any]], **_: Any
    ) -> Iterator[tuple[bool, dict[str, Any]]]:
        for action in actions:
            assert action["_index"] in self.store, "never creates an index"
            if action["_id"] in self.rejected:
                yield False, {"index": {"_id": action["_id"], "error": "x"}}
                continue
            self.store[action["_index"]][action["_id"]] = action["_source"]
            self.written.append(action["_id"])
            yield True, {}


def run(
    cluster: Any, session: FakeEntscheidsuche, *args: str
) -> tuple[str, str]:
    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(command.Command, "_client", return_value=cluster),
        mock.patch.object(command, "source_session", return_value=session),
        mock.patch(
            "elasticsearch.helpers.streaming_bulk", cluster.streaming_bulk
        ),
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
    assert cluster.refreshed == ["bundesgericht-1"]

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
    # entscheidsuche stamps this decision of 2025-11-04 with the placeholder
    # scrape date 2023-01-01: the decision window finds it.
    cluster = FakeCluster(
        {
            "lu_rr": [
                {
                    "record_key": "LU_RR_x",
                    "decision_date": "2025-11-10",
                    "scraped_at": "2026-10-20",
                    "truncated": False,
                }
            ]
        }
    )
    session = FakeEntscheidsuche([fixture(LU_RR)])
    out, _ = run(cluster, session, "--source", "lu_rr")
    assert cluster.written == [LU_RR]
    assert "lu_rr: since 2026-10-06, decided since 2025-10-27" in out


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
    # Next week it still does not: listed again, nothing written.
    session = FakeEntscheidsuche([record])
    out, _ = run(cluster, session, "--source", "bundesgericht")
    assert session.downloads == [url]
    assert "0 new, 0 updated" in out and "1 left truncated" in out
    assert cluster.written == [record["id"]]
    # Then it does: the record is written again with its whole text.
    session = FakeEntscheidsuche([record], {url: original})
    out, _ = run(cluster, session, "--source", "bundesgericht")
    document = cluster.store["bundesgericht-1"][record["id"]]
    assert document["truncated"] is False
    assert "Fin de l'arrêt complet." in document["document_text"]
    assert "0 new, 1 updated" in out and "full text downloaded for 1" in out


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
    # A limited run leaves the mark alone: the next one reads from the
    # newest record written.
    assert UPDATE_META_KEY not in cluster.meta["bundesgericht-1"]
    assert start_date(cluster, "bundesgericht", 14) == datetime.date(
        2026, 11, 14
    )


def test_rejected_documents_fail_the_run_above_the_threshold() -> None:
    cluster = federal_cluster()
    record = bger(101, "2026-11-20", "2026-11-28T04:00:00")
    cluster.rejected.add(record["id"])
    with pytest.raises(CommandError, match="1 document"):
        run(cluster, FakeEntscheidsuche([record]), "--source", "bundesgericht")
    assert UPDATE_META_KEY not in cluster.meta["bundesgericht-1"]
    out, _ = run(
        cluster,
        FakeEntscheidsuche([record]),
        "--source",
        "bundesgericht",
        "--max-failures",
        "1",
    )
    assert "0 new" not in out and "1 new" in out and "1 failed" in out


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


def test_record_mark_never_moves_back() -> None:
    cluster = federal_cluster()
    record_mark(cluster, "bundesgericht-1", datetime.date(2026, 12, 1))
    record_mark(cluster, "bundesgericht-1", datetime.date(2026, 11, 1))
    assert update_mark(cluster, "bundesgericht-1") == datetime.date(
        2026, 12, 1
    )
    assert cluster.meta["bundesgericht-1"]["lr_case_law_mapping"] == 1
    # The mark counts beside the documents' scrape dates.
    assert start_date(
        cluster, "bundesgericht", 14, mark=datetime.date(2026, 12, 1)
    ) == datetime.date(2026, 11, 17)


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
    assert update_mark(es, index) == datetime.date(2026, 11, 28)
    assert start_date(es, index, 14) == datetime.date(2026, 11, 14)
