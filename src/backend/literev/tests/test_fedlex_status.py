"""``manage.py fedlex_status`` over a fake Elasticsearch."""

from __future__ import annotations

import datetime as dt
import hashlib

from io import StringIO
from pathlib import Path
from typing import Any, Iterator
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError
from elasticsearch import ConnectionError as ESConnectionError

from literev.libs.statutes import use_catalogue_setting
from lr_fedlex import (
    CATALOGUE,
    FedlexAct,
    catalogue_json,
    default_catalogue,
    use_catalogue_file,
)

COMMAND = "literev.management.commands.fedlex_status"
#: The catalogue the tests run with: the packaged one.
ACTS = default_catalogue().acts
TODAY = dt.date.today()
SOON = (TODAY + dt.timedelta(days=19)).isoformat()
PAST = (TODAY - dt.timedelta(days=1)).isoformat()


class FakeIndices:
    def __init__(
        self, exists: bool, unpublished: dict[str, dict[str, str]]
    ) -> None:
        self.present = exists
        self.unpublished = unpublished

    def exists_alias(self, *, name: str) -> bool:
        return self.present

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {f"{name}-1": {"aliases": {name: {}}}}

    def exists(self, *, index: str) -> bool:
        return self.present

    def get_mapping(self, *, index: str) -> dict[str, Any]:
        meta: dict[str, Any] = {"lr_fedlex_mapping": 3}
        if self.unpublished:
            meta["lr_fedlex_unpublished"] = self.unpublished
        return {f"{index}-1": {"mappings": {"_meta": meta}}}


class FakeElasticsearch:
    """The versions of ``keys`` behind the alias; ``unpublished`` is the
    record of pairs not published on Fedlex in the index's mapping."""

    def __init__(
        self,
        keys: list[dict[str, Any]],
        exists: bool = True,
        unpublished: dict[str, dict[str, str]] | None = None,
    ) -> None:
        self.indices = FakeIndices(exists, unpublished or {})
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


def _key(
    sr: str,
    lang: str,
    valid_until: str | None,
    version_articles: int | None = None,
) -> dict[str, Any]:
    return {
        "sr": sr,
        "lang": lang,
        "version_date": "2025-01-01",
        "valid_until": valid_until,
        "version_articles": version_articles,
    }


def _run(es: FakeElasticsearch, *args: str) -> str:
    out = StringIO()
    with mock.patch(f"{COMMAND}.elasticsearch_client", return_value=es):
        call_command("fedlex_status", *args, stdout=out)
    return out.getvalue()


def _all_current(lang: str = "fr") -> list[dict[str, Any]]:
    return [_key(act.sr, lang, None) for act in ACTS]


