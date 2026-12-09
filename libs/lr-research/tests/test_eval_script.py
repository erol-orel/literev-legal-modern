"""Tests of the scoring in ``scripts/eval_research.py`` (the gold-set run)."""

from __future__ import annotations

import importlib.util
import json
import sys

from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from research_fixtures import (
    ALL_ARTICLES,
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    french_corpus,
    plan_response,
    reading_response,
    writing_response,
)

from lr_research import ResearchOptions, ResearchPorts, run_research

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "eval_research.py"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    if not SCRIPT.exists():
        pytest.skip("scripts/eval_research.py is not in this checkout")
    spec = importlib.util.spec_from_file_location("eval_research", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["eval_research"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def memo() -> dict[str, Any]:
    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writing_response,
    )
    return run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(french_corpus()),
            statutes=FakeStatutes(ALL_ARTICLES),
            llm=llm,
        ),
        ResearchOptions(),
    )


CASE = {
    "id": "fixture",
    "language": "fr",
    "must_cite_statutes": [
        "art. 429 al. 1 let. b et c CPP",
        "art. 429 al. 3 CPP",
        "art. 46 al. 1 LTF",
        "art. 73 CO",
    ],
    "must_cite_decisions": [
        "ATF 143 IV 339 consid. 3.1 (et 3.2)",
        "ATF 113 Ib 155 consid. 3b",
        "ATF 149 IV 289 consid. 2.1",
    ],
    "key_points": [
        "200 fr. per day for a short detention (ATF 143 IV 339 consid. 3.1).",
        "5 % interest (art. 73 CO) and art. 42 al. 2 CO estimation.",
        "Proof of income is the key evidence question.",
    ],
}


def test_scores_a_memo_against_a_gold_case(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    score = script.score_memo(CASE, memo)

    # Art. 429 al. 1 covers its letters; al. 3 and art. 73 CO are missing;
    # art. 46 LTF was planned but the memo never cites it, so it is not
    # among the memo's legal bases.
    assert (score.statutes_found, score.statutes_total) == (2, 5)
    assert score.missing_statutes == [
        "art. 429 al. 3 CPP",
        "art. 46 al. 1 LTF",
        "art. 73 CO",
    ]
    # Retrieved: ATF 143 IV 339 (with its pinpoint). Mentioned only:
    # ATF 113 Ib 155, cited in it.
    assert (score.decisions_found, score.decisions_total) == (1, 3)
    assert score.decisions_mentioned == 2
    assert score.pinpoints_found == 1
    # The third point has no keyword and is not scored.
    assert (score.key_points_covered, score.key_points_scored) == (1, 2)
    assert score.uncovered_points == [2]
    verification = memo["verification"]
    assert score.citations_total == verification["citations_total"]
    assert score.warnings == len(verification["warnings"])


def test_cli_prints_a_table_and_writes_json(
    script: ModuleType,
    memo: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gold = tmp_path / "gold.json"
    gold.write_text(
        json.dumps([CASE, {**CASE, "id": "absent"}]), encoding="utf-8"
    )
    memos = tmp_path / "memos"
    memos.mkdir()
    (memos / "fixture.json").write_text(
        json.dumps({"result": memo}), encoding="utf-8"
    )
    out = tmp_path / "scores.json"

    assert (
        script.main(
            ["--gold", str(gold), "--memos", str(memos), "--json", str(out)]
        )
        == 0
    )
    table = capsys.readouterr().out
    assert "fixture" in table and "2/5" in table and "missing" in table
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [case["status"] for case in data["cases"]] == ["ok", "missing"]
    assert data["summary"]["statutes"] == pytest.approx(0.4)


def test_runs_the_engine_through_a_ports_factory(
    script: ModuleType, tmp_path: Path
) -> None:
    def factory() -> ResearchPorts:
        return ResearchPorts(
            case_law=FakeCaseLaw(french_corpus()),
            statutes=FakeStatutes(ALL_ARTICLES),
            llm=FakeLLM(
                planning=lambda s, u: plan_response(),
                reading=reading_response,
                writing=writing_response,
            ),
        )

    case = {**CASE, "question": QUESTION}
    failures = script.run_cases([case], factory, tmp_path)
    assert failures == {}
    [score] = script.evaluate([case], tmp_path)
    assert score.status == "ok" and score.statutes_found == 2


def test_scores_the_practice_rules_of_the_engine_memo(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    score = script.score_memo(CASE, memo)

    assert score.calculation == "determined"
    # The procedure step without a statute has no trigger.
    assert (score.deadlines_with_trigger, score.deadlines_total) == (2, 4)
    assert score.issues == 3 and score.scenarios == 2
    assert score.ids_in_gaps == 0
    assert score.inline_marks == 0
    assert score.sides == "both"
    assert score.removed == memo["verification"]["removed"] > 0
    met = script.practice(score)
    assert met["figure"] and met["clean gaps"] and met["no marks"]
    assert not met["triggers"]


def test_practice_flags_what_lawyers_criticised(script: ModuleType) -> None:
    # A v1 memo: no calculation, a gap naming an issue id and a source key,
    # a « not verified » label in the prose, eight issues, only favourable
    # decisions.
    memo = {
        "short_answer": "CHF 7'777 (montant non vérifié) [S1].",
        "assessment": {"scenarios": [{}] * 5},
        "issues": [{"analysis": "mot " * 300, "conclusion": ""}] * 8,
        "procedure": [{"step": "Recours", "deadline": "10 jours"}],
        "gaps": ["Aucune décision pour I2.", "Aucune décision dans ge_tp."],
        "case_law": [{"stance": "favourable"}],
        "verification": {},
    }
    score = script.score_memo({"id": "v1"}, memo)

    assert score.calculation == "none"
    assert (score.deadlines_with_trigger, score.deadlines_total) == (0, 1)
    assert (score.issues, score.max_issue_words) == (8, 300)
    assert score.ids_in_gaps == 2
    assert score.inline_marks == 1
    assert score.sides == "for"
    met = script.practice(score)
    assert met.pop("page 1")  # a one-line short answer
    assert not any(met.values())
    table = script.format_table([score])
    assert "memos meeting each rule" in table
