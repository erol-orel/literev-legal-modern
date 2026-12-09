"""Tests for keeping the Geneva chambers current from entscheidsuche.ch.

The records are the real Geneva fixtures of ``test_entscheidsuche``
(``data/entscheidsuche/geneva_records.json``). The entscheidsuche endpoint is
replaced by a fake session; Elasticsearch by a fake cluster, except in the
tests marked for a disposable cluster (``TEST_ES_URL``), which check the
presence query, the write block and the source freshness on a real one.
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

from django.core.management import call_command
from django.core.management.base import CommandError

from literev.libs.entscheidsuche import GENEVA_SERIES
from literev.libs.entscheidsuche_update import (
    newest_decision,
    newest_scraped,
    writable,
)
from literev.libs.geneva_update import (
    COLLECTION_CODES,
    EARLIER_RUN,
    GENEVA_CHAMBER_SOURCES,
    GENEVA_FEEDS,
    TO_REFRESH,
    TO_RENUMBER,
    chamber_document,
    collection_series,
    document_series,
    feed_query,
    feeds_of,
    present_records,
    split_abstract,
)
from literev.libs.search import FRESHNESS_BODY
from literev.management.commands import update_geneva_chambers as command
from lr_search import case_law_index_body
from lr_search.geneva_export import GENEVA_CHAMBERS, GENEVA_COLLECTIONS

DATA = Path(__file__).parent / "data" / "entscheidsuche"
GENEVA = json.loads((DATA / "geneva_records.json").read_text())
ACPR = "GE_CJ_011_P-19546-2024_2025-10-07"
OARP = "GE_CJ_009_P-16296-2020_2022-05-12"
ACJC = "GE_CJ_002_C-4866-2025_2025-10-06"
DCSO = "GE_CJ_007_A-4561-2025_2026-11-06"
ATA = "GE_CJ_013_A-2770-2025_2025-09-08"
OLD_ATA = "GE_CJ_013_A-304-2001_2002-02-05"


def geneva(name: str) -> dict[str, Any]:
    return copy.deepcopy(GENEVA[name])


def feed(code: str) -> Any:
    return next(f for f in GENEVA_FEEDS if f.code == code)


def export_record(
    record_key: str,
    decision_type: str,
    procedure_type: str,
    decision_date: str,
    collector_name: str,
) -> dict[str, Any]:
    """A chamber document as the export rebuild writes it (trimmed)."""
    return {
        "record_key": record_key,
        "decision_type": decision_type,
        "procedure_type": procedure_type,
        "decision_date": decision_date,
        "collector_name": collector_name,
        "document_text": "république et canton de genève pouvoir judiciaire",
        "document": "<html><body>…</body></html>",
        "summary": "",
        "descriptors": "",
        "standards": "",
        "result": "REJETE",
    }


# -- mapping ------------------------------------------------------------------


def test_feeds_follow_the_exports_collections() -> None:
    assert len({f.code for f in GENEVA_FEEDS}) == len(GENEVA_FEEDS)
    assert len({f.collection for f in GENEVA_FEEDS}) == len(GENEVA_FEEDS)
    for item in GENEVA_FEEDS:
        assert GENEVA_COLLECTIONS[item.collection] == item.chamber
        assert item.code in GENEVA_SERIES
    assert set(GENEVA_CHAMBER_SOURCES) == set(GENEVA_CHAMBERS)
    # The collections of the export without a feed on entscheidsuche: the
    # control of the communes (dccr), and atas / cst, the separate sources
    # ge_cj_014 / ge_cj_015.
    assert set(GENEVA_COLLECTIONS) - {f.collection for f in GENEVA_FEEDS} == {
        "dccr",
        "cst",
        "atas",
    }


def test_each_collection_has_the_series_of_its_court() -> None:
    assert set(COLLECTION_CODES) == set(GENEVA_COLLECTIONS) - {"dccr"}
    assert collection_series("pcpr") == ("ACPR",)
    assert collection_series("CAPH") == ("ACJC", "CAPH")
    assert collection_series("atas") == ("ATAS",)
    assert collection_series("dccr") == ()
    # A chamber source by its collection, another source by its court.
    assert document_series("chambre_administrative", "ata") == ("ATA",)
    assert document_series("ge_cj_014", "ge_cj_014") == ("ATAS",)
    assert document_series("ge_tapi", "ge_tapi") == ("JTAPI",)
    assert document_series("ge_tp", "ge_tp") == ()
    assert document_series("bundesgericht", "bundesgericht") == ()


def test_chamber_document_has_the_export_shape() -> None:
    document = chamber_document(geneva(ACPR), feed("GE_CJ_011"))
    assert document is not None
    assert document["record_key"] == ACPR
    assert document["collector_name"] == "pcpr"
    assert document["decision_type"] == "ACPR/813/2025"
    assert document["procedure_type"] == "P/19546/2024"
    assert document["citation"] == "ACPR/813/2025"
    assert document["decision_date"] == "2025-10-07"
    assert document["descriptors"] == (
        "SUSPENSION DE LA PROCÉDURE;PRINCIPE DE LA CÉLÉRITÉ"
    )
    assert document["summary"] == ""
    assert document["standards"].startswith("CPP.314;Cst.29")
    assert document["court"] == "Cour de justice, Chambre pénale de recours"
    assert document["canton"] == "GE"
    assert document["language"] == "fr"
    # Only the export has the HTML and the outcome: left empty.
    assert document["document"] == ""
    assert document["result"] == ""
    assert "dockets" not in document
    assert "Chambre pénale de recours" in document["document_text"]


def test_a_two_digit_year_is_kept_as_written() -> None:
    document = chamber_document(geneva(DCSO), feed("GE_CJ_007"))
    assert document is not None
    assert document["decision_type"] == "DCSO/868/26"
    assert document["collector_name"] == "dcso"


def test_a_decision_without_number_keeps_its_case_number() -> None:
    document = chamber_document(geneva(OLD_ATA), feed("GE_CJ_013"))
    assert document is not None
    assert document["decision_type"] == ""
    assert document["procedure_type"] == "A/304/2001"
    assert document["citation"] == "A/304/2001"
    assert document["descriptors"].startswith(
        "AMENAGEMENT DU TERRITOIRE;CONSTRUCTION ET INSTALLATION;"
    )
    assert document["summary"].startswith("Lorsqu")


def test_split_abstract() -> None:
    assert split_abstract("; LÉSION ; AMENDE | Une phrase.") == (
        "LÉSION;AMENDE",
        "Une phrase.",
    )
    assert split_abstract("") == ("", "")


def scrape_window(body: dict[str, Any]) -> str | None:
    """The scrape date a feed query reads from."""
    for clause in body["query"]["bool"]["filter"]:
        for option in clause.get("bool", {}).get("should", []):
            if "range" in option:
                return str(option["range"]["scrapedate"]["gte"])
    return None


def test_feed_query_reads_oldest_scraped_first_from_since() -> None:
    body = feed_query(feeds_of("chambre_penale"), datetime.date(2025, 8, 1))
    # An index without the field sorts it last rather than failing.
    assert body["sort"] == [
        {"scrapedate": {"order": "asc", "unmapped_type": "date"}},
        {"id": "asc"},
    ]
    filters = body["query"]["bool"]["filter"]
    assert {"terms": {"hierarchy": ["GE_CJ_009", "GE_CJ_011"]}} in filters
    assert scrape_window(body) == "2025-08-01"
    # By scrape date only: undated decisions, those with the placeholder
    # date and those published late are read the week they are scraped;
    # records without a scrape date on every run.
    assert not any("date" in clause.get("range", {}) for clause in filters)
    [window] = [clause for clause in filters if "bool" in clause]
    assert {
        "bool": {"must_not": [{"exists": {"field": "scrapedate"}}]}
    } in window["bool"]["should"]
    assert "query" in feed_query(feeds_of("chambre_penale"), None)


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


def page(records: list[dict[str, Any]]) -> FakeResponse:
    return FakeResponse(
        {
            "timed_out": False,
            "_shards": {"total": 1, "successful": 1, "failed": 0},
            "hits": {
                "total": {"value": len(records), "relation": "eq"},
                "hits": [
                    {"_source": r, "sort": [r.get("scrapedate"), r["id"]]}
                    for r in records
                ],
            },
        }
    )


class FakeSession:
    """Serves one page of ``records`` per search, then an empty page."""

    def __init__(
        self,
        pages: dict[str, list[dict[str, Any]]],
        documents: dict[str, FakeResponse] | None = None,
    ) -> None:
        self.pages = pages
        self.documents = documents or {}
        self.bodies: list[dict[str, Any]] = []
        self.downloads: list[str] = []

    def post(
        self, url: str, *, json: dict[str, Any], **_: Any
    ) -> FakeResponse:
        self.bodies.append(json)
        if "search_after" in json:
            return page([])
        codes = next(
            f["terms"]["hierarchy"]
            for f in json["query"]["bool"]["filter"]
            if "terms" in f
        )
        records = [
            r
            for name, rs in self.pages.items()
            for r in rs
            if any(code in r["hierarchy"] for code in codes)
        ]
        return page(records)

    def get(self, url: str, **_: Any) -> FakeResponse:
        self.downloads.append(url)
        return self.documents.get(url, FakeResponse(status_code=404))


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
        return {
            index: {
                "mappings": {
                    "properties": {
                        "record_key": {"type": self.cluster.key_type}
                    }
                }
            }
        }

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
    """Chamber aliases over one index each, holding ``documents``.

    A search answers the freshness aggregation, and returns every document
    of the index as candidate otherwise: the decision is taken in
    :func:`present_records` itself.
    """

    def __init__(self, documents: dict[str, list[dict[str, Any]]]) -> None:
        self.store = {
            f"{chamber}-1": {d["record_key"]: d for d in docs}
            for chamber, docs in documents.items()
        }
        self.aliases = {chamber: [f"{chamber}-1"] for chamber in documents}
        self.blocked = set(self.store)
        self.key_type = "keyword"
        self.indices = FakeIndices(self)
        self.settings_calls: list[tuple[str, dict[str, Any]]] = []
        self.refreshed: list[str] = []
        self.written: list[str] = []
        self.fail_writes = False

    def ping(self) -> bool:
        return True

    def _documents(self, index: str) -> dict[str, dict[str, Any]]:
        names = self.aliases.get(index, [index])
        return {k: v for name in names for k, v in self.store[name].items()}

    def search(self, index: str, **kwargs: Any) -> dict[str, Any]:
        documents = self._documents(index)
        if "aggs" in kwargs:
            dates = [
                d["decision_date"]
                for d in documents.values()
                if d.get("decision_date")
                and d["decision_date"] <= datetime.date.today().isoformat()
            ]
            latest = {"value_as_string": max(dates)} if dates else {}
            return {"aggregations": {"decided": {"latest": latest}}}
        if "sort" in kwargs:
            # newest_scraped: the newest scraped_at first.
            scraped = sorted(
                (d for d in documents.values() if d.get("scraped_at")),
                key=lambda d: d["scraped_at"],
                reverse=True,
            )
            return {
                "hits": {
                    "hits": [
                        {"_id": d["record_key"], "_source": d}
                        for d in scraped[: kwargs.get("size", 10)]
                    ]
                }
            }
        return {
            "hits": {
                "hits": [
                    {"_id": key, "_source": doc}
                    for key, doc in documents.items()
                ]
            }
        }

    def streaming_bulk(
        self, _client: Any, actions: Iterable[dict[str, Any]], **kwargs: Any
    ) -> Iterator[tuple[bool, dict[str, Any]]]:
        for action in actions:
            # Written through the chamber's alias, never creating an index.
            assert kwargs["require_alias"] is True
            [index] = self.aliases[action["_index"]]
            assert index not in self.blocked
            if self.fail_writes:
                raise RuntimeError("cluster gone")
            self.store[index][action["_id"]] = action["_source"]
            self.written.append(action["_id"])
            yield True, {}


def run(
    cluster: FakeCluster, session: FakeSession, *args: str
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
            "update_geneva_chambers",
            "--delay",
            "0",
            *args,
            stdout=out,
            stderr=err,
        )
    return out.getvalue(), err.getvalue()


def penal_cluster() -> FakeCluster:
    """chambre_penale holds ACPR/813/2025 from the export."""
    return FakeCluster(
        {
            "chambre_penale": [
                export_record(
                    "3300001",
                    "ACPR/813/2025",
                    "P/19546/2024",
                    "2025-10-07",
                    "pcpr",
                )
            ]
        }
    )


# -- presence -----------------------------------------------------------------


def _documents(*names: str) -> list[dict[str, Any]]:
    documents = []
    for name in names:
        record = geneva(name)
        item = next(f for f in GENEVA_FEEDS if f.code in record["hierarchy"])
        document = chamber_document(record, item)
        assert document is not None
        documents.append(document)
    return documents


def test_present_by_number_case_and_date_or_earlier_run() -> None:
    cluster = FakeCluster(
        {
            "chambre_civile": [
                # The export writes this series with a four-digit year.
                export_record(
                    "1", "DCSO/868/2026", "A/4561/2025", "2026-11-06", "dcso"
                ),
                # Same case and day, but another decision number.
                export_record(
                    "2", "DAS/1/2025", "C/4866/2025", "2025-10-06", "das"
                ),
            ],
            "chambre_administrative": [
                # Same case and day, no decision number.
                export_record("3", "", "A/2770/2025", "2025-09-08", "ata"),
                export_record("4", "", "A/304/2001", "2002-02-05", "ata"),
            ],
        }
    )
    civil = _documents(DCSO, ACJC)
    assert present_records(cluster, "chambre_civile", civil) == {DCSO: "dcso"}
    administrative = _documents(ATA, OLD_ATA)
    cluster.store["chambre_administrative-1"].pop("4")
    assert present_records(
        cluster, "chambre_administrative", administrative
    ) == {ATA: "ata"}
    cluster.store["chambre_administrative-1"][OLD_ATA] = administrative[1]
    assert present_records(
        cluster, "chambre_administrative", administrative
    ) == {ATA: "ata", OLD_ATA: EARLIER_RUN}


def test_a_case_number_matches_only_in_the_series_of_the_collection() -> None:
    # ATA/975/2025 in case A/2770/2025: a record of the ATA collection in
    # that case on that day is the ruling; one of the Chambre
    # constitutionnelle (ACST) or of the communes' control is another.
    cluster = FakeCluster(
        {
            "chambre_administrative": [
                export_record("3", "", "A/2770/2025", "2025-09-08", "ata"),
                export_record("4", "", "A/2770/2025", "2025-09-08", "cst"),
                export_record("5", "", "A/2770/2025", "2025-09-08", "dccr"),
            ]
        }
    )
    assert present_records(
        cluster, "chambre_administrative", _documents(ATA)
    ) == {ATA: "ata"}
    cluster.store["chambre_administrative-1"].pop("3")
    assert (
        present_records(cluster, "chambre_administrative", _documents(ATA))
        == {}
    )


def test_a_record_of_an_earlier_run_is_refreshed_when_stale() -> None:
    [document] = _documents(ACJC)
    held = dict(document)
    cluster = FakeCluster({"chambre_civile": [held]})
    assert present_records(cluster, "chambre_civile", [document]) == {
        ACJC: EARLIER_RUN
    }
    held["truncated"] = True
    assert present_records(cluster, "chambre_civile", [document]) == {
        ACJC: TO_REFRESH
    }
    held.update(truncated=False, decision_type="")
    assert present_records(cluster, "chambre_civile", [document]) == {
        ACJC: TO_RENUMBER
    }


# -- command ------------------------------------------------------------------


def test_dry_run_reports_and_writes_nothing() -> None:
    cluster = penal_cluster()
    session = FakeSession({"penal": [geneva(OARP), geneva(ACPR)]})
    out, _ = run(cluster, session, "--chamber", "chambre_penale", "--dry-run")
    assert "GE_CJ_011 -> chambre_penale: 1 read, 1 present (pcpr 1)" in out
    assert "GE_CJ_009 -> chambre_penale: 1 read, 0 present, 1 new" in out
    assert f"would add {OARP}: OARP/19/2022 of 2022-05-12 (parp)" in out
    assert (
        "chambre_penale: since 2025-09-23, 2 on entscheidsuche, would add 1."
        in out
    )
    assert cluster.written == []
    assert cluster.settings_calls == []


def test_adds_the_new_decisions_and_puts_the_block_back() -> None:
    cluster = penal_cluster()
    session = FakeSession({"penal": [geneva(OARP), geneva(ACPR)]})
    out, _ = run(cluster, session, "--chamber", "chambre_penale")
    assert cluster.written == [OARP]
    added = cluster.store["chambre_penale-1"][OARP]
    assert added["decision_type"] == "OARP/19/2022"
    assert added["collector_name"] == "parp"
    assert cluster.settings_calls == [
        ("chambre_penale-1", {"index.blocks.write": False}),
        ("chambre_penale-1", {"index.blocks.write": True}),
    ]
    assert cluster.blocked == {"chambre_penale-1"}
    assert cluster.refreshed == ["chambre_penale-1"]
    assert "added 1." in out
    # Default --since before any update: the newest decision held, minus
    # 14 days, as a scrape date (a decision is scraped after it is taken).
    [body] = [b for b in session.bodies if "search_after" not in b]
    assert scrape_window(body) == "2025-09-23"
    assert added["scraped_at"] == "2023-01-01"

    # A second run finds the decision it wrote: nothing more to add. It
    # reads from the newest scrape date of what the updates wrote, minus
    # 14 days.
    second = FakeSession({"penal": [geneva(OARP)]})
    out, _ = run(cluster, second, "--chamber", "chambre_penale")
    assert cluster.written == [OARP]
    assert f"1 present ({EARLIER_RUN} 1)" in out
    [body] = [b for b in second.bodies if "search_after" not in b]
    assert scrape_window(body) == "2022-12-18"
    assert newest_scraped(cluster, "chambre_penale") == datetime.date(
        2023, 1, 1
    )


def test_the_block_is_put_back_when_writing_fails() -> None:
    cluster = penal_cluster()
    cluster.fail_writes = True
    session = FakeSession({"penal": [geneva(OARP)]})
    with pytest.raises(RuntimeError):
        run(cluster, session, "--chamber", "chambre_penale")
    assert cluster.blocked == {"chambre_penale-1"}


def test_since_and_limit() -> None:
    cluster = FakeCluster(
        {
            "chambre_civile": [
                export_record(
                    "1", "ACJC/1/2025", "C/1/2025", "2025-01-08", "acjc"
                )
            ]
        }
    )
    session = FakeSession({"civil": [geneva(ACJC), geneva(DCSO)]})
    out, _ = run(
        cluster,
        session,
        "--chamber",
        "chambre_civile",
        "--since",
        "2025-01-01",
        "--limit",
        "1",
    )
    assert cluster.written == [ACJC]
    assert "(--limit reached)" in out
    [body, *_] = session.bodies
    assert scrape_window(body) == "2025-01-01"


def test_the_same_decision_twice_upstream_is_added_once() -> None:
    cluster = penal_cluster()
    twin = geneva(OARP)
    twin["id"] = "GE_CJ_009_P-16296-2020_2022-05-12-bis"
    session = FakeSession({"penal": [geneva(OARP), twin]})
    out, _ = run(cluster, session, "--chamber", "chambre_penale")
    assert cluster.written == [OARP]
    assert "1 present (this run 1)" in out


def test_capped_texts_are_completed_from_the_original() -> None:
    cluster = penal_cluster()
    record = geneva(OARP)
    record["attachment"]["content_length"] = 100_000
    url = record["attachment"]["content_url"]
    original = (
        "<html><body><p>"
        + record["attachment"]["content"].replace("\n", " ")
        + " Fin de l'ordonnance complète.</p></body></html>"
    ).encode()
    session = FakeSession(
        {"penal": [record]},
        {url: FakeResponse(content=original, content_type="text/html")},
    )
    out, _ = run(cluster, session, "--chamber", "chambre_penale")
    assert session.downloads == [url]
    added = cluster.store["chambre_penale-1"][OARP]
    assert added["truncated"] is False
    assert "Fin de l'ordonnance complète." in added["document_text"]
    assert "full text downloaded for 1" in out


def test_a_record_written_cut_or_misnumbered_is_written_again() -> None:
    record = geneva(OARP)
    record["attachment"]["content_length"] = 100_000
    url = record["attachment"]["content_url"]
    original = (
        "<html><body><p>"
        + record["attachment"]["content"].replace("\n", " ")
        + " Fin de l'ordonnance complète.</p></body></html>"
    ).encode()
    # An earlier run wrote it cut (the original could not be downloaded).
    cluster = penal_cluster()
    session = FakeSession({"penal": [record]})
    run(cluster, session, "--chamber", "chambre_penale")
    assert cluster.store["chambre_penale-1"][OARP]["truncated"] is True
    # The next run downloads the original and writes the record again.
    session = FakeSession(
        {"penal": [record]},
        {url: FakeResponse(content=original, content_type="text/html")},
    )
    out, _ = run(cluster, session, "--chamber", "chambre_penale")
    refreshed = cluster.store["chambre_penale-1"][OARP]
    assert refreshed["truncated"] is False
    assert "Fin de l'ordonnance complète." in refreshed["document_text"]
    assert "0 new (0 without decision number), 1 refreshed" in out
    # A record written with another number (a number its text cites) is
    # written again with its own.
    refreshed["decision_type"] = "AARP/98/2022"
    out, _ = run(
        cluster,
        FakeSession({"penal": [geneva(OARP)]}),
        "--chamber",
        "chambre_penale",
    )
    assert cluster.store["chambre_penale-1"][OARP]["decision_type"] == (
        "OARP/19/2022"
    )
    assert "1 refreshed" in out
    # Up to date: left alone.
    out, _ = run(
        cluster,
        FakeSession({"penal": [geneva(OARP)]}),
        "--chamber",
        "chambre_penale",
    )
    assert "refreshed" not in out
    assert cluster.written == [OARP, OARP, OARP]


def test_a_whole_text_is_never_renumbered_with_a_cut_one() -> None:
    record = geneva(OARP)
    cluster = penal_cluster()
    run(
        cluster,
        FakeSession({"penal": [record]}),
        "--chamber",
        "chambre_penale",
    )
    held = cluster.store["chambre_penale-1"][OARP]
    assert held["truncated"] is False
    # Held whole under another number; upstream now cuts its text and the
    # original does not download: the whole text is kept.
    held["decision_type"] = "AARP/98/2022"
    cut = geneva(OARP)
    cut["attachment"]["content_length"] = 100_000
    session = FakeSession({"penal": [cut]})
    out, _ = run(cluster, session, "--chamber", "chambre_penale")
    assert session.downloads == [cut["attachment"]["content_url"]]
    assert cluster.written == [OARP]
    assert cluster.store["chambre_penale-1"][OARP] is held
    assert "1 kept with their indexed full text" in out
    assert "refreshed" not in out and "left truncated" not in out
    # With the whole text upstream, it is renumbered.
    out, _ = run(
        cluster,
        FakeSession({"penal": [geneva(OARP)]}),
        "--chamber",
        "chambre_penale",
    )
    assert cluster.store["chambre_penale-1"][OARP]["decision_type"] == (
        "OARP/19/2022"
    )
    assert "1 refreshed" in out


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        (lambda c: c.aliases["chambre_penale"].append("other"), "several"),
        (lambda c: setattr(c, "key_type", "long"), "record_key as long"),
        (lambda c: c.store["chambre_penale-1"].clear(), "give --since"),
    ],
)
def test_refusals_leave_the_chamber_unchanged(
    setup: Any, message: str
) -> None:
    cluster = penal_cluster()
    cluster.store["other"] = {}
    setup(cluster)
    session = FakeSession({"penal": [geneva(OARP)]})
    with pytest.raises(CommandError, match="1 problem"):
        run(cluster, session, "--chamber", "chambre_penale")
    assert cluster.written == []
    assert cluster.settings_calls == []


def test_unknown_chamber_is_refused() -> None:
    with pytest.raises(CommandError, match="Unknown chamber"):
        run(penal_cluster(), FakeSession({}), "--chamber", "ge_cj_014")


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
def chamber_index() -> Iterator[tuple[Any, str]]:
    es = _local_es_or_skip()
    index = f"test-geneva-update-{uuid.uuid4().hex[:8]}"
    es.indices.create(index=index, **case_law_index_body())
    records = [
        export_record(
            "1", "DCSO/868/2026", "A/4561/2025", "2026-11-06", "dcso"
        ),
        export_record("2", "DAS/1/2025", "C/4866/2025", "2025-10-06", "das"),
        export_record("3", "", "A/2770/2025", "2025-09-08", "ata"),
        export_record("4", "ATA/1/2025", "A/1/2025", "2025-10-20", "ata"),
    ]
    for record in records:
        es.index(index=index, id=record["record_key"], document=record)
    es.indices.refresh(index=index)
    es.indices.put_settings(index=index, settings={"index.blocks.write": True})
    try:
        yield es, index
    finally:
        es.indices.put_settings(
            index=index, settings={"index.blocks.write": False}
        )
        es.indices.delete(index=index, ignore_unavailable=True)


def test_presence_query_on_a_real_index(
    chamber_index: tuple[Any, str],
) -> None:
    es, index = chamber_index
    documents = _documents(DCSO, ACJC, ATA, OLD_ATA)
    assert present_records(es, index, documents) == {DCSO: "dcso", ATA: "ata"}
    assert newest_decision(es, index) == datetime.date(2026, 11, 6)


def test_writing_through_the_block_on_a_real_index(
    chamber_index: tuple[Any, str],
) -> None:
    from elasticsearch import ApiError

    es, index = chamber_index
    [document] = _documents(ACJC)
    document["decision_date"] = "2026-11-20"
    # The export's records have no scrape date (the field is not mapped).
    assert newest_scraped(es, index) is None
    with pytest.raises(ApiError):
        es.index(index=index, id="x", document={"record_key": "x"})
    with writable(es, index):
        es.index(index=index, id=document["record_key"], document=document)
        es.indices.refresh(index=index)
    with pytest.raises(ApiError):
        es.index(index=index, id="y", document={"record_key": "y"})
    assert present_records(es, index, [document]) == {ACJC: EARLIER_RUN}
    assert newest_scraped(es, index) == datetime.date(2026, 10, 2)
    # The search page's freshness reads the new decision.
    response = es.search(index=index, **FRESHNESS_BODY)
    latest = response["aggregations"]["decided"]["latest"]["value_as_string"]
    assert latest == "2026-11-20"
