"""``manage.py import_silgeneve`` with patched HTTP and a fake Elasticsearch.

The command runs the real ``lr_fedlex.SilgeneveClient`` over a fake
``requests`` session serving pages saved from silgeneve.ch (trimmed, the
fixtures of ``libs/lr-fedlex/tests``), so download, parsing, document
building and the writes are exercised without network. The fake cluster
keeps indexes, aliases and documents, and answers the queries the command
and ``lr_fedlex.indexed_versions`` send.
"""

from __future__ import annotations

import copy

from collections.abc import Iterator
from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError

from literev.libs import statutes as statutes_lib
from literev.management.commands.import_silgeneve import resolve_numbers
from lr_fedlex import (
    MAPPING_VERSION,
    SILGENEVE_TABLE_URL,
    GenevaCatalogue,
    SilgeneveClient,
    geneva_catalogue,
    index_mapping,
    rsge_url,
)

COMMAND = "literev.management.commands.import_silgeneve"
ALIAS = "rsge_articles"
FIXTURES = (
    Path(__file__).resolve().parents[4] / "libs/lr-fedlex/tests/fixtures"
)
PAGES = {
    "E 4 10": "silgeneve_lacp_html.txt",
    "E 5 10": "silgeneve_lpa_html.txt",
    "A 2 40": "silgeneve_lrec_html.txt",
    "A 1 01": "silgeneve_acu_html.txt",
}
VERSION_KEY = (
    "sr",
    "lang",
    "version_date",
    "valid_until",
    "version_articles",
    "act_entry",
)


@dataclass
class FakeResponse:
    status_code: int
    content: bytes = b""


class FakeSession:
    """silgeneve.ch serving the fixture pages; any other page is 404."""

    def __init__(
        self, numbers: tuple[str, ...] = tuple(PAGES), table: bytes = b""
    ) -> None:
        self.pages = {
            rsge_url(number): (FIXTURES / PAGES[number]).read_bytes()
            for number in numbers
        }
        if table:
            self.pages[SILGENEVE_TABLE_URL] = table
        self.requests: list[str] = []
        self.user_agents: set[str] = set()

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append(url)
        self.user_agents.add(kwargs["headers"]["User-Agent"])
        if url in self.pages:
            return FakeResponse(200, self.pages[url])
        return FakeResponse(404)


def _matches(
    query: dict[str, Any], doc_id: str, source: dict[str, Any]
) -> bool:
    if "terms" in query:
        ((name, values),) = query["terms"].items()
        return source.get(name) in values
    clauses = query["bool"]
    for clause in clauses.get("filter", []):
        ((name, value),) = clause["term"].items()
        if source.get(name) != value:
            return False
    for clause in clauses.get("must_not", []):
        if doc_id in clause["ids"]["values"]:
            return False
    return True


@dataclass
class FakeIndex:
    mappings: dict[str, Any]
    docs: dict[str, dict[str, Any]] = field(default_factory=dict)


class FakeIndices:
    def __init__(self, cluster: FakeElasticsearch) -> None:
        self.cluster = cluster

    def exists_alias(self, *, name: str) -> bool:
        return name in self.cluster.aliases

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {index: {} for index in self.cluster.aliases[name]}

    def exists(self, *, index: str) -> bool:
        return index in self.cluster.store

    def create(
        self, *, index: str, settings: Any, mappings: dict[str, Any]
    ) -> None:
        self.cluster.store[index] = FakeIndex(copy.deepcopy(mappings))

    def delete(self, *, index: str) -> None:
        del self.cluster.store[index]
        for names in self.cluster.aliases.values():
            names.discard(index)

    def get_mapping(self, *, index: str) -> dict[str, Any]:
        return {
            name: {"mappings": self.cluster.store[name].mappings}
            for name in self.cluster.resolve(index)
        }

    def update_aliases(self, *, actions: list[dict[str, Any]]) -> None:
        for action in actions:
            ((kind, spec),) = action.items()
            if kind == "remove_index":
                self.delete(index=spec["index"])
            else:
                self.cluster.aliases.setdefault(spec["alias"], set()).add(
                    spec["index"]
                )

    def refresh(self, *, index: str) -> None:
        self.cluster.resolve(index)


