"""Tests for the ``import_entscheidsuche`` management command.

The entscheidsuche endpoint and Elasticsearch are replaced by fakes; the
records are the real fixtures used by ``test_entscheidsuche``.
"""

from __future__ import annotations

import copy
import datetime
import io
import json

from pathlib import Path
from typing import Any, Iterator
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from literev.libs import entscheidsuche_update
from literev.libs.entscheidsuche import (
    ADMINISTRATIVE_BODIES,
    ALL_COURTS,
    COURTS_BY_SOURCE,
    FEDERAL_COURTS,
)
from literev.libs.entscheidsuche_update import (
    UPDATE_META_KEY,
    Retry,
    update_state,
)
from literev.management.commands import import_entscheidsuche as command
from literev.management.commands.import_entscheidsuche import (
    USER_AGENT,
    CourtStats,
    PartialPage,
    SourceQueryError,
    Throttle,
    build_source_query,
    check_page,
    fetch_full_text,
    fetch_page,
    in_date_range,
    is_complete_text,
    is_document_url,
    iter_decisions,
    select_courts,
    source_session,
)
from lr_search import CASE_LAW_MAPPING_VERSION, case_law_index_body

DATA = Path(__file__).parent / "data" / "entscheidsuche"
ZH_OG = "ZH_OG_002_UH110338_2013-01-08"
TI_TRAP = "TI_TRAP_002_60-2018-3_2018-04-17"
ATF = "CH_BGE_006_BGE-143-IV-339_2017"
BGER = "CH_BGer_006_6B-1374-2021_2023-01-18"
SEARCH_URL = "https://entscheidsuche.ch/_search_KI.php/elasticsearch/_search"


def record(name: str) -> dict[str, Any]:
    return json.loads((DATA / f"{name}.json").read_text())


class FakeResponse:
    def __init__(
        self,
        payload: Any = None,
        status_code: int = 200,
        content: bytes = b"",
        content_type: str = "application/json",
        location: str = "",
    ) -> None:
        self.payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)
        self.content = content
        self.headers = {"Content-Type": content_type}
        if location:
            self.headers["Location"] = location

    def json(self) -> Any:
        return self.payload


def page(sources: list[dict[str, Any]], total: int) -> FakeResponse:
    return FakeResponse(
        {
            "timed_out": False,
            "_shards": {"total": 77, "successful": 77, "failed": 0},
            "hits": {
                "total": {"value": total, "relation": "eq"},
                "hits": [
                    {"_source": source, "sort": [index, source["id"]]}
                    for index, source in enumerate(sources)
                ],
            },
        }
    )


EMPTY = page([], 0)


class FakeSession:
    """Serves ``pages`` in order (then empty pages) and ``documents`` by URL."""

    def __init__(
        self,
        pages: list[FakeResponse],
        documents: dict[str, FakeResponse] | None = None,
    ) -> None:
        self.pages = list(pages)
        self.documents = documents or {}
        self.bodies: list[dict[str, Any]] = []
        self.urls: list[str] = []
        self.downloads: list[str] = []

    def post(
        self, url: str, *, json: dict[str, Any], **_: Any
    ) -> FakeResponse:
        self.urls.append(url)
        self.bodies.append(json)
        return self.pages.pop(0) if self.pages else EMPTY

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        # Redirects are followed by the importer itself.
        assert kwargs.get("allow_redirects") is False
        self.downloads.append(url)
        return self.documents.get(url, FakeResponse(status_code=404))


def _iterate(session: FakeSession, stats: CourtStats, **kwargs: Any) -> list:
    return list(
        iter_decisions(
            session,  # type: ignore[arg-type]
            SEARCH_URL,
            {"query": {"match_all": {}}, "sort": [{"id": "asc"}]},
            stats=stats,
            verify=True,
            **{"batch_size": 2, **kwargs},
        )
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
        "ge_cj_014",
        "ge_cj_015",
    }
    assert select_courts(level="federal") == list(FEDERAL_COURTS)
    # The federal authorities are of canton CH too.
    assert [c.source for c in select_courts(cantons=["CH"])] == [
        *(court.source for court in FEDERAL_COURTS),
        "ch_br",
        "ch_vb",
        "ch_edoeb",
        "ch_wbk",
    ]
    assert select_courts(every=True) == list(ALL_COURTS)


