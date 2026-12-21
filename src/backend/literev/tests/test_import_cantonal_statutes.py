"""``manage.py import_cantonal_statutes`` with patched HTTP and a fake
Elasticsearch.

The command runs the real ``lr_fedlex.cantonal_sources`` over a fake
``requests`` session serving answers saved from LexWork (trimmed, the
fixtures of ``libs/lr-fedlex/tests``: Bern's listing and its act 161.1 in
German and French), and writes to the fake cluster of
``test_import_silgeneve``.
"""

from __future__ import annotations

import copy
import json

from collections.abc import Iterator
from io import StringIO
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError

from literev.libs import statutes as statutes_lib
from literev.management.commands.import_cantonal_statutes import (
    resolve_cantons,
    resolve_removed,
)
from literev.tests.test_import_silgeneve import FakeElasticsearch, FakeIndex
from lr_fedlex import (
    CANTONAL_SOURCES,
    MAPPING_VERSION,
    cantonal_sources,
    index_mapping,
)

COMMAND = "literev.management.commands.import_cantonal_statutes"
ALIAS = "cantonal_articles"
FIXTURES = (
    Path(__file__).resolve().parents[4] / "libs/lr-fedlex/tests/fixtures"
)
BE = "https://www.belex.sites.be.ch/api/de/texts_of_law/"
INDEX_URL = f"{BE}lightweight_index?show_abrogated=false"


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / f"lexwork_{name}.json").read_text("utf-8"))


class FakeResponse:
    def __init__(self, status_code: int, body: Any = None) -> None:
        self.status_code = status_code
        self.body = body

    def json(self) -> Any:
        return self.body


class FakeSession:
    """Bern's LexWork: its listing and act 161.1; anything else is 404."""

    def __init__(self, answers: dict[str, Any] | None = None) -> None:
        self.answers = (
            answers
            if answers is not None
            else {
                INDEX_URL: _fixture("be_index"),
                f"{BE}161.1/show_as_json": _fixture("be_161_1"),
            }
        )
        self.requests: list[str] = []
        self.user_agents: set[str] = set()

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append(url)
        self.user_agents.add(kwargs["headers"]["User-Agent"])
        if url in self.answers:
            return FakeResponse(200, copy.deepcopy(self.answers[url]))
        return FakeResponse(404)


def _served(es: FakeElasticsearch, docs: list[dict[str, Any]]) -> None:
    mappings = copy.deepcopy(index_mapping()["mappings"])
    mappings["_meta"]["lr_fedlex_mapping"] = MAPPING_VERSION
    es.store[f"{ALIAS}-1"] = FakeIndex(
        mappings,
        {f"{d['sr']}:{d['lang']}:{d['article']}": d for d in docs},
    )
    es.aliases[ALIAS] = {f"{ALIAS}-1"}


def _documents(es: FakeElasticsearch) -> dict[str, dict[str, Any]]:
    (index,) = es.resolve(ALIAS)
    return es.store[index].docs


def _doc(sr: str, article: str, lang: str = "de") -> dict[str, Any]:
    return {
        "sr": sr,
        "lang": lang,
        "article": article,
        "version_date": "2000-01-01",
        "valid_until": "",
        "version_articles": 1,
        "text": f"old {article}",
    }


@pytest.fixture(autouse=True)
def coverage_refresh() -> Iterator[mock.Mock]:
    with mock.patch(f"{COMMAND}.refresh_cantonal_statute_coverage") as refresh:
        yield refresh


