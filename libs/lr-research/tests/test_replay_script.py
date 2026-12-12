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
    FakeSimilarCaseLaw,
    FakeStatutes,
    StoredDecision,
    french_corpus,
    plan_response,
    reading_response,
    semantic_only,
    writing_response,
)

from lr_contracts.research import CaseLawHit
from lr_research import (
    ResearchOptions,
    ResearchPorts,
    forum_rates,
    run_research,
)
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
    llm = FakeLLM(
        planning=lambda s, u: plan,
        reading=reading_response,
        writing=writing_response,
    )
    # The reading of the forum's daily rate searches after the reading, as
    # the search after reading does; the replay leaves both out.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(forum_rates, "FORUM_RATE_READS", 0)
        return run_research(
            QUESTION,
            ResearchPorts(
                case_law=FakeCaseLaw(french_corpus()),
                statutes=FakeStatutes(ALL_ARTICLES),
                llm=llm,
            ),
            ResearchOptions(),
        )


def _replayed(
    script: ModuleType, memo: dict[str, Any], *, forum: bool = True
) -> tuple[Any, Any]:
    options = ResearchOptions()
    raw = {"language": memo["language"], "search_trace": memo["search_trace"]}
    plan, searches, dropped = script.recorded_searches(
        raw, options, forum=forum
    )
    result = script.replay(
        plan, FakeCaseLaw(french_corpus()), options, (searches, dropped)
    )
    return plan, result


def test_replaying_a_stored_research_runs_the_same_searches(
    script: ModuleType, memo: dict[str, Any], tmp_path: Path
) -> None:
    path = tmp_path / "research.json"
    # The API's research detail keeps the memo under "result".
    path.write_text(json.dumps({"id": 7, "result": memo}), encoding="utf-8")
    options = ResearchOptions()
    plan, searches, dropped = script.recorded_searches(
        script.load_plan(path), options
    )
    assert plan.forum_canton == "GE"
    result = script.replay(
        plan, FakeCaseLaw(french_corpus()), options, (searches, dropped)
    )
    trace = memo["search_trace"]
    # The trace records the validated plan beside the searches, which the
    # replay rebuilds from the searches alone.
    assert {issue["id"] for issue in trace["plan"]["issues"]} >= {
        issue for search in trace["queries"] for issue in search["issues"]
    }
    assert [search_record(s) for s in result.searches] == trace["queries"]
    assert "forum" in {s["kind"] for s in trace["queries"]}
    for level, counts in trace["levels"].items():
        assert counts["found"] == sum(
            1 for c in result.ranked if c.hit.level == level
        )
        assert counts["read"] == sum(
            1 for c in result.selected if c.hit.level == level
        )


def test_the_forum_can_be_ignored(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    plan, result = _replayed(script, memo, forum=False)
    assert plan.forum_canton == ""
    kinds = {search_record(s)["kind"] for s in result.searches}
    assert kinds and "forum" not in kinds
    raw = json.loads(
        (PLANS / "G1-crim-detention-compensation.json").read_text()
    )
    assert (
        script.build_plan(raw, ResearchOptions(), forum=False).forum_canton
        == ""
    )


def test_gold_decisions_are_located_by_citation_and_alias(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    plan, result = _replayed(script, memo)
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


def test_load_plan_rejects_a_memo_without_traced_searches(
    script: ModuleType, tmp_path: Path
) -> None:
    path = tmp_path / "old.json"
    # Stored before the searches were traced with their kind and forum.
    old = {"queries": [{"language": "fr", "query": "429 CPP"}], "levels": {}}
    path.write_text(json.dumps({"search_trace": old}))
    with pytest.raises(SystemExit, match="does not record its searches"):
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


DENSE_KEY = "AARP_9009_2099"
DENSE_MATCHES = {"perte de gain": [DENSE_KEY]}


def _dense_corpus() -> list[StoredDecision]:
    return [*french_corpus(), semantic_only()]


def _dense_memo() -> dict[str, Any]:
    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writing_response,
    )
    return run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(_dense_corpus()),
            statutes=FakeStatutes(ALL_ARTICLES),
            llm=llm,
            similar_case_law=FakeSimilarCaseLaw(
                _dense_corpus(), DENSE_MATCHES
            ),
        ),
        ResearchOptions(),
    )