class FakeElasticsearch:
    def __init__(self) -> None:
        self.store: dict[str, FakeIndex] = {}
        self.aliases: dict[str, set[str]] = {}
        self.indices = FakeIndices(self)

    def resolve(self, name: str) -> list[str]:
        if name in self.aliases:
            return sorted(self.aliases[name])
        assert name in self.store, name
        return [name]

    def add_index(
        self, name: str, docs: list[dict[str, Any]], *, version: int = 0
    ) -> None:
        mappings = copy.deepcopy(index_mapping()["mappings"])
        mappings["_meta"]["lr_fedlex_mapping"] = version or MAPPING_VERSION
        self.store[name] = FakeIndex(
            mappings,
            {f"{d['sr']}:{d['lang']}:{d['article']}": d for d in docs},
        )
        self.aliases.setdefault(ALIAS, set()).add(name)

    def documents(self) -> dict[str, dict[str, Any]]:
        (index,) = self.resolve(ALIAS)
        return self.store[index].docs

    def _hits(
        self, index: str, query: dict[str, Any]
    ) -> list[tuple[str, Any]]:
        return [
            (doc_id, source)
            for name in self.resolve(index)
            for doc_id, source in self.store[name].docs.items()
            if _matches(query, doc_id, source)
        ]

    def search(
        self, *, index: str, query: dict[str, Any] | None = None, **kw: Any
    ) -> dict[str, Any]:
        if "aggs" in kw:
            counts: dict[tuple[Any, ...], int] = {}
            for name in self.resolve(index):
                for source in self.store[name].docs.values():
                    key = tuple(source.get(f) or None for f in VERSION_KEY)
                    counts[key] = counts.get(key, 0) + 1
            buckets = [
                {
                    "key": dict(zip(VERSION_KEY, key, strict=True)),
                    "doc_count": n,
                }
                for key, n in sorted(counts.items(), key=str)
            ]
            return {"aggregations": {"versions": {"buckets": buckets}}}
        assert query is not None
        hits = sorted(
            self._hits(index, query),
            key=lambda hit: hit[1].get("version_date", ""),
            reverse=True,
        )
        return {
            "hits": {
                "total": {"value": len(hits)},
                "hits": [{"_id": i, "_source": s} for i, s in hits[:1]],
            }
        }

    def count(self, *, index: str, query: dict[str, Any]) -> dict[str, int]:
        return {"count": len(self._hits(index, query))}

    def delete_by_query(
        self, *, index: str, query: dict[str, Any], **kw: Any
    ) -> dict[str, int]:
        hits = self._hits(index, query)
        for name in self.resolve(index):
            for doc_id, _ in hits:
                self.store[name].docs.pop(doc_id, None)
        return {"deleted": len(hits)}


def _doc(sr: str, article: str, version: str = "2000-01-01") -> dict[str, Any]:
    return {
        "sr": sr,
        "lang": "fr",
        "article": article,
        "version_date": version,
        "valid_until": "",
        "text": f"old {article}",
    }


@pytest.fixture(autouse=True)
def coverage_refresh() -> Iterator[mock.Mock]:
    with mock.patch(f"{COMMAND}.refresh_geneva_statute_coverage") as refresh:
        yield refresh