def _run(
    es: FakeElasticsearch | None,
    *args: str,
    session: FakeSession | None = None,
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

    answers = session or FakeSession()
    out, err = StringIO(), StringIO()
    with (
        mock.patch(
            f"{COMMAND}.cantonal_sources",
            lambda delay: cantonal_sources(
                session=answers,  # type: ignore[arg-type]
                delay=delay,
                backoff=0,
                sleep=lambda _: None,
            ),
        ),
        mock.patch(f"{COMMAND}.elasticsearch_client", return_value=es),
        mock.patch.object(statutes_lib, "bulk", fake_bulk),
    ):
        call_command("import_cantonal_statutes", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue(), answers


def test_cantons_and_removed_acts_are_resolved() -> None:
    assert resolve_cantons([]) == sorted(CANTONAL_SOURCES)
    assert resolve_cantons(["be", "VD", "BE"]) == ["BE", "VD"]
    with pytest.raises(CommandError, match="GE, XX"):
        resolve_cantons(["GE", "XX"])
    assert resolve_removed(["be 161.1"]) == ["BE 161.1"]
    with pytest.raises(CommandError, match=r"161\.1"):
        resolve_removed(["161.1"])


def test_dry_run_parses_without_touching_elasticsearch() -> None:
    out, _, answers = _run(
        None, "--cantons", "BE", "--acts", "161.1", "--dry-run"
    )
    assert "BE: 5 acts in force, 4 with a text, 1 asked" in out
    assert "BE 161.1 GSOG: 12 articles (de, fr), version 2026-05-01" in out
    assert "1 repealed" in out
    assert "Dry run: nothing written." in out
    assert answers.requests == [INDEX_URL, f"{BE}161.1/show_as_json"]
    # A User-Agent naming the application, nobody's address.
    (agent,) = answers.user_agents
    assert agent.startswith("literev-statutes/") and "@" not in agent


def test_a_canton_s_acts_in_force_are_imported_and_repealed_ones_removed(
    coverage_refresh: mock.Mock,
) -> None:
    es = FakeElasticsearch()
    # 999.9 is no longer listed in force: it is removed. Another canton's
    # act stays.
    _served(es, [_doc("BE 999.9", "1"), _doc("AG 621.111", "1")])
    with pytest.raises(CommandError, match=r"3 acts failed: BE 101\.1"):
        _run(es, "--cantons", "BE")
    documents = _documents(es)
    article = documents["BE 161.1:fr:2"]
    assert article["act_abbr"] == "LOJM"
    assert article["url"] == (
        "https://www.belex.sites.be.ch/app/fr/texts_of_law/161.1"
    )
    assert documents["BE 161.1:de:2"]["act_abbr"] == "GSOG"
    assert "BE 161.1:de:42" not in documents  # repealed
    assert "BE 999.9:de:1" not in documents
    assert "AG 621.111:de:1" in documents
    coverage_refresh.assert_called_once_with(es)


def test_the_first_import_creates_the_index_and_serves_it() -> None:
    es = FakeElasticsearch()
    out, _, _ = _run(es, "--cantons", "BE", "--acts", "161.1")
    (index,) = es.aliases[ALIAS]
    assert index.startswith(f"{ALIAS}-")
    assert {doc["sr"] for doc in _documents(es).values()} == {"BE 161.1"}
    assert "Imported 1 acts, 12 articles" in out
    assert "1 acts without a text (PDF only on LexWork)" in out


def test_an_unread_listing_fails_the_canton_and_removes_nothing() -> None:
    es = FakeElasticsearch()
    _served(es, [_doc("BE 999.9", "1")])
    with pytest.raises(CommandError, match="BE: list of acts not read"):
        _run(es, "--cantons", "BE", session=FakeSession({}))
    assert "BE 999.9:de:1" in _documents(es)


def test_remove_deletes_an_act() -> None:
    es = FakeElasticsearch()
    _served(es, [_doc("BE 161.1", "1"), _doc("BE 155.21", "1")])
    out, _, answers = _run(es, "--remove", "BE 161.1")
    assert set(_documents(es)) == {"BE 155.21:de:1"}
    assert "Removed 1 articles of BE 161.1." in out
    assert answers.requests == []


@pytest.mark.parametrize(
    "args",
    [
        ("--acts", "161.1"),
        ("--cantons", "BE,FR", "--acts", "161.1"),
        ("--recreate", "--cantons", "BE"),
        ("--remove", "BE 161.1", "--dry-run"),
        ("--delay", "-1"),
        ("--cantons", "GE"),
    ],
)
def test_conflicting_options_are_refused(args: tuple[str, ...]) -> None:
    with pytest.raises(CommandError):
        _run(None, *args)


def test_an_index_of_another_mapping_is_refused() -> None:
    es = FakeElasticsearch()
    _served(es, [])
    es.store[f"{ALIAS}-1"].mappings["_meta"]["lr_fedlex_mapping"] = (
        MAPPING_VERSION - 1
    )
    with pytest.raises(CommandError, match="--recreate"):
        _run(es, "--cantons", "BE", "--acts", "161.1")
