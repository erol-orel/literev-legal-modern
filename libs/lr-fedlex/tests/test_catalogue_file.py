"""The catalogue file: loading it, using it, rebuilding it in place."""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import os
import stat

from pathlib import Path
from typing import Iterator

import pytest

import lr_fedlex.catalogue as catalogue_module

from lr_fedlex import (
    CATALOGUE,
    FedlexAct,
    catalogue_json,
    catalogue_source,
    default_catalogue,
    find_act,
    load_catalogue,
    use_catalogue_file,
    write_catalogue_file,
)

ON = dt.date(2026, 12, 8)
LAMAL = FedlexAct(
    sr="832.10",
    eli="eli/cc/1995/1328_1328_1328",
    abbreviations=(("fr", "LAMal"), ("de", "KVG"), ("it", "LAMal")),
    titles=(("fr", "Loi fédérale sur l'assurance-maladie"),),
    kind="act",
)
LCD = FedlexAct(
    sr="241",
    eli="eli/cc/1988/223_223_223",
    abbreviations=(("fr", "LCD"), ("de", "UWG"), ("it", "LCSl")),
    titles=(("fr", "Loi fédérale contre la concurrence déloyale"),),
    kind="act",
)


@pytest.fixture(autouse=True)
def _packaged_catalogue() -> Iterator[None]:
    """Every test starts and ends with the packaged catalogue."""
    use_catalogue_file(None)
    yield
    use_catalogue_file(None)


def _write(path: Path, *acts: FedlexAct) -> str:
    text = catalogue_json(acts, on=ON)
    path.write_text(text, encoding="utf-8")
    return text


def test_a_valid_file_gives_its_acts(tmp_path: Path) -> None:
    path = tmp_path / "catalogue_acts.json"
    text = _write(path, LAMAL, LCD)
    source = load_catalogue(path)
    assert not source.packaged and not source.error
    assert source.path == str(path)
    assert [act.sr for act in source.catalogue.generated] == ["241", "832.10"]
    assert source.catalogue.curated == CATALOGUE
    assert source.in_force_on == "2026-12-08"
    assert source.sha256 == hashlib.sha256(text.encode()).hexdigest()
    year = dt.datetime.now(dt.timezone.utc).year
    assert source.modified.startswith(str(year))
    found = source.catalogue.find("LAMal")
    assert found is not None and found.sr == "832.10"


def test_a_missing_file_gives_the_packaged_acts(tmp_path: Path) -> None:
    path = tmp_path / "fedlex" / "catalogue_acts.json"
    source = load_catalogue(path)
    assert source.packaged and not source.error
    assert source.path == str(path)
    assert source.catalogue.acts == load_catalogue(None).catalogue.acts
    assert source.catalogue.curated == CATALOGUE
    assert load_catalogue(None).path == ""


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        '{"acts": {}}',
        '{"acts": ["241"]}',
        # A record without a title.
        '{"acts": [{"sr": "241", "eli": "eli/cc/1988/1", "kind": "act"}]}',
        # The same SR number twice.
        '{"acts": ['
        '{"sr": "241", "eli": "eli/cc/1/1", "kind": "act", '
        '"titles": {"fr": "A"}}, '
        '{"sr": "241", "eli": "eli/cc/1/2", "kind": "act", '
        '"titles": {"fr": "B"}}]}',
    ],
)
def test_an_invalid_file_warns_once_and_gives_the_packaged_acts(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, content: str
) -> None:
    path = tmp_path / "catalogue_acts.json"
    path.write_text(content, encoding="utf-8")
    use_catalogue_file(path)
    with caplog.at_level(logging.WARNING, logger="lr_fedlex.catalogue"):
        source = catalogue_source()
        # Further lookups neither re-read the file nor warn again.
        assert find_act("CPP") is not None
        assert catalogue_source() is source
    assert source.packaged and source.error
    assert source.path == str(path)
    assert source.catalogue.curated == CATALOGUE
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert str(path) in warnings[0].getMessage()