def test_a_research_with_the_dense_leg_replays_its_similar_searches(
    script: ModuleType,
) -> None:
    memo = _dense_memo()
    options = ResearchOptions()
    raw = {"language": memo["language"], "search_trace": memo["search_trace"]}
    plan, searches, dropped = script.recorded_searches(raw, options)
    similar = FakeSimilarCaseLaw(_dense_corpus(), DENSE_MATCHES)
    result = script.replay(
        plan,
        FakeCaseLaw(_dense_corpus()),
        options,
        (searches, dropped),
        similar_port=similar,
    )
    trace = memo["search_trace"]
    replayed = [search_record(s) for s in result.searches]
    assert replayed == trace["queries"] + trace["similar"]
    [(texts, languages, _sources, _size)] = similar.calls
    assert list(texts) == [record["query"] for record in trace["similar"]]
    assert languages == ("fr", "de", "it", "en")
    assert DENSE_KEY in {c.hit.record_key for c in result.ranked}
    # Without the port, the keyword searches alone.
    keyword = script.replay(
        plan, FakeCaseLaw(_dense_corpus()), options, (searches, dropped)
    )
    assert [search_record(s) for s in keyword.searches] == trace["queries"]
    assert DENSE_KEY not in {c.hit.record_key for c in keyword.ranked}


def test_the_dense_leg_is_rebuilt_for_a_research_run_without_it(
    script: ModuleType, memo: dict[str, Any], tmp_path: Path
) -> None:
    assert memo["search_trace"]["similar"] == []
    path = tmp_path / "research.json"
    path.write_text(
        json.dumps({"id": 7, "question": QUESTION, "result": memo}),
        encoding="utf-8",
    )
    raw = script.load_plan(path)
    plan, searches, _ = script.recorded_searches(
        raw, ResearchOptions(), dense=True
    )
    similar = [s for s in searches if s.kind == "similar"]
    statements = {issue["id"]: issue["question"] for issue in memo["issues"]}
    assert [s.issues for s in similar] == [
        *[(key,) for key in statements],
        (),
    ]
    facts = memo["facts"]["summary"]
    assert plan.facts == facts
    first = similar[0]
    assert first.query.startswith(statements[first.issues[0]])
    assert facts.split()[0] in first.query
    assert similar[-1].query == " ".join(QUESTION.split())
    # Without --dense, nothing is added.
    _, keyword, _ = script.recorded_searches(raw, ResearchOptions())
    assert "similar" not in {s.kind for s in keyword}