def test_select_courts_by_practice_level() -> None:
    assert select_courts(level="administrative") == list(ADMINISTRATIVE_BODIES)
    assert [c.source for c in select_courts(level="arbitration")] == [
        "ta_sst",
        "ta_dzk",
    ]
    assert [
        c.source for c in select_courts(cantons=["LU"], level="administrative")
    ] == ["lu_rr", "lu_bkd", "lu_gsd", "lu_jsd", "lu_avw"]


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
        from_date=datetime.date(2015, 3, 1),
        to_date=datetime.date(2020, 6, 30),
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
    # Whole years, up to the next 1 January, plus undated records: the
    # importer filters on the date read from each decision.
    assert filters[2]["bool"]["should"] == [
        {"range": {"date": {"gte": "2015-01-01", "lte": "2021-01-01"}}},
        {"term": {"date": "2021-01-01"}},
        {"bool": {"must_not": [{"exists": {"field": "date"}}]}},
    ]
    match = body["query"]["bool"]["must"][0]["simple_query_string"]
    assert match["query"] == "429 CPP détention"
    assert match["default_operator"] == "and"
    assert "attachment.content" in match["fields"]
    assert body["sort"][0] == {"_score": "desc"}


def test_atf_volume_year_dates_fall_in_the_window() -> None:
    # ATF 143 IV 339 was decided on 8 June 2017; upstream dates it 2017-01-01.
    body = build_source_query(
        COURTS_BY_SOURCE["atf"],
        from_date=datetime.date(2017, 6, 1),
        to_date=datetime.date(2017, 6, 30),
    )
    window = body["query"]["bool"]["filter"][2]["bool"]["should"][0]
    assert window["range"]["date"]["gte"] <= "2017-01-01"


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        ({"decision_date": "2017-06-08", "decision_year": 2017}, True),
        ({"decision_date": "2017-07-01", "decision_year": 2017}, False),
        ({"decision_date": None, "decision_year": 2017}, True),
        ({"decision_date": None, "decision_year": 2016}, False),
        ({"decision_date": None, "decision_year": None}, False),
    ],
)
def test_in_date_range(document: dict[str, Any], expected: bool) -> None:
    assert (
        in_date_range(
            document, datetime.date(2017, 6, 1), datetime.date(2017, 6, 30)
        )
        is expected
    )


# -- paging ----------------------------------------------------------------


def test_iter_decisions_pages_until_an_empty_page() -> None:
    first = [record(ZH_OG)] * 2
    second = [record(TI_TRAP)]
    # A short page is not the end: only an empty page is.
    session = FakeSession([page(first, 4), page(second, 4), page(first, 4)])
    stats = CourtStats()
    results = _iterate(session, stats)
    assert len(results) == 5
    assert (stats.matching, stats.seen) == (4, 5)
    assert len(session.bodies) == 4
    assert "search_after" not in session.bodies[0]
    assert session.bodies[0]["track_total_hits"] is True
    assert session.bodies[1]["search_after"] == [1, first[1]["id"]]
    assert session.bodies[1]["track_total_hits"] is False
    assert session.bodies[0]["size"] == 2
    assert "attachment.content_length" in session.bodies[0]["_source"]


def test_iter_decisions_can_stop_at_the_count_without_an_empty_page() -> None:
    first = [record(ZH_OG)] * 2
    # A short page below the count does not end the paging...
    session = FakeSession([page(first, 3), page([record(TI_TRAP)], 3)])
    results = _iterate(
        session, CourtStats(), stop_at_total=True, fields=("id",)
    )
    assert len(results) == 3
    # ...the count does: no third request for the empty page.
    assert len(session.bodies) == 2
    assert session.bodies[0]["_source"] == ["id"]
    # An estimated count ("gte") is not trusted.
    estimate = page(first, 2)
    estimate.payload["hits"]["total"]["relation"] = "gte"
    session = FakeSession([estimate])
    assert len(_iterate(session, CourtStats(), stop_at_total=True)) == 2
    assert len(session.bodies) == 2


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
        _iterate(session, CourtStats())
    assert len(session.bodies) == 1  # hard errors are not retried


def test_iter_decisions_rejects_hits_without_sort_values() -> None:
    broken = page([record(ZH_OG)], 1)
    del broken.payload["hits"]["hits"][0]["sort"]
    with pytest.raises(SourceQueryError, match="sort"):
        _iterate(FakeSession([broken]), CourtStats())


@pytest.mark.parametrize(
    "payload",
    [
        {"timed_out": True, "hits": {}},
        {"_shards": {"failed": 2}, "hits": {}},
        {
            "_shards": {
                "failed": 1,
                "failures": [
                    {
                        "index": "entscheidsuche.v2-zh_obergericht",
                        "reason": {"type": "es_rejected_execution"},
                    }
                ],
            },
            "hits": {},
        },
    ],
)
def test_check_page_flags_partial_pages(payload: dict[str, Any]) -> None:
    with pytest.raises(PartialPage):
        check_page(payload, "entscheidsuche.v2-")


