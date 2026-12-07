"""Splitting the Geneva court export into the three chamber files."""

from __future__ import annotations

import json

from io import StringIO
from pathlib import Path

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError

SAMPLE = Path(__file__).parent / "data" / "test_sample.jsonl"


def _line(series: str, key: str) -> str:
    return json.dumps(
        {"cle_fiche": key, "coll_nom": series, "document_text": "Texte é"},
        ensure_ascii=False,
    )


def _keys(path: Path) -> list[str]:
    return [
        json.loads(line)["cle_fiche"]
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def test_each_series_goes_to_its_chamber(tmp_path: Path) -> None:
    export = tmp_path / "decis_internet.json"
    lines = [
        _line("ACJC", "c1"),
        _line("caph", "c2"),
        _line("ata", "a1"),
        _line("atas", "a2"),
        "",
        _line("pcpr", "p1"),
        _line("parp", "p2"),
        _line("daaj", "u1"),
    ]
    export.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = tmp_path / "split"
    stdout, stderr = StringIO(), StringIO()

    call_command(
        "split_geneva_export",
        str(export),
        str(out),
        stdout=stdout,
        stderr=stderr,
    )

    assert _keys(out / "chambre_civile.json") == ["c1", "c2"]
    assert _keys(out / "chambre_administrative.json") == ["a1", "a2"]
    assert _keys(out / "chambre_penale.json") == ["p1", "p2"]
    assert _keys(out / "unmapped.json") == ["u1"]
    assert "chambre_civile.json: 2 (acjc 1, caph 1)" in stdout.getvalue()
    assert "1 decision(s) belong to no chamber source" in stderr.getvalue()


def test_lines_are_copied_unchanged(tmp_path: Path) -> None:
    out = tmp_path / "split"

    call_command(
        "split_geneva_export", str(SAMPLE), str(out), stdout=StringIO()
    )

    original = [
        line
        for line in SAMPLE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    written = (out / "chambre_administrative.json").read_text(encoding="utf-8")
    assert written.splitlines() == original
    assert (out / "chambre_civile.json").read_text(encoding="utf-8") == ""


def test_a_bad_line_stops_before_writing(tmp_path: Path) -> None:
    export = tmp_path / "decis_internet.json"
    export.write_text(_line("ata", "a1") + "\n{not json\n", encoding="utf-8")
    out = tmp_path / "split"

    with pytest.raises(CommandError, match="Line 2"):
        call_command("split_geneva_export", str(export), str(out))

    assert not out.exists()


def test_existing_files_need_force(tmp_path: Path) -> None:
    export = tmp_path / "decis_internet.json"
    export.write_text(_line("ata", "a1") + "\n", encoding="utf-8")
    out = tmp_path / "split"
    out.mkdir()
    (out / "chambre_administrative.json").write_text("old\n")

    with pytest.raises(CommandError, match="--force"):
        call_command("split_geneva_export", str(export), str(out))
    assert (out / "chambre_administrative.json").read_text() == "old\n"

    call_command(
        "split_geneva_export",
        str(export),
        str(out),
        "--force",
        stdout=StringIO(),
    )
    assert _keys(out / "chambre_administrative.json") == ["a1"]
