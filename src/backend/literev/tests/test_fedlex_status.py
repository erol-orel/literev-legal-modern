"""``manage.py fedlex_status`` over a fake Elasticsearch."""

from __future__ import annotations

import datetime as dt

from io import StringIO
from typing import Any
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError
from elasticsearch import ConnectionError as ESConnectionError

from lr_fedlex import CATALOGUE

COMMAND = "literev.management.commands.fedlex_status"
TODAY = dt.date.today()
SOON = (TODAY + dt.timedelta(days=19)).isoformat()
PAST = (TODAY - dt.timedelta(days=1)).isoformat()


class FakeIndices:
    def __init__(self, exists: bool) -> None:
        self.present = exists

    def exists_alias(self, *, name: str) -> bool:
        return self.present

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {f"{name}-1": {"aliases": {name: {}}}}

    def exists(self, *, index: str) -> bool:
        return self.present


class FakeElasticsearch:
    def __init__(
        self, keys: list[dict[str, Any]], exists: bool = True
    ) -> None:
        self.indices = FakeIndices(exists)
        self.keys = keys
        self.searched: list[str] = []

    def search(self, *, index: str, **kw: Any) -> dict[str, Any]:
        self.searched.append(index)
        return {
            "aggregations": {
                "versions": {
                    "buckets": [
                        {"key": key, "doc_count": 10} for key in self.keys
                    ]
                }
            }
        }


def _key(sr: str, lang: str, valid_until: str | None) -> dict[str, Any]:
    return {
        "sr": sr,
        "lang": lang,
        "version_date": "2025-01-01",
        "valid_until": valid_until,
    }


def _run(es: FakeElasticsearch, *args: str) -> str:
    out = StringIO()
    with mock.patch(f"{COMMAND}.elasticsearch_client", return_value=es):
        call_command("fedlex_status", *args, stdout=out)
    return out.getvalue()


def _all_current(lang: str = "fr") -> list[dict[str, Any]]:
    return [_key(act.sr, lang, None) for act in CATALOGUE]


def test_everything_current() -> None:
    es = FakeElasticsearch(_all_current())
    out = _run(es, "--languages", "fr")
    assert es.searched == ["fedlex_articles"]
    assert (
        f"Statute index 'fedlex_articles': {len(CATALOGUE)} current, "
        "0 expiring, 0 expired, 0 missing."
    ) in out


def test_expiring_versions_warn_and_expired_ones_fail() -> None:
    keys = _all_current()
    keys[0] = _key(keys[0]["sr"], "fr", SOON)
    keys[1] = _key(keys[1]["sr"], "fr", PAST)
    es = FakeElasticsearch(keys)
    with pytest.raises(CommandError, match="1 act version\\(s\\) expired"):
        _run(es, "--languages", "fr")


def test_expiring_versions_alone_do_not_fail() -> None:
    keys = _all_current()
    keys[0] = _key(keys[0]["sr"], "fr", SOON)
    out = _run(FakeElasticsearch(keys), "--languages", "fr")
    first = CATALOGUE[0]
    assert (
        f"{first.abbreviation('fr')} (SR {first.sr}) fr: version 2025-01-01, "
        f"valid until {SOON}, 10 articles: expiring"
    ) in out
    # Outside the window it is current.
    out = _run(FakeElasticsearch(keys), "--languages", "fr", "--days", "10")
    assert "1 expiring" not in out
    assert f"{len(CATALOGUE)} current" in out


def test_missing_acts_and_languages_fail() -> None:
    keys = _all_current()[1:]
    with pytest.raises(CommandError) as raised:
        _run(FakeElasticsearch(keys), "--languages", "fr,de")
    message = str(raised.value)
    assert f"{len(CATALOGUE) + 1} act version(s) expired or missing" in message
    assert f"(SR {CATALOGUE[0].sr}) fr: not indexed" in message


def test_missing_index() -> None:
    with pytest.raises(
        CommandError, match="does not exist; run import_fedlex"
    ):
        _run(FakeElasticsearch([], exists=False))


def test_unreachable_cluster() -> None:
    es = FakeElasticsearch([])
    with (
        mock.patch.object(es, "search", side_effect=ESConnectionError("down")),
        pytest.raises(CommandError, match="failed"),
    ):
        _run(es)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("--languages", "en"), "--languages must list some of"),
        (("--days", "-1"), "--days must be zero or positive"),
    ],
)
def test_invalid_arguments(args: tuple[str, ...], message: str) -> None:
    with pytest.raises(CommandError, match=message):
        _run(FakeElasticsearch([]), *args)