def test_an_unreadable_file_gives_the_packaged_acts(tmp_path: Path) -> None:
    # A directory where the file should be.
    path = tmp_path / "catalogue_acts.json"
    path.mkdir()
    source = load_catalogue(path)
    assert source.packaged and "IsADirectoryError" in source.error


def test_the_catalogue_in_use_follows_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "catalogue_acts.json"
    use_catalogue_file(path)
    assert catalogue_source().packaged
    assert find_act("LAMal") is None
    # Built while the processes run: read on the next check.
    monkeypatch.setattr(catalogue_module, "CATALOGUE_RECHECK_S", 0.0)
    write_catalogue_file(path, catalogue_json([LAMAL], on=ON))
    lamal = find_act("LAMal")
    assert lamal is not None and lamal.sr == "832.10"
    assert not catalogue_source().packaged
    # Unchanged: the same catalogue, not read again.
    first = default_catalogue()
    assert default_catalogue() is first
    # Rebuilt: the new acts replace the old ones.
    write_catalogue_file(path, catalogue_json([LCD], on=ON))
    assert find_act("LAMal") is None
    assert find_act("LCD") is not None


def test_a_file_that_disappears_or_breaks_keeps_the_acts_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    path = tmp_path / "catalogue_acts.json"
    write_catalogue_file(path, catalogue_json([LAMAL], on=ON))
    use_catalogue_file(path)
    good = catalogue_source()
    assert not good.packaged
    monkeypatch.setattr(catalogue_module, "CATALOGUE_RECHECK_S", 0.0)
    with caplog.at_level(logging.WARNING, logger="lr_fedlex.catalogue"):
        # Deleted (a volume remounted, a cleanup): one warning.
        path.unlink()
        assert catalogue_source() is good
        assert find_act("LAMal") is not None
        assert catalogue_source() is good
        deleted = [r.getMessage() for r in caplog.records]
        # Replaced by an unusable file: one warning more.
        path.write_text("{not json", encoding="utf-8")
        assert catalogue_source() is good
        assert catalogue_source() is good
    messages = [r.getMessage() for r in caplog.records]
    assert len(deleted) == 1
    assert deleted[0].startswith(f"Fedlex catalogue {path} is missing; ")
    assert "keeping the catalogue read from it earlier (1 acts" in deleted[0]
    assert len(messages) == 2
    assert messages[1].startswith(f"Fedlex catalogue {path} is unusable (")
    # A good file again: read.
    write_catalogue_file(path, catalogue_json([LCD], on=ON))
    assert find_act("LCD") is not None and find_act("LAMal") is None


def test_the_file_is_checked_at_most_every_few_seconds(
    tmp_path: Path,
) -> None:
    path = tmp_path / "catalogue_acts.json"
    use_catalogue_file(path)
    assert find_act("LAMal") is None
    write_catalogue_file(path, catalogue_json([LAMAL], on=ON))
    # Within CATALOGUE_RECHECK_S of the last check: still the old one.
    assert find_act("LAMal") is None
    # A new file setting reads it at once.
    use_catalogue_file(path)
    assert find_act("LAMal") is not None


def test_the_catalogue_file_is_replaced_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "fedlex" / "catalogue_acts.json"
    write_catalogue_file(path, "first\n")
    assert path.read_text(encoding="utf-8") == "first\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    write_catalogue_file(path, "second\n")
    assert path.read_text(encoding="utf-8") == "second\n"

    def failing_replace(source: str, target: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", failing_replace)
    with pytest.raises(OSError, match="disk full"):
        write_catalogue_file(path, "third\n")
    # The previous file is intact and no temporary file is left.
    assert path.read_text(encoding="utf-8") == "second\n"
    assert sorted(p.name for p in path.parent.iterdir()) == [path.name]