def test_check_page_ignores_failures_of_other_indexes() -> None:
    payload = {
        "_shards": {
            "failed": 1,
            "failures": [{"index": "embeddings_qwen3-embedding-8b"}],
        },
        "hits": {"hits": []},
    }
    check_page(payload, "entscheidsuche.v2-")


def test_fetch_page_retries_partial_pages() -> None:
    timed_out = FakeResponse({"timed_out": True, "hits": {}})
    session = FakeSession([timed_out, page([record(ZH_OG)], 1)])
    with mock.patch.object(command.time, "sleep") as sleep:
        payload = fetch_page(
            session,  # type: ignore[arg-type]
            SEARCH_URL,
            {},
            verify=True,
            index_prefix="entscheidsuche.v2-",
            throttle=Throttle(0),
        )
    assert payload["hits"]["total"]["value"] == 1
    assert len(session.bodies) == 2
    assert sleep.called


def test_fetch_page_gives_up_after_repeated_partial_pages() -> None:
    timed_out = FakeResponse({"timed_out": True, "hits": {}})
    session = FakeSession([timed_out] * 3)
    with (
        mock.patch.object(command.time, "sleep"),
        pytest.raises(PartialPage),
    ):
        fetch_page(
            session,  # type: ignore[arg-type]
            SEARCH_URL,
            {},
            verify=True,
            index_prefix="entscheidsuche.v2-",
            throttle=Throttle(0),
        )
    assert len(session.bodies) == 3


def test_source_session_identifies_itself() -> None:
    assert source_session().headers["User-Agent"] == USER_AGENT
    with override_settings(ENTSCHEIDSUCHE_CONTACT_URL="https://example.org"):
        assert source_session().headers["User-Agent"] == (
            f"{USER_AGENT} (+https://example.org)"
        )


# -- full text download ---------------------------------------------------

DOC_URL = "https://entscheidsuche.ch/docs/CH_BGer/CH_BGer_006_6B-333-2025.html"
HTML = FakeResponse(
    content="<html><body><p>Arrêt complet</p></body></html>".encode(),
    content_type="text/html",
)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (DOC_URL, True),
        ("https://www.entscheidsuche.ch/docs/ZH_OG/x.pdf", True),
        ("https://ENTSCHEIDSUCHE.CH:443/docs/x.html", True),
        ("http://entscheidsuche.ch/docs/x.html", False),
        ("https://entscheidsuche.ch:9200/docs/x.html", False),
        ("https://user:pw@entscheidsuche.ch/docs/x.html", False),
        ("https://entscheidsuche.ch.example.test/docs/x.html", False),
        ("https://localhost:9200/_cat/indices", False),
        ("https://169.254.169.254/latest/meta-data/", False),
        ("file:///etc/hostname", False),
        ("https://entscheidsuche.ch:notaport/x", False),
        ("", False),
    ],
)
def test_is_document_url(url: str, expected: bool) -> None:
    assert is_document_url(url) is expected


def _fetch(session: FakeSession, url: str = DOC_URL) -> str | None:
    return fetch_full_text(
        session,  # type: ignore[arg-type]
        url,
        verify=True,
        throttle=Throttle(0),
    )


def test_fetch_full_text_refuses_other_hosts_without_a_request() -> None:
    other = "http://10.0.0.1/x"
    session = FakeSession([], documents={other: HTML})
    assert _fetch(session, other) is None
    assert session.downloads == []


def test_fetch_full_text_follows_a_redirect_on_the_same_host() -> None:
    moved = "https://entscheidsuche.ch/docs/CH_BGer/moved.html"
    session = FakeSession(
        [],
        documents={
            DOC_URL: FakeResponse(status_code=301, location="moved.html"),
            moved: HTML,
        },
    )
    assert _fetch(session) == "Arrêt complet"
    assert session.downloads == [DOC_URL, moved]


@pytest.mark.parametrize(
    "location",
    [
        "https://www.entscheidsuche.ch/docs/CH_BGer/x.html",
        "http://entscheidsuche.ch/docs/CH_BGer/x.html",
        "https://localhost:9200/_cat/indices",
    ],
)
def test_fetch_full_text_refuses_cross_host_redirects(location: str) -> None:
    session = FakeSession(
        [],
        documents={
            DOC_URL: FakeResponse(status_code=302, location=location),
            location: HTML,
        },
    )
    assert _fetch(session) is None
    assert session.downloads == [DOC_URL]


