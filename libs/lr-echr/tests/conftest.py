"""Shared fixtures for the lr-echr tests.

``fixtures/`` holds trimmed real HUDOC responses recorded on 2026-11-30:

- ``search_page.json``: ``/app/query/results`` rows of eight Swiss documents
  (relevance ``rank`` removed);
- ``*.html.txt``: bodies served by ``/app/conversion/docx/html/body``, cut at
  tag boundaries to keep them small (stylesheet shortened, middle paragraphs
  dropped, Cloudflare ``<script>`` kept); for the scanned decision 001-87911
  the body only holds page images (data URIs shortened). The ``.txt`` suffix
  keeps the repository's HTML formatters (prettier, djlint) away from the
  recorded bytes;
- ``001-87911_kw_commission_scan_fre.pdf``: the first three pages of that
  decision's ``/app/conversion/pdf/`` rendition with the page images removed
  and the OCR text layer kept;
- ``001-82146_tilde_scan_eng.pdf``: the first page of the PDF rendition of a
  scan whose text layer has no Unicode map (it extracts as runs of ``~``),
  recorded 2026-12-01, page image removed.

Helpers are exposed as fixtures rather than imported, so the suite runs both
on its own and under the repository's ``--import-mode=importlib``.
"""

from __future__ import annotations

import json

from pathlib import Path
from typing import Any, Callable

import pytest

from lr_echr.records import HudocRecord

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture()
def load_html() -> Callable[[str], str]:
    """Return a loader for the fixture HTML files."""

    def load(name: str) -> str:
        return (FIXTURES / name).read_text(encoding="utf-8")

    return load


@pytest.fixture()
def load_pdf() -> Callable[[str], bytes]:
    """Return a loader for the fixture PDF files."""

    def load(name: str) -> bytes:
        return (FIXTURES / name).read_bytes()

    return load


@pytest.fixture()
def search_page() -> dict[str, Any]:
    """Return the recorded HUDOC search page."""
    return json.loads((FIXTURES / "search_page.json").read_text("utf-8"))


@pytest.fixture()
def rows(search_page: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the recorded rows' ``columns`` keyed by ``itemid``."""
    return {
        entry["columns"]["itemid"]: entry["columns"]
        for entry in search_page["results"]
    }


@pytest.fixture()
def records(rows: dict[str, dict[str, Any]]) -> dict[str, HudocRecord]:
    """Return the recorded rows parsed, keyed by ``itemid``."""
    return {
        itemid: HudocRecord.from_columns(columns)
        for itemid, columns in rows.items()
    }
