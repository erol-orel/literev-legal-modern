"""Tests for the decisions of bodies that are not courts.

The governments and administrative authorities (``administrative`` level)
and the private sports tribunals (``arbitration`` level) are searched beside
the courts, but their decisions come after the court decisions, never in
their place, and every place that names a source's level says that they are
not courts.
"""

from __future__ import annotations

import math

from io import BytesIO
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from docx import Document

from literev.libs.nlp import project_courts
from literev.libs.research import case_law
from literev.libs.research.report import build_research_docx
from literev.libs.sources import SOURCES_BY_KEY, SourceInfo
from literev.models import Project
from lr_contracts.research import PRACTICE_SHARE

REGISTRY = (
    SourceInfo("bundesgericht", "Tribunal fédéral", "federal", "CH"),
    SourceInfo("vd_tc", "Vaud — Tribunal cantonal", "cantonal", "VD"),
    SourceInfo(
        "ch_br", "Confédération — Conseil fédéral", "administrative", "CH"
    ),
    SourceInfo("lu_rr", "Lucerne — Conseil d'État", "administrative", "LU"),
    SourceInfo("ta_sst", "Arbitrage — Tribunal du sport", "arbitration", ""),
)


@pytest.fixture(autouse=True)
def registry():
    by_key = {source.key: source for source in REGISTRY}
    with (
        patch.object(case_law, "SOURCES", REGISTRY),
        patch.object(case_law, "source_info", by_key.get),
    ):
        yield


def _hit(index: str, record_key: str, score: float = 1.0) -> dict[str, Any]:
    return {
        "_index": index,
        "_id": record_key,
        "_score": score,
        "_source": {"record_key": record_key},
        "highlight": {"document_text": [f"passage of {record_key}"]},
    }


def _responses(*groups: list[dict[str, Any]] | dict[str, Any]) -> dict:
    return {
        "responses": [
            group if isinstance(group, dict) else {"hits": {"hits": group}}
            for group in groups
        ]
    }


class TestPracticeSearch:
    def test_practice_has_its_own_sub_searches_after_the_courts(
        self,
    ) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([], [], [], [])

        case_law.ElasticsearchCaseLawSearch(client).search("recours")

        searches = client.msearch.call_args.kwargs["searches"]
        assert [s["index"] for s in searches[::2]] == [
            "bundesgericht",
            "vd_tc",
            "ch_br,lu_rr",
            "ta_sst",
        ]

    def test_practice_comes_after_the_court_decisions(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            [_hit("bundesgericht", f"F{i}", 10 - i) for i in range(4)],
            [_hit("vd_tc", f"C{i}", 5 - i) for i in range(4)],
            [_hit("ch_br", f"A{i}", 50 - i) for i in range(4)],
            [_hit("ta_sst", f"T{i}", 40 - i) for i in range(4)],
        )

        hits = case_law.ElasticsearchCaseLawSearch(client).search(
            "recours", size=4
        )

        # Four court decisions, then at most a quarter of that of practice,
        # however high the practice scores.
        assert [hit.record_key for hit in hits] == [
            "F0",
            "C0",
            "F1",
            "C1",
            "A0",
        ]
        assert [hit.level for hit in hits] == [
            "federal",
            "cantonal",
            "federal",
            "cantonal",
            "administrative",
        ]

    def test_practice_share_is_rounded_up_and_shared_by_the_levels(
        self,
    ) -> None:
        court = {
            "federal": [_case(f"F{i}", "federal") for i in range(20)],
        }
        practice = {
            "administrative": [
                _case(f"A{i}", "administrative") for i in range(20)
            ],
            "arbitration": [_case(f"T{i}", "arbitration") for i in range(20)],
        }

        hits = case_law.interleave_levels({**court, **practice}, 10)

        assert math.ceil(10 * PRACTICE_SHARE) == 3
        assert [hit.record_key for hit in hits[10:]] == ["A0", "T0", "A1"]
        assert len(hits) == 13

    def test_practice_alone_is_still_returned(self) -> None:
        hits = case_law.interleave_levels(
            {
                "administrative": [
                    _case(f"A{i}", "administrative") for i in range(9)
                ]
            },
            8,
        )

        assert [hit.record_key for hit in hits] == ["A0", "A1"]

    def test_a_failed_practice_search_names_the_authorities(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            [_hit("vd_tc", "C1")],
            {"error": {"type": "search_phase_execution_exception"}},
        )
        port = case_law.ElasticsearchCaseLawSearch(client)

        hits = port.search("recours", sources=["vd_tc", "ch_br"])

        assert [hit.record_key for hit in hits] == ["C1"]
        assert port.warnings == [
            "The administrative authorities could not be searched for some "
            "queries: decisions from them may be missing."
        ]

    def test_practice_hits_keep_their_level(self) -> None:
        hit = case_law.hit_to_case_law(_hit("ta_sst", "TA_SST_001_x"))

        assert hit is not None
        assert hit.level == "arbitration"
        assert hit.canton == ""