def test_fetch_full_text_stops_after_too_many_redirects() -> None:
    session = FakeSession(
        [],
        documents={DOC_URL: FakeResponse(status_code=302, location=DOC_URL)},
    )
    assert _fetch(session) is None
    assert len(session.downloads) == 4


# -- Elasticsearch fakes ---------------------------------------------------


class FakeIndices:
    def __init__(
        self, indexes: set[str], aliases: dict[str, set[str]] | None = None
    ) -> None:
        self.indexes = set(indexes)
        self.aliases = aliases or {}
        self.actions: list[list[dict[str, Any]]] = []
        self.deleted: list[str] = []
        self.created: dict[str, dict[str, Any]] = {}
        # Each index's mapping _meta.
        self.meta: dict[str, dict[str, Any]] = {}

    def exists(self, *, index: str) -> bool:
        return index in self.indexes or index in self.aliases

    def create(self, *, index: str, **body: Any) -> None:
        assert not self.exists(index=index)
        self.created[index] = body
        self.meta[index] = copy.deepcopy(body["mappings"]["_meta"])
        self.indexes.add(index)

    def _names(self, index: str | list[str]) -> list[str]:
        names = index if isinstance(index, list) else [index]
        return sorted(
            name for each in names for name in self.aliases.get(each, {each})
        )

    def get_mapping(self, *, index: str | list[str]) -> dict[str, Any]:
        return {
            name: {
                "mappings": {"_meta": copy.deepcopy(self.meta.get(name, {}))}
            }
            for name in self._names(index)
        }

    def put_mapping(self, *, index: str, meta: dict[str, Any]) -> None:
        # Elasticsearch replaces _meta as a whole.
        for name in self._names(index):
            self.meta[name] = copy.deepcopy(meta)

    def exists_alias(self, *, name: str) -> bool:
        return name in self.aliases

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {index: {"aliases": {name: {}}} for index in self.aliases[name]}

    def refresh(self, *, index: str) -> None:
        assert index in self.indexes

    def update_aliases(self, *, actions: list[dict[str, Any]]) -> None:
        # Elasticsearch applies the actions of one request atomically.
        self.actions.append(actions)
        for action in actions:
            if "remove_index" in action:
                name = action["remove_index"]["index"]
                self.indexes.discard(name)
                for targets in self.aliases.values():
                    targets.discard(name)
        for action in actions:
            if "add" in action:
                add = action["add"]
                assert add["alias"] not in self.indexes, "alias = index name"
                self.aliases.setdefault(add["alias"], set()).add(add["index"])
        self.aliases = {name: t for name, t in self.aliases.items() if t}

    def delete(self, *, index: str, ignore_unavailable: bool) -> None:
        self.deleted.append(index)
        self.indexes.discard(index)


class FakeClient:
    def __init__(self, indices: FakeIndices) -> None:
        self.indices = indices

    def ping(self) -> bool:
        return True


def aliased(*sources: str) -> FakeIndices:
    """Indexes already imported behind their alias (``<source>-1``)."""
    return FakeIndices(
        {f"{source}-1" for source in sources},
        aliases={source: {f"{source}-1"} for source in sources},
    )


# -- command ---------------------------------------------------------------


def fake_streaming_bulk(
    indexed: list[dict[str, Any]],
    indices: FakeIndices | None = None,
    failing: tuple[str, ...] = ("TI_",),
) -> Any:
    def _bulk(
        client: Any, actions: Iterator[dict[str, Any]], **_: Any
    ) -> Iterator[tuple[bool, dict[str, Any]]]:
        for action in actions:
            indexed.append(action)
            if indices is not None and action["_index"] not in indices.aliases:
                indices.indexes.add(action["_index"])
            if action["_id"].startswith(failing):
                yield (
                    False,
                    {
                        "index": {
                            "_id": action["_id"],
                            "error": "mapper_parsing_exception",
                        }
                    },
                )
            else:
                yield True, {"index": {"_id": action["_id"]}}

    return _bulk


def run(*args: str, session: FakeSession) -> tuple[str, str]:
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(command, "source_session", return_value=session):
        call_command(
            "import_entscheidsuche",
            "--delay",
            "0",
            *args,
            stdout=out,
            stderr=err,
        )
    return out.getvalue(), err.getvalue()


def index_with(
    indexed: list[dict[str, Any]],
    indices: FakeIndices | None = None,
    **kwargs: Any,
) -> Any:
    indices = indices if indices is not None else FakeIndices(set())
    client = FakeClient(indices)
    return (
        mock.patch.object(
            command.Command, "_destination_client", return_value=client
        ),
        mock.patch(
            "elasticsearch.helpers.streaming_bulk",
            fake_streaming_bulk(indexed, indices, **kwargs),
        ),
    )


