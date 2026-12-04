"""Tests of ``scripts/replay_retrieval.py`` (the retrieval replay harness)."""

from __future__ import annotations

import dataclasses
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
from lr_research.case_law import search_record

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "replay_retrieval.py"
PLANS = ROOT / "scripts" / "retrieval_plans"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    if not SCRIPT.exists():
        pytest.skip("scripts/replay_retrieval.py is not in this checkout")
    spec = importlib.util.spec_from_file_location("replay_retrieval", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["replay_retrieval"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def memo() -> dict[str, Any]:
    plan = plan_response()
    plan["forum_canton"] = "GE"
    plan["issues"][0]["hyde"] = {
        "fr": "Une indemnité de 200 francs par jour de détention injustifiée"
    }
    llm = FakeLLM(
        planning=lambda s, u: plan,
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


def test_replaying_a_stored_research_runs_the_same_searches(
    script: ModuleType, memo: dict[str, Any], tmp_path: Path
) -> None:
    path = tmp_path / "research.json"
    # The API's research detail keeps the memo under "result".
    path.write_text(json.dumps({"id": 7, "result": memo}), encoding="utf-8")
    options = ResearchOptions()
    plan = script.build_plan(script.load_plan(path), options)
    result = script.replay(plan, FakeCaseLaw(french_corpus()), options)
    trace = memo["search_trace"]
    assert [search_record(s) for s in result.searches] == trace["queries"]
    assert {"hyde", "forum"} <= {s["kind"] for s in trace["queries"]}
    for level, counts in trace["levels"].items():
        assert counts["found"] == sum(
            1 for c in result.ranked if c.hit.level == level
        )
        assert counts["read"] == sum(
            1 for c in result.selected if c.hit.level == level
        )


def test_features_can_be_stripped(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    raw = memo["search_trace"]["plan"]
    options = ResearchOptions()
    plan = script.build_plan(raw, options, ["hyde", "forum"])
    assert plan.forum_canton == ""
    assert all(not issue.hyde for issue in plan.issues)
    result = script.replay(plan, FakeCaseLaw(french_corpus()), options)
    kinds = {search_record(s)["kind"] for s in result.searches}
    assert not {"hyde", "forum"} & kinds


def test_gold_decisions_are_located_by_citation_and_alias(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    options = ResearchOptions()
    plan = script.build_plan(memo["search_trace"]["plan"], options)
    result = script.replay(plan, FakeCaseLaw(french_corpus()), options)
    gold = [
        "ATF 143 IV 339 consid. 3.1",
        # The docket ATF 143 IV 339 was published from: the same judgment
        # only through its stored alias.
        "TF 6B_478/2016",
        "CPAR GE AARP/318/2021 consid. 3.2",
    ]
    atf = next(c for c in result.ranked if c.hit.citation == "ATF 143 IV 339")
    unaliased = script.score("G1", "plan.json", plan, result, gold)
    assert [row.rank is not None for row in unaliased.gold] == [
        True,
        False,
        False,
    ]
    atf.hit = dataclasses.replace(atf.hit, aliases=("6B_478/2016",))
    replay = script.score("G1", "plan.json", plan, result, gold)
    first, docket, missing = replay.gold
    assert (first.label, first.level, first.read) == (
        "ATF 143 IV 339",
        "federal",
        True,
    )
    assert first.level_rank is not None and first.rank is not None
    assert (docket.rank, docket.read) == (first.rank, True)
    assert missing.rank is None and not missing.read
    assert replay.gold_read == 2
    assert replay.mrr == pytest.approx(2 / first.level_rank / 3)
    report = script.format_replay(replay)
    assert "gold read 2/3" in report
    assert "AARP/318/2021" in report


def test_the_cli_replays_a_hand_written_plan(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "fake_port.py").write_text(
        "from research_fixtures import FakeCaseLaw, french_corpus\n\n\n"
        "def build():\n    return FakeCaseLaw(french_corpus())\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    plan = PLANS / "G1-crim-detention-compensation.json"
    out = tmp_path / "replay.json"
    assert (
        script.main(
            [str(plan), "--port", "fake_port:build", "--json", str(out)]
        )
        == 0
    )
    printed = capsys.readouterr().out
    assert printed.startswith("G1-crim-detention-compensation")
    [record] = json.loads(out.read_text(encoding="utf-8"))
    assert record["case"] == "G1-crim-detention-compensation"
    assert record["forum_canton"] == "GE"
    assert len(record["gold"]) == 11
    labels = [row["label"] for row in record["gold"]]
    assert "ATF 143 IV 339" in labels
    assert record["gold_read"] >= 1


def test_load_plan_rejects_a_memo_without_a_traced_plan(
    script: ModuleType, tmp_path: Path
) -> None:
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"search_trace": {"levels": {}}}))
    with pytest.raises(SystemExit, match="no plan"):
        script.load_plan(path)
    path.write_text(json.dumps(["not", "a", "plan"]))
    with pytest.raises(SystemExit, match="JSON object"):
        script.load_plan(path)


def test_a_constant_can_be_overridden_for_a_run(script: ModuleType) -> None:
    from lr_research import case_law

    module, name, previous = script.apply_override(
        "lr_research.case_law:MAX_SEARCHES=7"
    )
    try:
        assert case_law.MAX_SEARCHES == 7
    finally:
        setattr(module, name, previous)
    with pytest.raises(SystemExit, match="has no"):
        script.apply_override("lr_research.case_law:NOT_A_NAME=1")
