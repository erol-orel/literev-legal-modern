"""Shared fixtures for the lr-commentary tests.

``fixtures/`` holds trimmed real onlinekommentar.ch responses recorded on
2026-12-12:

- ``list_{de,fr,it,en}.json``: the first page of ``GET
  /api/commentaries?language=<lang>`` cut down to two commentaries (Art. 14
  DBG and Art. 68 StPO, in the version of that language); ``links.next`` set
  to ``null`` and ``meta`` shortened to match;
- ``detail_de_dbg14.json`` / ``detail_fr_dbg14.json``: ``GET
  /api/commentaries/<id>`` of the German original and the French machine
  translation of the commentary on Art. 14 DBG / LIFD, ``content`` cut at
  tag boundaries (margin paragraphs 1 to 5 and 9 to 11, the first two
  entries of the bibliography) and ``legal_text`` to its first two
  paragraphs;
- ``page_fr_dbg14.html.txt``: the lines of the French commentary page
  (``/fr/kommentare/dbg14``) that carry ``original_language``, in a minimal
  page. The ``.txt`` suffix keeps the repository's HTML formatters
  (prettier, djlint) away from the recorded bytes.

Licence of the recorded commentary text: Jeremias Bentele/Peter Hongler,
Kommentierung zu Art. 14 DBG, in: Peter Hongler/Fabian Sutter (Hrsg.),
Onlinekommentar zum Bundesgesetz über die direkte Bundessteuer,
https://onlinekommentar.ch/de/kommentare/dbg14, licensed under CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/); the French text is the
platform's machine translation (https://onlinekommentar.ch/fr/kommentare/dbg14).
Changes: extracts only, as listed above. The list items name the authors of
the commentary on Art. 68 StPO (Flavia Bianchi, Caroline Schär), whose text is
not included.

Helpers are exposed as fixtures rather than imported, so the suite runs both
on its own and under the repository's ``--import-mode=importlib``.
"""

from __future__ import annotations

import json

from pathlib import Path
from typing import Any, Callable

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def load_json() -> Callable[[str], Any]:
    """Load a JSON fixture by file name."""

    def load(name: str) -> Any:
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    return load


@pytest.fixture
def load_text() -> Callable[[str], str]:
    """Read a text fixture by file name."""

    def load(name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8")

    return load


@pytest.fixture
def listing(
    load_json: Callable[[str], Any],
) -> dict[str, list[dict[str, Any]]]:
    """The recorded list items, per language."""
    return {
        language: load_json(f"list_{language}.json")["data"]
        for language in ("de", "fr", "it", "en")
    }


@pytest.fixture
def detail_de(load_json: Callable[[str], Any]) -> dict[str, Any]:
    """The German original of the commentary on Art. 14 DBG (trimmed)."""
    return load_json("detail_de_dbg14.json")["data"]


@pytest.fixture
def detail_fr(load_json: Callable[[str], Any]) -> dict[str, Any]:
    """The French machine translation of that commentary (trimmed)."""
    return load_json("detail_fr_dbg14.json")["data"]


class FakeAct:
    """A catalogue act: just its SR number."""

    def __init__(self, sr: str) -> None:
        self.sr = sr


@pytest.fixture
def fake_find() -> Callable[[str], FakeAct | None]:
    """A catalogue lookup knowing the abbreviations of the DBG and the
    Criminal Procedure Code only."""
    known = {
        "DBG": "642.11",
        "LIFD": "642.11",
        "StPO": "312.0",
        "CPP": "312.0",
    }

    def find(abbreviation: str) -> FakeAct | None:
        sr = known.get(abbreviation)
        return FakeAct(sr) if sr else None

    return find