def test_command_dry_run_filters_language_and_dates() -> None:
    zh = record(ZH_OG)
    ti = record(TI_TRAP)
    old = {**zh, "id": "ZH_OG_002_OLD_1999-01-05", "date": "1999-01-05"}
    empty = {**zh, "id": "ZH_EMPTY", "attachment": {"content": "[...]"}}
    session = FakeSession([page([zh, ti, old, empty], 4)])
    output, errors = run(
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
    assert set(session.urls) == {SEARCH_URL}
    assert errors == ""


def test_atf_imported_for_its_exact_date_window() -> None:
    session = FakeSession([page([record(ATF)], 1)])
    output, _ = run(
        "--source",
        "atf",
        "--from-date",
        "2017-06-01",
        "--to-date",
        "2017-06-30",
        "--dry-run",
        session=session,
    )
    assert "atf: 1 matching, would import 1" in output


def test_command_indexes_each_court_into_its_own_index() -> None:
    zh = record(ZH_OG)
    ti = record(TI_TRAP)
    session = FakeSession([page([zh], 1), EMPTY, page([ti], 1)])
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed, aliased("zh_og", "ti_trap"))
    with patches[0], patches[1]:
        output, _ = run(
            "--source", "zh_og,ti_trap", "--max-failures", "1", session=session
        )
    assert [(a["_index"], a["_id"]) for a in indexed] == [
        ("zh_og", zh["id"]),
        ("ti_trap", ti["id"]),
    ]
    assert indexed[0]["_source"]["court"] == "Tribunal supérieur (Obergericht)"
    assert "zh_og: 1 matching, imported 1" in output
    # A failed bulk action is reported; within --max-failures it is not
    # fatal.
    assert "ti_trap: 1 matching, imported 0" in output
    assert "1 failed" in output
    assert "2 courts: 2 matching, imported 1" in output


def test_command_fails_when_bulk_actions_fail() -> None:
    session = FakeSession([page([record(TI_TRAP)], 1)])
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed)
    with (
        patches[0],
        patches[1],
        pytest.raises(CommandError, match="1 bulk action"),
    ):
        run("--source", "ti_trap", session=session)


def test_command_continues_after_a_failed_court() -> None:
    session = FakeSession(
        [
            FakeResponse({"error": "boom"}, status_code=502),
            page([record(ZH_OG)], 1),
        ]
    )
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed, aliased("zh_og", "ti_trap"))
    with (
        patches[0],
        patches[1],
        pytest.raises(CommandError, match="ti_trap: HTTP 502"),
    ):
        run("--source", "ti_trap", "--source", "zh_og", session=session)
    assert [a["_index"] for a in indexed] == ["zh_og"]


def test_command_warns_when_fewer_decisions_arrive_than_matched() -> None:
    session = FakeSession([page([record(ZH_OG)], 5)])
    _, errors = run("--source", "zh_og", "--dry-run", session=session)
    assert "reported 5 matching decisions but sent 1" in errors


def test_command_downloads_the_full_text_of_capped_decisions() -> None:
    capped = record(BGER)
    capped["attachment"]["content_length"] = 100_000
    url = capped["attachment"]["content_url"]
    original = (
        "<html><body><p>Bundesgericht</p><p>Objet</p>"
        "<p>Indemnité de détention injustifiée</p>"
        + "<p>Le recours est rejeté dans la mesure où il est recevable.</p>"
        * 200
        + "<p>Par ces motifs, le Tribunal fédéral prononce :</p></body></html>"
    ).encode()
    session = FakeSession(
        [page([capped], 1)],
        documents={
            url: FakeResponse(content=original, content_type="text/html")
        },
    )
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed)
    with patches[0], patches[1]:
        output, _ = run("--source", "bundesgericht", session=session)
    assert session.downloads == [url]
    document = indexed[0]["_source"]
    assert document["truncated"] is False
    assert document["document_text"].endswith("Tribunal fédéral prononce :")
    assert "full text downloaded for 1, 0 left truncated" in output


def test_command_keeps_the_cut_text_when_the_download_fails() -> None:
    capped = record(BGER)
    capped["attachment"]["content_length"] = 100_000
    session = FakeSession([page([capped], 1)])
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed)
    with patches[0], patches[1]:
        output, _ = run("--source", "bundesgericht", session=session)
    assert indexed[0]["_source"]["truncated"] is True
    assert "full text downloaded for 0, 1 left truncated" in output