def test_searches_after_reading_are_not_replayed(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    trace = json.loads(json.dumps(memo["search_trace"]))
    after = {
        "language": "fr",
        "query": "429 CPP activité lucrative",
        "kind": "after_reading",
        "issues": ["I2"],
    }
    trace["queries"].append(after)
    trace["dropped"].append({**after, "query": "salaire hypothétique"})
    raw = {"language": memo["language"], "search_trace": trace}
    _, searches, dropped = script.recorded_searches(raw, ResearchOptions())
    assert [search_record(s) for s in searches] == memo["search_trace"][
        "queries"
    ]
    assert [search_record(s) for s in dropped] == memo["search_trace"][
        "dropped"
    ]


def test_the_cli_compares_the_dense_leg(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "fake_ports.py").write_text(
        "from research_fixtures import (\n"
        "    FakeCaseLaw,\n"
        "    FakeSimilarCaseLaw,\n"
        "    french_corpus,\n"
        "    semantic_only,\n"
        ")\n\n\n"
        "def keyword():\n"
        "    return FakeCaseLaw(french_corpus())\n\n\n"
        "def both():\n"
        "    corpus = [*french_corpus(), semantic_only()]\n"
        "    port = FakeCaseLaw(corpus)\n"
        "    port.similar = FakeSimilarCaseLaw(\n"
        "        corpus, {'perte de gain': ['AARP_9009_2099']}\n"
        "    ).similar\n"
        "    return port\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    plan = str(PLANS / "G1-crim-detention-compensation.json")
    out = tmp_path / "dense.json"

    assert script.main([plan, plan, "--port", "fake_ports:both"]) == 0
    printed = capsys.readouterr().out
    # One similar search per issue (the plan's seven issues are folded
    # into four), and one for the question.
    assert "(5 similar)" in printed
    assert "total over 2 plans: gold read" in printed
    assert "AARP/9009/2099" in printed

    script.main(
        [plan, "--port", "fake_ports:both", "--no-dense", "--json", str(out)]
    )
    [record] = json.loads(out.read_text(encoding="utf-8"))
    assert record["similar"] == 0
    assert "(0 similar)" in capsys.readouterr().out

    with pytest.raises(SystemExit, match="has no similar"):
        script.main([plan, "--port", "fake_ports:keyword", "--dense"])


def _level_hit(record_key: str, level: str, score: float) -> CaseLawHit:
    return CaseLawHit(
        source="bundesgericht" if level == "federal" else "vd_tc",
        record_key=record_key,
        court="",
        level=level,  # type: ignore[arg-type]
        citation=record_key,
        decision_date=None,
        language="fr",
        title="",
        summary="",
        url="",
        score=score,
    )


def test_a_rank_within_one_search_counts_its_level_only(
    script: ModuleType,
) -> None:
    hits = [
        _level_hit("6B_1/2020", "federal", 1.0),
        _level_hit("CREP 2020/1", "cantonal", 9.0),
        _level_hit("6B_2/2020", "federal", 3.0),
    ]
    assert script.level_rank_of(hits, "docket:6B:1:2020") == 2
    assert script.level_rank_of(hits, "docket:6B:2:2020") == 1
    assert script.level_rank_of(hits, "docket:6B:3:2020") is None


def test_the_best_single_search_rank_and_the_pool_are_reported(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    plan, result = _replayed(script, memo)
    replay = script.score(
        "G1", "plan.json", plan, result, ["ATF 143 IV 339", "ATF 1 I 1"]
    )
    found, missing = replay.gold
    assert found.search_rank == 1
    assert found.search["query"] in {s.query for s in result.searches}
    assert found.pool and found.read
    assert (missing.search_rank, missing.search, missing.pool) == (
        None,
        None,
        False,
    )
    assert replay.gold_pool == 1
    report = script.format_replay(replay)
    assert "1-search  pool  read  cited" in report
    assert "gold read 1/2, in pool 1/2" in report
    assert "found 1/2" in script.format_total([replay])
    assert script.replay_record(replay)["gold_pool"] == 1
    # No decision of the pool states a daily rate: none is read for it.
    assert replay.low_awards == []
    assert "lowest daily rate" not in report


def test_the_decision_read_for_the_lowest_daily_rate_is_reported(
    script: ModuleType,
) -> None:
    replay = script.CaseReplay(
        case="G1",
        plan="plan.json",
        forum_canton="GE",
        searches=1,
        dropped=[],
        gold=[],
        reading=[],
        low_awards=[
            {"citation": "AARP/605/2013", "rate": 100.0, "gold": True}
        ],
    )
    assert (
        "read for the lowest daily rate: AARP/605/2013 (100 a day, gold)"
        in script.format_replay(replay)
    )


def test_the_leading_decisions_read_on_top_of_the_pool_are_reported(
    script: ModuleType,
) -> None:
    replay = script.CaseReplay(
        case="G1",
        plan="plan.json",
        forum_canton="GE",
        searches=1,
        dropped=[],
        gold=[],
        reading=[],
        top_leading=[{"citation": "ATF 146 IV 332", "rank": 3, "gold": True}],
    )
    assert (
        "read as a leading decision ranked on top: ATF 146 IV 332 "
        "(pool rank 3, gold)" in script.format_replay(replay)
    )


def test_a_stored_research_is_rebuilt_from_its_trace(
    script: ModuleType,
    memo: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from lr_research import case_law

    trace = memo["search_trace"]
    raw = {
        "language": memo["language"],
        "search_trace": trace,
        "issues": memo["issues"],
    }
    options = ResearchOptions()
    plan = script.plan_from_trace(raw, options)
    assert plan.forum_canton == "GE"
    assert {issue.id for issue in plan.issues} <= {
        issue["id"] for issue in memo["issues"]
    }
    rebuilt = script.replay(plan, FakeCaseLaw(french_corpus()), options)
    recorded = {
        (s["kind"], s["language"], s["query"])
        for s in trace["queries"] + trace["dropped"]
    }
    replayed = {
        (r["kind"], r["language"], r["query"])
        for r in map(search_record, rebuilt.searches + rebuilt.dropped)
    }
    # The same searches, the forum's rebuilt from the issues' queries.
    assert replayed == recorded
    # A smaller cap drops more of them.
    monkeypatch.setattr(case_law, "MAX_SEARCHES", 3)
    capped = script.replay(plan, FakeCaseLaw(french_corpus()), options)
    keyword = [s for s in capped.searches if s.kind == "keyword"]
    assert len(keyword) == 3 and len(capped.dropped) > len(rebuilt.dropped)
    assert script.plan_from_trace(raw, options, forum=False).forum_canton == ""

    (tmp_path / "fake_port.py").write_text(
        "from research_fixtures import FakeCaseLaw, french_corpus\n\n\n"
        "def build():\n    return FakeCaseLaw(french_corpus())\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "research.json"
    path.write_text(json.dumps({"id": 7, "result": memo}), encoding="utf-8")
    assert (
        script.main(
            [
                str(path),
                "--port",
                "fake_port:build",
                "--rebuild",
                "--case",
                "G1",
            ]
        )
        == 0
    )
    printed = capsys.readouterr().out
    assert printed.startswith("G1 (research.json): ")
    assert " dropped, forum GE, " in printed


def test_a_plan_with_a_partial_search_is_invalid(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Audit 5-F5: the fusion sweeps scored plans whose sub-searches were
    # partial (3 of 11) as if they were whole. The second port built here
    # reports a partial search, as the Django adapter does for failed
    # shards; its warnings are deduplicated for the port's lifetime, so
    # each plan needs a port of its own.
    (tmp_path / "flaky_port.py").write_text(
        "import itertools\n\n"
        "from research_fixtures import FakeCaseLaw, french_corpus\n\n"
        "BUILT = itertools.count()\n"
        "PARTIAL = (\n"
        "    'Some searches of the cantonal courts returned partial '\n"
        "    'results: decisions from them may be missing.'\n"
        ")\n\n\n"
        "class Flaky(FakeCaseLaw):\n"
        "    def __init__(self, partial):\n"
        "        super().__init__(french_corpus())\n"
        "        self.partial = partial\n"
        "        self.warnings = []\n\n"
        "    def search(self, query, **kwargs):\n"
        "        if self.partial and not self.warnings:\n"
        "            self.warnings.append(PARTIAL)\n"
        "        return super().search(query, **kwargs)\n\n\n"
        "def build():\n"
        "    return Flaky(partial=next(BUILT) == 1)\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    plan = str(PLANS / "G1-crim-detention-compensation.json")
    out = tmp_path / "replays.json"

    assert (
        script.main(
            [
                plan,
                plan,
                plan,
                "--port",
                "flaky_port:build",
                "--json",
                str(out),
            ]
        )
        == 0
    )
    printed = capsys.readouterr().out
    assert printed.count("INVALID") == 1
    assert "returned partial results" in printed
    assert "total over 2 plans: gold read" in printed
    assert "1 invalid plan left out" in printed
    records = json.loads(out.read_text(encoding="utf-8"))
    assert [record["valid"] for record in records] == [True, False, True]
    assert records[1]["warnings"] == [
        "Some searches of the cantonal courts returned partial results: "
        "decisions from them may be missing."
    ]


def test_failed_searches_make_a_plan_invalid_in_any_language(
    script: ModuleType,
) -> None:
    from lr_research.case_law import CaseLawResult
    from lr_research.i18n import t

    failed = t("warn.search_failed", "de", failed=2, total=9)
    truncated = t("warn.searches_truncated", "de", kept=40, total=52)
    result = CaseLawResult(
        selected=[],
        ranked=[],
        searches=[],
        sources_searched=[],
        sources_without_results=[],
        warnings=[truncated, failed],
    )

    assert script.search_warnings(FakeCaseLaw([]), result) == [failed]