def _case(record_key: str, level: str) -> Any:
    source = {
        "federal": "bundesgericht",
        "administrative": "ch_br",
        "arbitration": "ta_sst",
    }[level]
    hit = case_law.hit_to_case_law(_hit(source, record_key))
    assert hit is not None and hit.level == level
    return hit


def test_project_courts_say_a_body_is_not_a_court() -> None:
    project = Project(selected_indices=["ch_br", "lu_rr", "ta_sst"])

    assert project_courts(project) == [
        f"{SOURCES_BY_KEY['ch_br'].label} "
        "(administrative authority, not a court)",
        f"{SOURCES_BY_KEY['lu_rr'].label} "
        "(administrative authority, not a court, canton of LU)",
        f"{SOURCES_BY_KEY['ta_sst'].label} "
        "(private arbitral tribunal, not a state court)",
    ]


def _report_text(memo: dict[str, Any], mode: str = "full") -> list[str]:
    document = Document(BytesIO(build_research_docx(memo, mode=mode)))
    cells = [
        cell.text
        for table in document.tables
        for row in table.rows
        for cell in row.cells
    ]
    return [paragraph.text for paragraph in document.paragraphs] + cells


def _decision(id_: str, level: str, citation: str) -> dict[str, Any]:
    return {
        "id": id_,
        "source": "x",
        "record_key": id_,
        "court": "x",
        "level": level,
        "citation": citation,
    }


def test_the_word_memo_lists_practice_apart_from_case_law() -> None:
    memo = {
        "language": "fr",
        "title": "Recours",
        "short_answer": "Voir [S1], [S2] et [S3].",
        "case_law": [
            _decision("S1", "federal", "ATF 140 II 1"),
            _decision(
                "S2", "administrative", "Conseil fédéral, 8 octobre 2025"
            ),
            _decision("S3", "arbitration", "TSS 2025/E/68"),
        ],
    }

    paragraphs = _report_text(memo)

    assert "A. Jurisprudence et pratique" in paragraphs
    assert "A. Jurisprudence" not in paragraphs
    practice = paragraphs.index(
        "Pratique administrative (autorités qui ne sont pas des tribunaux)"
    )
    arbitration = paragraphs.index(
        "Arbitrage (tribunaux privés, pas des tribunaux étatiques)"
    )
    # The courts in their groups (a decision not read: for a principle),
    # then the practice under its own headings.
    courts = paragraphs.index("Utiles pour un principe")
    assert courts < practice < arbitration
    card = paragraphs.index("Conseil fédéral, 8 octobre 2025 — x")
    assert practice < card < arbitration

    # The note lists them one per line, under the same headings.
    note = _report_text(memo, mode="note")
    assert "A. Jurisprudence et pratique" in note
    assert (
        note.index("Utiles pour un principe")
        < note.index(
            "Pratique administrative (autorités qui ne sont pas des tribunaux)"
        )
        < note.index(
            "Arbitrage (tribunaux privés, pas des tribunaux étatiques)"
        )
    )
    assert "Conseil fédéral, 8 octobre 2025 — x" in note


def test_the_word_memo_without_practice_keeps_its_heading() -> None:
    memo = {
        "language": "de",
        "title": "Rekurs",
        "case_law": [_decision("S1", "federal", "BGE 140 II 1")],
    }

    paragraphs = _report_text(memo)

    assert "A. Rechtsprechung" in paragraphs
    assert "A. Rechtsprechung und Praxis" not in paragraphs