def test_first_import_creates_a_version_behind_the_alias() -> None:
    indices = FakeIndices(set())
    session = FakeSession([page([record(ZH_OG)], 1)])
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed, indices)
    with patches[0], patches[1]:
        output, _ = run("--source", "zh_og", session=session)
    new_index = indexed[0]["_index"]
    assert new_index.startswith("zh_og-")
    assert indices.aliases == {"zh_og": {new_index}}
    assert indices.indexes == {new_index}
    assert f"zh_og: alias now points to {new_index}." in output
    # The version is created with the case-law text analyzer (elision).
    assert indices.created == {new_index: case_law_index_body()}


def test_first_import_without_documents_leaves_no_index() -> None:
    indices = FakeIndices(set())
    patches = index_with([], indices)
    with patches[0], patches[1]:
        run("--source", "zh_og", session=FakeSession([EMPTY]))
    assert indices.aliases == {}
    assert indices.indexes == set()


def test_recreate_index_swaps_in_a_new_version() -> None:
    indices = aliased("zh_og")
    session = FakeSession([page([record(ZH_OG)], 1)])
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed, indices)
    with patches[0], patches[1]:
        output, _ = run(
            "--source", "zh_og", "--recreate-index", session=session
        )
    new_index = indexed[0]["_index"]
    assert new_index.startswith("zh_og-")
    assert indices.aliases == {"zh_og": {new_index}}
    assert indices.indexes == {new_index}
    assert (
        f"zh_og: alias now points to {new_index} (removed zh_og-1)." in output
    )


#: The update's state of an index (``update_entscheidsuche``).
UPDATE_STATE = {
    "scraped_through": "2026-11-01",
    "retries": [{"id": "ZH_OG_lost", "runs": 2}],
    "recorded_at": "2026-11-02T00:00:00+00:00",
}


def _today() -> Any:
    return mock.patch.object(
        command.timezone, "localdate", return_value=datetime.date(2026, 12, 9)
    )


def test_a_whole_import_into_a_new_index_records_the_update_baseline() -> None:
    indices = aliased("zh_og")
    indices.meta["zh_og-1"] = {
        "lr_case_law_mapping": 1,
        UPDATE_META_KEY: UPDATE_STATE,
    }
    session = FakeSession([page([record(ZH_OG)], 1)])
    patches = index_with([], indices)
    with patches[0], patches[1], _today():
        run("--source", "zh_og", "--recreate-index", session=session)
    [new_index] = indices.aliases["zh_og"]
    # The mark is carried over; every record was listed and written: the
    # baseline is recorded and nothing is left to read again.
    assert indices.meta[new_index] == {
        "lr_case_law_mapping": CASE_LAW_MAPPING_VERSION,
        UPDATE_META_KEY: {
            "scraped_through": "2026-11-01",
            "baseline_completed": "2026-12-09",
            "recorded_at": mock.ANY,
        },
    }
    # A first import too.
    indices = FakeIndices(set())
    patches = index_with([], indices)
    with patches[0], patches[1], _today():
        run(
            "--source",
            "zh_og",
            session=FakeSession([page([record(ZH_OG)], 1)]),
        )
    [new_index] = indices.aliases["zh_og"]
    assert indices.meta[new_index][UPDATE_META_KEY] == {
        "baseline_completed": "2026-12-09",
        "recorded_at": mock.ANY,
    }


def test_a_rebuild_under_max_failures_keeps_the_rejected_to_read() -> None:
    indices = aliased("zh_og")
    indices.meta["zh_og-1"] = {
        "lr_case_law_mapping": 1,
        UPDATE_META_KEY: UPDATE_STATE,
    }
    rejected = {**record(ZH_OG), "id": "ZH_OG_rejected"}
    session = FakeSession([page([record(ZH_OG), rejected], 2)])
    patches = index_with([], indices, failing=("ZH_OG_rejected",))
    with patches[0], patches[1], _today():
        output, _ = run(
            "--source",
            "zh_og",
            "--recreate-index",
            "--max-failures",
            "1",
            session=session,
        )
    [new_index] = indices.aliases["zh_og"]
    # The mark is carried over, and vouches for every record but the one
    # rejected: kept for update_entscheidsuche to read by its id.
    assert update_state(FakeClient(indices), new_index).retries == {
        "ZH_OG_lost": Retry(2),
        "ZH_OG_rejected": Retry(1, "2026-07-05"),
    }
    assert indices.meta[new_index][UPDATE_META_KEY]["scraped_through"] == (
        "2026-11-01"
    )
    assert (
        "zh_og: 1 rejected record(s) kept for update_entscheidsuche to read "
        "again." in output
    )


