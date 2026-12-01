"""Tests for the ``import_entscheidsuche`` management command.

The entscheidsuche endpoint and Elasticsearch are replaced by fakes; the
records are the real fixtures used by ``test_entscheidsuche``.
"""

from __future__ import annotations

import datetime
import io
import json

from pathlib import Path
from typing import Any, Iterator
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError

from literev.libs.entscheidsuche import (
    ALL_COURTS,
    COURTS_BY_SOURCE,
    FEDERAL_COURTS,
)
from literev.management.commands import import_entscheidsuche as command
from literev.management.commands.import_entscheidsuche import (
    CourtStats,
    SourceQueryError,
    build_source_query,
    iter_decisions,
    select_courts,
)

DATA = Path(__file__).parent / "data" / "entscheidsuche"


def record(name: str) -> dict[str, Any]:
    return json.loads((DATA / f"{name}.json").read_text())


class FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def json(self) -> Any:
        return self.payload


class FakeSession:
    """Serves ``pages`` in order and records the request bodies."""

    def __init__(self, pages: list[FakeResponse]) -> None:
        self.pages = list(pages)
        self.bodies: list[dict[str, Any]] = []
        self.urls: list[str] = []

    def post(
        self, url: str, *, json: dict[str, Any], **_: Any
    ) -> FakeResponse:
        self.urls.append(url)
        self.bodies.append(json)
        return self.pages.pop(0)


def page(sources: list[dict[str, Any]], total: int) -> FakeResponse:
    return FakeResponse(
        {
            "hits": {
                "total": {"value": total, "relation": "eq"},
                "hits": [
                    {"_source": source, "sort": [index, source["id"]]}
                    for index, source in enumerate(sources)
                ],
            }
        }
    )


# -- court selection -------------------------------------------------------


def test_select_courts_defaults_to_the_federal_supreme_court() -> None:
    assert select_courts() == [COURTS_BY_SOURCE["bundesgericht"]]


def test_select_courts_by_source_keeps_the_order() -> None:
    courts = select_courts(sources=["vd_tc", "atf"])
    assert [court.source for court in courts] == ["vd_tc", "atf"]


def test_select_courts_by_canton_and_level() -> None:
    assert {c.source for c in select_courts(cantons=["vd", "GE"])} == {
        "vd_tc",
        "vd_tn",
        "ge_tp",
        "ge_tapi",
        "ge_capj",
    }
    assert select_courts(level="federal") == list(FEDERAL_COURTS)
    assert select_courts(cantons=["CH"]) == list(FEDERAL_COURTS)
    assert select_courts(every=True) == list(ALL_COURTS)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"sources": ["chambre_penale"]},  # registered, not from entscheidsuche
        {"sources": ["nope"]},
        {"cantons": ["XX"]},
        {"sources": ["atf"], "every": True},
        {"cantons": ["VD"], "level": "federal"},
    ],
)
def test_select_courts_rejects_bad_selections(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        select_courts(**kwargs)


# -- source query ----------------------------------------------------------


def test_build_source_query_without_filters() -> None:
    body = build_source_query(COURTS_BY_SOURCE["atf"])
    filters = body["query"]["bool"]["filter"]
    assert filters[0] == {"prefix": {"_index": "entscheidsuche.v2-"}}
    assert filters[1] == COURTS_BY_SOURCE["atf"].es_filter()
    # The ECHR chamber is left out of the leading decisions.
    assert filters[1]["bool"]["must_not"] == [
        {"terms": {"hierarchy": ["CH_BGE_012"]}}
    ]
    assert "must" not in body["query"]["bool"]
    assert body["sort"] == [{"date": "desc"}, {"id": "asc"}]


def test_build_source_query_with_all_filters() -> None:
    body = build_source_query(
        COURTS_BY_SOURCE["bundesgericht"],
        language="fr",
        query="429 CPP détention",
        from_date=datetime.date(2015, 1, 1),
        to_date=datetime.date(2020, 12, 31),
        index_prefix="",
    )
    filters = body["query"]["bool"]["filter"]
    assert filters[0] == COURTS_BY_SOURCE["bundesgericht"].es_filter()
    language = filters[1]["bool"]["should"]
    assert language[0] == {"term": {"attachment.language": "fr"}}
    # Records whose recorded language is unusable are fetched too, and
    # re-detected from their text.
    assert language[1] == {
        "bool": {
            "must_not": [
                {"terms": {"attachment.language": ["de", "fr", "it"]}}
            ]
        }
    }
    assert filters[2] == {
        "range": {"date": {"gte": "2015-01-01", "lte": "2020-12-31"}}
    }
    match = body["query"]["bool"]["must"][0]["simple_query_string"]
    assert match["query"] == "429 CPP détention"
    assert match["default_operator"] == "and"
    assert "attachment.content" in match["fields"]
    assert body["sort"][0] == {"_score": "desc"}


# -- paging ----------------------------------------------------------------


def test_iter_decisions_pages_with_search_after() -> None:
    first = [record("ZH_OG_002_UH110338_2013-01-08")] * 2
    second = [record("TI_TRAP_002_60-2018-3_2018-04-17")]
    session = FakeSession([page(first, 3), page(second, 3)])
    stats = CourtStats()
    body = {"query": {"match_all": {}}, "sort": [{"id": "asc"}]}
    results = list(
        iter_decisions(
            session,  # type: ignore[arg-type]
            "https://example.test/_search",
            body,
            batch_size=2,
            verify=True,
            stats=stats,
        )
    )
    assert len(results) == 3
    assert stats.matching == 3
    assert "search_after" not in session.bodies[0]
    assert session.bodies[0]["track_total_hits"] is True
    assert session.bodies[1]["search_after"] == [1, first[1]["id"]]
    assert session.bodies[1]["track_total_hits"] is False
    assert session.bodies[0]["size"] == 2
    assert "attachment.content" in session.bodies[0]["_source"]


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse({"error": "Unknown path"}, status_code=404),
        FakeResponse({"error": {"type": "parse_exception"}}),
    ],
)
def test_iter_decisions_raises_on_errors(response: FakeResponse) -> None:
    session = FakeSession([response])
    with pytest.raises(SourceQueryError):
        list(
            iter_decisions(
                session,  # type: ignore[arg-type]
                "https://example.test/_search",
                {},
                batch_size=10,
                verify=True,
                stats=CourtStats(),
            )
        )