def _run(
    es: FakeElasticsearch | None,
    *args: str,
    session: FakeSession | None = None,
    catalogue: GenevaCatalogue | None = None,
) -> tuple[str, str, FakeSession]:
    def fake_bulk(
        client: FakeElasticsearch, actions: Any, **kwargs: Any
    ) -> tuple[int, list[Any]]:
        written = 0
        for action in actions:
            (name,) = client.resolve(action["_index"])
            client.store[name].docs[action["_id"]] = action["_source"]
            written += 1
        return written, []

    pages = session or FakeSession()
    out, err = StringIO(), StringIO()
    with (
        mock.patch(
            f"{COMMAND}.SilgeneveClient",
            lambda delay: SilgeneveClient(
                session=pages,  # type: ignore[arg-type]
                delay=delay,
                sleep=lambda _: None,
            ),
        ),
        mock.patch(f"{COMMAND}.elasticsearch_client", return_value=es),
        mock.patch(
            f"{COMMAND}.geneva_catalogue",
            return_value=catalogue or geneva_catalogue(),
        ),
        mock.patch.object(statutes_lib, "bulk", fake_bulk),
    ):
        call_command("import_silgeneve", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue(), pages


def _small_catalogue() -> GenevaCatalogue:
    full = geneva_catalogue()
    return GenevaCatalogue(
        act for act in full if act.number in ("E 4 10", "E 5 10")
    )


def test_resolve_numbers_reads_numbers_and_abbreviations() -> None:
    catalogue = geneva_catalogue()
    assert resolve_numbers(
        ["LaCP", "E 5 10", "LPA/GE", "rsGE E 4 10", "F 3 20"], catalogue
    ) == ["E 4 10", "E 5 10", "F 3 20"]
    with pytest.raises(CommandError, match="LPA/VD, XYZ"):
        resolve_numbers(["LPA/VD", "XYZ"], catalogue)


def test_dry_run_parses_without_touching_elasticsearch() -> None:
    out, _, pages = _run(None, "--acts", "LaCP,E 5 10", "--dry-run")
    assert "rsGE E 4 10 LaCP:" in out
    assert "rsGE E 5 10 LPA:" in out
    assert "Dry run: nothing written." in out
    assert pages.requests == [rsge_url("E 4 10"), rsge_url("E 5 10")]
    # A User-Agent naming the application, nobody's address.
    (agent,) = pages.user_agents
    assert agent.startswith("literev-silgeneve/") and "@" not in agent


def test_first_import_creates_the_index_and_serves_it(
    coverage_refresh: mock.Mock,
) -> None:
    es = FakeElasticsearch()
    out, _, _ = _run(es, "--acts", "LaCP,LREC")

    (index,) = es.aliases[ALIAS]
    assert index.startswith(f"{ALIAS}-")
    documents = es.documents()
    article = documents["E 4 10:fr:10a"]
    assert article["act_abbr"] == "LaCP"
    assert article["url"] == "https://silgeneve.ch/legis/data/rsg_e4_10.htm"
    assert "canton" not in article
    # Repealed articles (art. 19 LaCP, art. 5 LREC) are left out.
    assert "E 4 10:fr:19" not in documents
    assert "A 2 40:fr:5" not in documents
    assert {doc["sr"] for doc in documents.values()} == {"E 4 10", "A 2 40"}
    assert "Imported 2/2 acts" in out
    coverage_refresh.assert_called_once_with(es)


def test_an_import_updates_in_place_and_reports_failures() -> None:
    es = FakeElasticsearch()
    es.add_index(f"{ALIAS}-1", [_doc("E 5 10", "62"), _doc("E 5 10", "999")])
    with pytest.raises(CommandError, match="1 acts failed: E 4 10: "):
        _run(
            es,
            "--acts",
            "LPA,LaCP",
            session=FakeSession(("E 5 10",)),
        )
    documents = es.documents()
    assert documents["E 5 10:fr:62"]["heading"] == "Délai de recours"
    # An article no longer in the act is deleted.
    assert "E 5 10:fr:999" not in documents


def test_an_act_without_articles_is_skipped_not_failed() -> None:
    es = FakeElasticsearch()
    out, err, _ = _run(
        es,
        "--acts",
        "E 5 10,A 1 01",
        session=FakeSession(("E 5 10", "A 1 01")),
    )
    assert "rsGE A 1 01: no article (skipped)" in out
    assert "Imported 1/2 acts" in out
    assert "1 acts without articles skipped: A 1 01." in out
    assert not err


def test_many_acts_without_articles_fail_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The parser no longer reading silgeneve's pages looks like that.
    monkeypatch.setattr(f"{COMMAND}.MAX_SKIPPED_SHARE", 0.4)
    monkeypatch.setattr(f"{COMMAND}.SKIPPED_SHARE_MIN_ACTS", 2)
    with pytest.raises(CommandError, match="1 of 2 acts without articles"):
        _run(
            FakeElasticsearch(),
            "--acts",
            "E 5 10,A 1 01",
            session=FakeSession(("E 5 10", "A 1 01")),
        )


def test_an_older_page_is_refused() -> None:
    es = FakeElasticsearch()
    es.add_index(f"{ALIAS}-1", [_doc("E 5 10", "62", version="2099-01-01")])
    with pytest.raises(CommandError, match="E 5 10: the published version"):
        _run(es, "--acts", "E 5 10")
    assert es.documents()["E 5 10:fr:62"]["text"] == "old 62"


def test_default_run_covers_the_catalogue_and_the_acts_indexed() -> None:
    es = FakeElasticsearch()
    es.add_index(f"{ALIAS}-1", [_doc("A 2 40", "1")])
    _, err, pages = _run(es, catalogue=_small_catalogue())
    # No table: the catalogue and the acts indexed still are.
    assert "rsGE table not read" in err
    assert pages.requests == [
        SILGENEVE_TABLE_URL,
        rsge_url("E 4 10"),
        rsge_url("E 5 10"),
        rsge_url("A 2 40"),
    ]


def test_default_run_covers_every_act_of_the_rsge_table() -> None:
    # The LTPH (E 3 10), in no catalogue, was missing from the index; an
    # accession law's page (e4_55p0) has no rsGE number and is left out.
    table = b"".join(
        b'<tr><td><a href="htm/rsg_%s.htm">x</a></td><td>%s</td></tr>'
        % (slug, title)
        for slug, title in (
            (b"e5_10", b"Loi sur la proc\xe9dure administrative (LPA)"),
            (b"a2_40", b"Loi sur la responsabilit\xe9 (LREC)"),
            (b"e4_55p0", b"Loi autorisant (L-CLDPA)"),
        )
    )
    es = FakeElasticsearch()
    out, _, pages = _run(
        es, session=FakeSession(table=table), catalogue=_small_catalogue()
    )
    assert "rsGE table: 2 acts" in out
    assert pages.requests == [
        SILGENEVE_TABLE_URL,
        rsge_url("E 4 10"),
        rsge_url("E 5 10"),
        rsge_url("A 2 40"),
    ]
    assert {doc["sr"] for doc in es.documents().values()} == {
        "E 4 10",
        "E 5 10",
        "A 2 40",
    }


def test_recreate_swaps_only_when_every_act_imported() -> None:
    es = FakeElasticsearch()
    es.add_index(f"{ALIAS}-1", [_doc("A 2 40", "1")])
    with pytest.raises(CommandError, match="A 2 40"):
        _run(
            es,
            "--recreate",
            session=FakeSession(("E 4 10", "E 5 10")),
            catalogue=_small_catalogue(),
        )
    # The previous index is still served, the rebuild is gone.
    assert es.aliases[ALIAS] == {f"{ALIAS}-1"}
    assert set(es.store) == {f"{ALIAS}-1"}

    _run(es, "--recreate", catalogue=_small_catalogue())
    (index,) = es.aliases[ALIAS]
    assert index != f"{ALIAS}-1" and set(es.store) == {index}
    assert {doc["sr"] for doc in es.documents().values()} == {
        "E 4 10",
        "E 5 10",
        "A 2 40",
    }


def test_remove_deletes_an_act() -> None:
    es = FakeElasticsearch()
    es.add_index(f"{ALIAS}-1", [_doc("E 5 10", "62"), _doc("A 2 40", "1")])
    out, _, pages = _run(es, "--remove", "LPA")
    assert set(es.documents()) == {"A 2 40:fr:1"}
    assert "Removed 1 articles of E 5 10." in out
    assert pages.requests == []


@pytest.mark.parametrize(
    "args",
    [
        ("--recreate", "--acts", "LaCP"),
        ("--remove", "LPA", "--acts", "LaCP"),
        ("--remove", "LPA", "--dry-run"),
        ("--delay", "-1"),
    ],
)
def test_conflicting_options_are_refused(args: tuple[str, ...]) -> None:
    with pytest.raises(CommandError):
        _run(None, *args)


def test_an_index_of_another_mapping_is_refused() -> None:
    es = FakeElasticsearch()
    es.add_index(f"{ALIAS}-1", [], version=MAPPING_VERSION - 1)
    with pytest.raises(CommandError, match="--recreate"):
        _run(es, "--acts", "LPA")