def test_rejected_records_are_named_when_they_cannot_be_kept() -> None:
    # Review of #125: an Elasticsearch error while keeping them lost the
    # ids of the records a plain import had rejected.
    from elasticsearch import ConnectionError as ESConnectionError

    indices = aliased("zh_og")
    rejected = {**record(ZH_OG), "id": "ZH_OG_rejected"}
    session = FakeSession([page([record(ZH_OG), rejected], 2)])
    patches = index_with([], indices, failing=("ZH_OG_rejected",))
    with (
        patches[0],
        patches[1],
        _today(),
        mock.patch.object(
            command, "record_failed", side_effect=ESConnectionError("down")
        ),
    ):
        _, errors = run(
            "--source", "zh_og", "--max-failures", "1", session=session
        )
    assert "zh_og: the 1 rejected record(s) are not kept" in errors
    assert "update_entscheidsuche --source zh_og --since 2026-07-05" in errors
    assert errors.rstrip().endswith("Ids: ZH_OG_rejected")


def test_rejected_records_beyond_those_kept_hold_the_listing_back() -> None:
    indices = aliased("zh_og")
    older = {**record(ZH_OG), "id": "ZH_OG_rejected_1"}
    newer = {
        **record(ZH_OG),
        "id": "ZH_OG_rejected_2",
        "scrapedate": "2026-08-01",
    }
    session = FakeSession([page([record(ZH_OG), older, newer], 3)])
    patches = index_with([], indices, failing=("ZH_OG_rejected",))
    with (
        patches[0],
        patches[1],
        _today(),
        mock.patch.object(entscheidsuche_update, "RETRY_MAX", 1),
    ):
        output, _ = run(
            "--source", "zh_og", "--max-failures", "2", session=session
        )
    state = update_state(FakeClient(indices), "zh_og")
    assert state.retries == {"ZH_OG_rejected_1": Retry(1, "2026-07-05")}
    assert state.dropped_since == datetime.date(2026, 8, 1)
    assert "by id, and those beyond the records kept by id by their" in output


def test_a_partial_rebuild_starts_without_the_update_state() -> None:
    indices = aliased("zh_og")
    indices.meta["zh_og-1"] = {
        "lr_case_law_mapping": 1,
        UPDATE_META_KEY: UPDATE_STATE,
    }
    session = FakeSession([page([record(ZH_OG)], 1)])
    patches = index_with([], indices)
    with patches[0], patches[1]:
        run(
            "--source",
            "zh_og",
            "--recreate-index",
            "--allow-partial-recreate",
            "--from-date",
            "2010-01-01",
            session=session,
        )
    [new_index] = indices.aliases["zh_og"]
    assert indices.meta[new_index] == {
        "lr_case_law_mapping": CASE_LAW_MAPPING_VERSION
    }


def test_a_rebuild_whose_listing_ends_short_is_not_swapped_in() -> None:
    indices = aliased("zh_og")
    # entscheidsuche counts 5 records, then sends an empty page after one.
    session = FakeSession([page([record(ZH_OG)], 5)])
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed, indices)
    with (
        patches[0],
        patches[1],
        pytest.raises(CommandError, match="ended after 1 of the 5"),
    ):
        run("--source", "zh_og", "--recreate-index", session=session)
    assert indices.aliases == {"zh_og": {"zh_og-1"}}
    assert indices.deleted == [indexed[0]["_index"]]


def test_recreate_index_refuses_a_concrete_index_before_fetching() -> None:
    indices = FakeIndices({"zh_og"})
    session = FakeSession([page([record(ZH_OG)], 1)])
    patches = index_with([], indices)
    with (
        patches[0],
        patches[1],
        pytest.raises(CommandError, match="--migrate-concrete-index"),
    ):
        run("--source", "zh_og", "--recreate-index", session=session)
    assert session.urls == []
    assert indices.indexes == {"zh_og"}


def test_recreate_index_migrates_a_concrete_index_when_confirmed() -> None:
    indices = FakeIndices({"zh_og"})
    session = FakeSession([page([record(ZH_OG)], 1)])
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed, indices)
    with patches[0], patches[1]:
        output, _ = run(
            "--source",
            "zh_og",
            "--recreate-index",
            "--migrate-concrete-index",
            session=session,
        )
    new_index = indexed[0]["_index"]
    assert indices.aliases == {"zh_og": {new_index}}
    assert indices.indexes == {new_index}
    assert f"zh_og: alias now points to {new_index} (removed zh_og)." in output