# -- command ---------------------------------------------------------------


class FakeIndices:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete(self, *, index: str, ignore_unavailable: bool) -> None:
        self.deleted.append(index)


class FakeElasticsearch:
    def __init__(self) -> None:
        self.indices = FakeIndices()

    def ping(self) -> bool:
        return True


def fake_streaming_bulk(
    indexed: list[dict[str, Any]],
) -> Any:
    def _bulk(
        client: Any, actions: Iterator[dict[str, Any]], **_: Any
    ) -> Iterator[tuple[bool, dict[str, Any]]]:
        for action in actions:
            indexed.append(action)
            if action["_id"].startswith("TI_"):
                yield False, {"index": {"error": "mapper_parsing_exception"}}
            else:
                yield True, {"index": {"_id": action["_id"]}}

    return _bulk


def run(*args: str, session: FakeSession) -> str:
    out = io.StringIO()
    with mock.patch.object(command, "source_session", return_value=session):
        call_command("import_entscheidsuche", *args, stdout=out, stderr=out)
    return out.getvalue()


def test_command_dry_run_filters_language_and_dates() -> None:
    zh = record("ZH_OG_002_UH110338_2013-01-08")
    ti = record("TI_TRAP_002_60-2018-3_2018-04-17")
    old = {**zh, "id": "ZH_OG_002_OLD_1999-01-01", "date": "1999-01-01"}
    empty = {**zh, "id": "ZH_EMPTY", "attachment": {"content": "[...]"}}
    session = FakeSession([page([zh, ti, old, empty], 4)])
    output = run(
        "--source",
        "zh_og",
        "--language",
        "de",
        "--from-date",
        "2010-01-01",
        "--dry-run",
        session=session,
    )
    assert '"record_key": "ZH_OG_002_UH110338_2013-01-08"' in output
    assert (
        "zh_og: 4 matching, would import 1 (skipped 1 without text, "
        "1 in another language, 1 outside the dates)."
    ) in output
    assert session.urls == [
        "https://entscheidsuche.ch/_search_KI.php/elasticsearch/_search"
    ]


def test_command_indexes_each_court_into_its_own_index() -> None:
    zh = record("ZH_OG_002_UH110338_2013-01-08")
    ti = record("TI_TRAP_002_60-2018-3_2018-04-17")
    session = FakeSession([page([zh], 1), page([ti], 1)])
    indexed: list[dict[str, Any]] = []
    client = FakeElasticsearch()
    with (
        mock.patch.object(
            command.Command, "_destination_client", return_value=client
        ),
        mock.patch(
            "elasticsearch.helpers.streaming_bulk",
            fake_streaming_bulk(indexed),
        ),
    ):
        output = run(
            "--source", "zh_og,ti_trap", "--recreate-index", session=session
        )
    assert [(a["_index"], a["_id"]) for a in indexed] == [
        ("zh_og", zh["id"]),
        ("ti_trap", ti["id"]),
    ]
    assert indexed[0]["_source"]["court"] == "Tribunal supérieur (Obergericht)"
    assert client.indices.deleted == ["zh_og", "ti_trap"]
    assert "zh_og: 1 matching, imported 1" in output
    # A failed bulk action is reported, not fatal.
    assert "ti_trap: 1 matching, imported 0" in output
    assert "1 failed" in output
    assert "2 courts: 2 matching, imported 1" in output


def test_command_continues_after_a_failed_court() -> None:
    zh = record("ZH_OG_002_UH110338_2013-01-08")
    session = FakeSession(
        [FakeResponse({"error": "boom"}, status_code=502), page([zh], 1)]
    )
    indexed: list[dict[str, Any]] = []
    with (
        mock.patch.object(
            command.Command,
            "_destination_client",
            return_value=FakeElasticsearch(),
        ),
        mock.patch(
            "elasticsearch.helpers.streaming_bulk",
            fake_streaming_bulk(indexed),
        ),
        pytest.raises(CommandError, match="1 court\\(s\\) failed: ti_trap"),
    ):
        run("--source", "ti_trap", "--source", "zh_og", session=session)
    assert [a["_index"] for a in indexed] == ["zh_og"]


@pytest.mark.parametrize(
    "args",
    [
        ["--source", "atf", "--all"],
        ["--source", "atf,bundesgericht", "--index", "x"],
        ["--from-date", "2020-01-02", "--to-date", "2020-01-01"],
        ["--source", "chambre_civile"],
    ],
)
def test_command_rejects_bad_arguments(args: list[str]) -> None:
    with pytest.raises(CommandError):
        run(*args, session=FakeSession([]))


def test_command_rejects_malformed_dates() -> None:
    with pytest.raises(CommandError):
        run("--from-date", "01.01.2020", session=FakeSession([]))
