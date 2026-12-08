"""``manage.py build_fedlex_catalogue`` over a fake Fedlex, and the
``FEDLEX_CATALOGUE_PATH`` setting the app's statute catalogue reads."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import stat

from io import StringIO
from pathlib import Path
from typing import Iterator
from unittest import mock

import pytest

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from config.settings import base
from literev.libs.statutes import use_catalogue_setting
from lr_fedlex import (
    CATALOGUE,
    FedlexError,
    acts_from_rows,
    catalogue_json,
    catalogue_source,
    find_act,
    load_catalogue,
    use_catalogue_file,
)

COMMAND = "literev.management.commands.build_fedlex_catalogue"
ON = "2026-12-08"
ELI = "https://fedlex.data.admin.ch/eli/cc/"


def _rows(sr: str, eli: str, titles: dict[str, str]) -> list[dict[str, str]]:
    return [
        {
            "act": f"{ELI}{eli}",
            "sr": sr,
            "current": "2026-01-01",
            "lang": lang,
            "title": title,
            "titleShort": "",
        }
        for lang, title in titles.items()
    ]


#: Two acts under SR 8, as the inventory query returns them.
ROWS = [
    *_rows(
        "832.10",
        "1995/1328_1328_1328",
        {
            "FRA": "Loi fédérale du 18 mars 1994 sur l'assurance-maladie "
            "(LAMal)",
            "DEU": "Bundesgesetz vom 18. März 1994 über die "
            "Krankenversicherung (KVG)",
        },
    ),
    *_rows(
        "831.40",
        "1983/797_797_797",
        {
            "FRA": "Loi fédérale du 25 juin 1982 sur la prévoyance "
            "professionnelle vieillesse, survivants et invalidité (LPP)",
        },
    ),
]


class FakeClient:
    """Answers the inventory queries: the rows for SR 8 (or 83, with
    ``--fine``), nothing else."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.queries: list[str] = []

    def sparql(self, query: str) -> list[dict[str, str]]:
        self.queries.append(query)
        if self.fail:
            raise FedlexError("HTTP 503")
        prefixes = ('STRSTARTS(?sr, "8")', 'STRSTARTS(?sr, "83")')
        return ROWS if any(prefix in query for prefix in prefixes) else []


@pytest.fixture
def catalogue_path(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "fedlex" / "catalogue_acts.json"
    with override_settings(FEDLEX_CATALOGUE_PATH=path):
        yield path
    use_catalogue_setting()


def _run(client: FakeClient, *args: str) -> str:
    out = StringIO()
    with mock.patch(f"{COMMAND}.FedlexClient", return_value=client):
        call_command("build_fedlex_catalogue", *args, stdout=out)
    return out.getvalue()


def test_the_setting_defaults_to_the_shared_cache_dir() -> None:
    if os.environ.get("FEDLEX_CATALOGUE_PATH", "").strip():
        pytest.skip("FEDLEX_CATALOGUE_PATH is set in the environment")
    expected = base.LITEREV_CACHE_DIR / "fedlex" / "catalogue_acts.json"
    assert expected == base.FEDLEX_CATALOGUE_PATH
    assert Path(settings.FEDLEX_CATALOGUE_PATH) == expected


def test_the_app_reads_the_catalogue_of_the_setting() -> None:
    use_catalogue_setting()
    assert catalogue_source().path == str(settings.FEDLEX_CATALOGUE_PATH)


def test_the_command_writes_the_catalogue(catalogue_path: Path) -> None:
    client = FakeClient()
    out = _run(client, "--on", ON, "--min-acts", "2")
    # One query per first digit of the SR number, nothing from Fedlex.
    assert len(client.queries) == 9
    text = catalogue_path.read_text(encoding="utf-8")
    acts = acts_from_rows(ROWS)
    assert text == catalogue_json(acts, on=dt.date(2026, 12, 8))
    assert stat.S_IMODE(catalogue_path.stat().st_mode) == 0o644
    # Written through a temporary file that replaced it: none is left.
    assert [p.name for p in catalogue_path.parent.iterdir()] == [
        catalogue_path.name
    ]
    sha = hashlib.sha256(text.encode()).hexdigest()
    assert f"SHA-256 {sha}" in out
    assert f"Wrote {catalogue_path}" in out
    assert "2 acts in force listed" in out
    assert "SR 8*: 3 rows" in out
    # The processes of the app read it.
    use_catalogue_file(catalogue_path)
    source = catalogue_source()
    assert not source.packaged and source.sha256 == sha
    lamal = find_act("LAMal")
    assert lamal is not None and lamal.sr == "832.10"
    assert load_catalogue(catalogue_path).catalogue.curated == CATALOGUE


def test_the_command_splits_the_queries_further(catalogue_path: Path) -> None:
    client = FakeClient()
    _run(client, "--on", ON, "--min-acts", "2", "--fine")
    assert len(client.queries) == 90
    assert catalogue_path.exists()


@pytest.mark.parametrize(
    ("client", "args", "reason"),
    [
        (FakeClient(), ("--min-acts", "3"), "only 2 acts listed"),
        (FakeClient(fail=True), ("--min-acts", "2"), "HTTP 503"),
    ],
)
def test_nothing_is_written_when_the_list_is_short_or_failed(
    catalogue_path: Path,
    client: FakeClient,
    args: tuple[str, ...],
    reason: str,
) -> None:
    catalogue_path.parent.mkdir(parents=True)
    catalogue_path.write_text("previous\n", encoding="utf-8")
    with pytest.raises(CommandError, match=f"Nothing written: {reason}"):
        _run(client, "--on", ON, *args)
    assert catalogue_path.read_text(encoding="utf-8") == "previous\n"
    assert [p.name for p in catalogue_path.parent.iterdir()] == [
        catalogue_path.name
    ]