def test_everything_current() -> None:
    es = FakeElasticsearch(_all_current())
    out = _run(es, "--languages", "fr")
    assert es.searched == ["fedlex_articles"]
    assert (
        f"Statute index 'fedlex_articles': {len(ACTS)} current, "
        "0 expiring, 0 expired, 0 incomplete, 0 missing, 0 not published, "
        "0 obsolete."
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
    first = ACTS[0]
    assert (
        f"{first.abbreviation('fr')} (SR {first.sr}) fr: version 2025-01-01, "
        f"valid until {SOON}, 10 articles: expiring"
    ) in out
    # Outside the window it is current.
    out = _run(FakeElasticsearch(keys), "--languages", "fr", "--days", "10")
    assert "1 expiring" not in out
    assert f"{len(ACTS)} current" in out


def test_missing_acts_and_languages_fail() -> None:
    keys = _all_current()[1:]
    with pytest.raises(CommandError) as raised:
        _run(FakeElasticsearch(keys), "--languages", "fr,de")
    message = str(raised.value)
    assert (
        f"{len(ACTS) + 1} act version(s) expired, incomplete, missing or "
        "obsolete"
    ) in message
    assert f"(SR {ACTS[0].sr}) fr: not indexed" in message


def test_incomplete_versions_fail() -> None:
    keys = _all_current()
    # 10 documents of a version of 12 articles: an interrupted import.
    keys[0] = _key(keys[0]["sr"], "fr", None, version_articles=12)
    # Every article present.
    keys[1] = _key(keys[1]["sr"], "fr", None, version_articles=10)
    with pytest.raises(CommandError) as raised:
        _run(FakeElasticsearch(keys), "--languages", "fr")
    message = str(raised.value)
    assert message.startswith("1 act version(s) expired, incomplete")
    assert f"(SR {ACTS[0].sr}) fr: version 2025-01-01" in message
    assert "10 articles: incomplete" in message


def test_acts_that_left_the_catalogue_fail() -> None:
    # A treaty number: the generated catalogue never lists one.
    keys = [*_all_current(), _key("0.999.1", "fr", None)]
    out = StringIO()
    with (
        mock.patch(
            f"{COMMAND}.elasticsearch_client",
            return_value=FakeElasticsearch(keys),
        ),
        pytest.raises(
            CommandError, match="1 indexed act\\(s\\) not in the catalogue"
        ),
    ):
        call_command("fedlex_status", "--languages", "fr", stdout=out)
    assert "0 missing, 0 not published, 1 obsolete." in out.getvalue()


def test_problems_listed_in_the_error_are_capped() -> None:
    with pytest.raises(CommandError) as raised:
        _run(FakeElasticsearch([]), "--languages", "fr,de")
    message = str(raised.value)
    assert f"... and {2 * len(ACTS) - 50} more" in message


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


LAMAL = FedlexAct(
    sr="832.10",
    eli="eli/cc/1995/1328_1328_1328",
    abbreviations=(("fr", "LAMal"), ("de", "KVG")),
    titles=(("fr", "Loi fédérale sur l'assurance-maladie"),),
    kind="act",
)


@pytest.fixture
def catalogue_path(tmp_path: Path) -> Iterator[Path]:
    """A catalogue file the command reads; the setting's one afterwards."""
    path = tmp_path / "catalogue_acts.json"
    use_catalogue_file(path)
    yield path
    use_catalogue_setting()


def test_the_packaged_catalogue_is_reported(catalogue_path: Path) -> None:
    out = _run(FakeElasticsearch(_all_current()), "--languages", "fr")
    assert (
        f"Catalogue: the packaged one (0 acts in force beside "
        f"{len(CATALOGUE)} curated acts; SHA-256 "
    ) in out
    assert f"{catalogue_path} is not built yet" in out


def test_the_catalogue_file_in_use_is_reported(catalogue_path: Path) -> None:
    text = catalogue_json([LAMAL], on=dt.date(2026, 12, 8))
    catalogue_path.write_text(text, encoding="utf-8")
    keys = [*_all_current(), _key("832.10", "fr", None)]
    out = _run(FakeElasticsearch(keys), "--languages", "fr")
    sha = hashlib.sha256(text.encode()).hexdigest()
    assert f"Catalogue {catalogue_path} (written " in out
    assert (
        f"1 acts in force on 2026-12-08 beside {len(CATALOGUE)} curated "
        f"acts; SHA-256 {sha}."
    ) in out
    # The generated act is checked like the curated ones.
    assert f"{len(CATALOGUE) + 1} current" in out


ORDINANCE = FedlexAct(
    sr="172.010.1",
    eli="eli/cc/1999/1",
    abbreviations=(),
    titles=(("fr", "Ordonnance"),),
    kind="ordinance",
)


def test_acts_fedlex_does_not_publish_are_not_missing(
    catalogue_path: Path,
) -> None:
    text = catalogue_json([ORDINANCE, LAMAL], on=dt.date(2026, 12, 8))
    catalogue_path.write_text(text, encoding="utf-8")
    # The last import found the ordinance without an Akoma Ntoso version.
    es = FakeElasticsearch(
        _all_current(),
        unpublished={"172.010.1": {"fr": "2006-01-01", "de": "2006-01-01"}},
    )
    with pytest.raises(CommandError) as raised:
        _run(es, "--languages", "fr", "-v", "2")
    # LAMal, not indexed and not recorded, is missing; the ordinance is not.
    message = str(raised.value)
    assert message.startswith("1 act version(s) expired, incomplete")
    assert "LAMal (SR 832.10) fr: not indexed" in message
    assert "172.010.1" not in message

    out = _run(
        FakeElasticsearch(
            [*_all_current(), _key("832.10", "fr", None)],
            unpublished={"172.010.1": {"fr": "2006-01-01"}},
        ),
        "--languages",
        "fr",
        "-v",
        "2",
    )
    assert (
        "SR 172.010.1 fr: not published (no Akoma Ntoso version on Fedlex; "
        "latest version 2006-01-01)"
    ) in out
    assert (
        f"{len(CATALOGUE) + 1} current, 0 expiring, 0 expired, 0 incomplete, "
        "0 missing, 1 not published, 0 obsolete."
    ) in out


def test_an_unusable_catalogue_file_fails(catalogue_path: Path) -> None:
    catalogue_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(CommandError) as raised:
        _run(FakeElasticsearch(_all_current()), "--languages", "fr")
    message = str(raised.value)
    assert message.startswith(f"catalogue file {catalogue_path} is unusable")
    assert "run `manage.py build_fedlex_catalogue`" in message