def test_recreate_index_never_migrates_a_custom_concrete_index() -> None:
    indices = FakeIndices({"decisions"})
    session = FakeSession([page([record(ZH_OG)], 1)])
    patches = index_with([], indices)
    with (
        patches[0],
        patches[1],
        pytest.raises(CommandError, match="concrete index"),
    ):
        run(
            "--source",
            "zh_og",
            "--index",
            "decisions",
            "--recreate-index",
            "--migrate-concrete-index",
            session=session,
        )
    assert session.urls == []
    assert indices.indexes == {"decisions"}


def test_recreate_index_refuses_an_alias_over_foreign_indexes() -> None:
    indices = FakeIndices(
        {"zh_og_manual"}, aliases={"zh_og": {"zh_og_manual"}}
    )
    session = FakeSession([page([record(ZH_OG)], 1)])
    patches = index_with([], indices)
    with (
        patches[0],
        patches[1],
        pytest.raises(CommandError, match="zh_og_manual"),
    ):
        run(
            "--source",
            "zh_og",
            "--recreate-index",
            "--migrate-concrete-index",
            session=session,
        )
    assert session.urls == []
    assert indices.indexes == {"zh_og_manual"}


def test_recreate_index_leaves_the_index_alone_on_failure() -> None:
    indices = aliased("ti_trap")
    session = FakeSession([page([record(TI_TRAP)], 1)])
    indexed: list[dict[str, Any]] = []
    patches = index_with(indexed, indices)
    with (
        patches[0],
        patches[1],
        pytest.raises(CommandError, match="left unchanged"),
    ):
        run("--source", "ti_trap", "--recreate-index", session=session)
    assert indices.indexes == {"ti_trap-1"}
    assert indices.aliases == {"ti_trap": {"ti_trap-1"}}
    assert indices.deleted == [indexed[0]["_index"]]


def test_recreate_index_leaves_the_index_alone_when_upstream_fails() -> None:
    indices = aliased("zh_og")
    session = FakeSession([FakeResponse({"error": "boom"}, status_code=500)])
    patches = index_with([], indices)
    with patches[0], patches[1], pytest.raises(CommandError):
        run("--source", "zh_og", "--recreate-index", session=session)
    assert indices.indexes == {"zh_og-1"}
    assert indices.aliases == {"zh_og": {"zh_og-1"}}


def test_recreate_index_without_documents_leaves_the_index_alone() -> None:
    indices = aliased("zh_og")
    patches = index_with([], indices)
    with (
        patches[0],
        patches[1],
        pytest.raises(CommandError, match="nothing was imported"),
    ):
        run(
            "--source",
            "zh_og",
            "--recreate-index",
            session=FakeSession([EMPTY]),
        )
    assert indices.aliases == {"zh_og": {"zh_og-1"}}


@pytest.mark.parametrize(
    "args",
    [
        ["--source", "atf", "--all"],
        ["--source", "atf,bundesgericht", "--index", "x"],
        ["--source", "zh_og", "--index", "chambre_penale"],
        ["--source", "zh_og", "--index", "atf", "--recreate-index"],
        ["--source", "zh_og", "--migrate-concrete-index"],
        ["--from-date", "2020-01-02", "--to-date", "2020-01-01"],
        ["--source", "chambre_civile"],
        ["--recreate-index", "--query", "429 CPP"],
        ["--recreate-index", "--limit", "10"],
        ["--batch-size", "0"],
        ["--limit", "-1"],
        ["--max-failures", "-2"],
        ["--delay", "-1"],
        ["--from-date", "01.01.2020"],
    ],
)
def test_command_rejects_bad_arguments(args: list[str]) -> None:
    with pytest.raises(CommandError):
        run(*args, session=FakeSession([]))


def test_partial_recreate_needs_an_explicit_flag() -> None:
    indices = FakeIndices(set())
    session = FakeSession([page([record(ZH_OG)], 1)])
    patches = index_with([], indices)
    with patches[0], patches[1]:
        run(
            "--source",
            "zh_og",
            "--recreate-index",
            "--limit",
            "1",
            "--allow-partial-recreate",
            session=session,
        )
    assert set(indices.aliases) == {"zh_og"}


@pytest.mark.parametrize(
    ("full_text", "expected"),
    [
        # Same letters, tighter layout: the original is complete.
        ("Le recours est rejeté.\n" * 95, True),
        # A scan with a partial text layer is not.
        ("Le recours est rejeté.\n" * 40, False),
    ],
)
def test_is_complete_text(full_text: str, expected: bool) -> None:
    cut = "Le   recours   est   rejeté.   \n\n" * 100
    assert is_complete_text(full_text, cut) is expected
