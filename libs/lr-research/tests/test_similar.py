"""Tests of the dense leg of the case-law stage (similar-decision search)."""

from __future__ import annotations

import logging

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

from lr_contracts.research import SimilarCaseLawPort
from lr_research import ResearchOptions, ResearchPorts, case_law, run_research
from lr_research.case_law import (
    SEARCH_SIZE,
    SIMILAR_FACTS_CHARS,
    CaseLawResult,
    Search,
    SearchUnavailable,
    run_searches,
    search_case_law,
    search_from_record,
    search_record,
    similar_searches,
)
from lr_research.model import Plan
from lr_research.planning import validate_plan

SEMANTIC = "AARP_9009_2099"
# The second issue (loss of earnings) is "close in meaning" to the decision
# that shares no word with the planned queries.
MATCHES = {"perte de gain": [SEMANTIC]}


def _plan() -> Plan:
    return validate_plan(
        plan_response(),
        query_languages=["fr", "de", "it"],
        fallback_language="fr",
    )


def _corpus() -> list[StoredDecision]:
    return [*french_corpus(), semantic_only()]


def _stage(
    similar: FakeSimilarCaseLaw | None,
    *,
    case_law_port: FakeCaseLaw | None = None,
    max_decisions: int = 12,
    steps: list[tuple[int, int]] | None = None,
) -> CaseLawResult:
    recorded = steps if steps is not None else []
    return search_case_law(
        _plan(),
        case_law_port or FakeCaseLaw(_corpus()),
        languages=["fr", "de", "it"],
        sources=None,
        include_international=True,
        max_decisions=max_decisions,
        per_level_min=2,
        max_workers=4,
        on_step=lambda done, total: recorded.append((done, total)),
        question=QUESTION,
        similar_port=similar,
    )


def test_one_similar_search_per_issue_and_one_for_the_question() -> None:
    plan = _plan()
    searches = similar_searches(plan, QUESTION, sources=("atf", "ge_tp"))
    assert [s.issues for s in searches] == [("I1",), ("I2",), ("I3",), ()]
    assert {s.kind for s in searches} == {"similar"}
    assert {s.language for s in searches} == {"fr"}
    assert {s.sources for s in searches} == {("atf", "ge_tp")}
    for search, issue in zip(searches, plan.issues, strict=False):
        # The issue's statement, then the facts as stated.
        assert search.query == f"{issue.question} {plan.facts}"
    assert searches[-1].query == QUESTION


def test_similar_texts_are_cut_at_a_word() -> None:
    plan = _plan()
    plan.facts = "faits " * 1000
    plan.issues = plan.issues[:1]
    [issue, whole] = similar_searches(plan, "question " * 1000, sources=None)
    statement = plan.issues[0].question
    facts = issue.query[len(statement) + 1 :]
    assert len(facts) <= SIMILAR_FACTS_CHARS
    assert facts.split() == ["faits"] * len(facts.split())
    assert len(whole.query) <= case_law.SIMILAR_TEXT_CHARS
    assert whole.query.endswith("question")


def test_issues_with_the_same_text_share_one_search() -> None:
    plan = _plan()
    plan.issues[1].question = plan.issues[0].question
    searches = similar_searches(plan, "", sources=None)
    assert [s.issues for s in searches] == [("I1", "I2"), ("I3",)]


def test_the_similar_searches_run_in_one_call_beside_the_keywords() -> None:
    similar = FakeSimilarCaseLaw(_corpus(), MATCHES)
    steps: list[tuple[int, int]] = []
    result = _stage(similar, steps=steps)
    [(texts, languages, sources, size)] = similar.calls
    assert len(texts) == 4
    assert texts[-1] == QUESTION
    # The Swiss query languages, and English with the ECHR.
    assert languages == ("fr", "de", "it", "en")
    assert sources is None
    assert size == SEARCH_SIZE
    kinds = [s.kind for s in result.searches]
    assert kinds[-4:] == ["similar"] * 4
    assert "similar" not in kinds[:-4]
    # One progress step for the whole dense leg.
    keyword = len(result.searches) - 4
    assert steps[-1] == (keyword + 1, keyword + 1)


def test_a_decision_found_only_by_meaning_is_ranked_for_its_issue() -> None:
    without = _stage(None)
    assert SEMANTIC not in {c.hit.record_key for c in without.ranked}

    result = _stage(FakeSimilarCaseLaw(_corpus(), MATCHES))
    [found] = [c for c in result.ranked if c.hit.record_key == SEMANTIC]
    # First of its court level in one search: what a keyword search gives.
    assert found.contributions == [1.0]
    assert found.issues == ["I2"]
    assert found.strong_issues == ["I2"]
    assert found.best_rank == 0
    # The reader is shown the closest passage, and looks for no query term
    # of the similar text.
    assert found.passages == [
        "La requérante, travailleuse du sexe, fut incarcérée cent trente "
        "jours ; la"
    ]
    assert found.queries == []
    assert SEMANTIC in {c.hit.record_key for c in result.selected}


def test_the_similar_weight_scales_the_contribution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(case_law, "SIMILAR_WEIGHT", 0.5)
    result = _stage(FakeSimilarCaseLaw(_corpus(), MATCHES))
    [found] = [c for c in result.ranked if c.hit.record_key == SEMANTIC]
    assert found.contributions == [0.5]


def test_decisions_found_both_ways_keep_their_keyword_queries() -> None:
    atf = "ATF_143_IV_339"
    keyword_only = _stage(None)
    result = _stage(FakeSimilarCaseLaw(_corpus(), {"tort moral": [atf]}))
    [before] = [c for c in keyword_only.ranked if c.hit.record_key == atf]
    [after] = [c for c in result.ranked if c.hit.record_key == atf]
    assert after.queries == before.queries
    assert len(after.contributions) == len(before.contributions) + 1


@pytest.mark.parametrize(
    "similar",
    [
        FakeSimilarCaseLaw(_corpus(), MATCHES, fail=True),
        # An answer that skips a text is not trusted.
        FakeSimilarCaseLaw(_corpus(), MATCHES, drop_last=True),
    ],
)
def test_the_dense_leg_fails_open(
    similar: FakeSimilarCaseLaw, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="lr_research.case_law")
    keyword_only = _stage(None)
    result = _stage(similar)
    assert similar.calls
    assert [c.key for c in result.ranked] == [
        c.key for c in keyword_only.ranked
    ]
    assert [c.key for c in result.selected] == [
        c.key for c in keyword_only.selected
    ]
    assert result.warnings == keyword_only.warnings
    assert "Similar-decision search failed" in caplog.text
    # Only the error's type is logged, never the texts.
    assert "prostitu" not in caplog.text
    assert "unavailable" not in caplog.text


def test_keyword_searches_all_failing_is_still_an_outage() -> None:
    similar = FakeSimilarCaseLaw(_corpus(), MATCHES)
    with pytest.raises(SearchUnavailable):
        _stage(similar, case_law_port=FakeCaseLaw(_corpus(), fail_all=True))


def test_similar_searches_need_a_port() -> None:
    plan = _plan()
    searches = similar_searches(plan, QUESTION, sources=None)
    keyword = Search("fr", "429 CPP tort moral", None, ("I1",), False)
    result = run_searches(
        plan,
        [keyword, *searches],
        FakeCaseLaw(_corpus()),
        dropped=[],
        sources=None,
        max_decisions=4,
        per_level_min=1,
        max_workers=2,
        on_step=lambda done, total: None,
    )
    assert result.searches == [keyword]


def test_traced_similar_searches_rebuild_the_same_searches() -> None:
    sources = ("atf", "chambre_penale")
    for search in similar_searches(_plan(), QUESTION, sources=sources):
        record = search_record(search)
        assert record["kind"] == "similar"
        assert (
            search_from_record(record, sources=sources, forum_canton="GE")
            == search
        )


def test_the_fake_is_a_similar_port() -> None:
    assert isinstance(FakeSimilarCaseLaw([], {}), SimilarCaseLawPort)


def _research(similar: FakeSimilarCaseLaw | None) -> dict[str, Any]:
    def reading(system: str, user: str) -> dict[str, Any]:
        if "Citation: AARP/9009/2099" in user:
            return {
                "relevance_level": "medium",
                "stance": "favourable",
                "issues": ["I2"],
                "holding": "Indemnité allouée après une incarcération.",
                "relevance": "Cas proche (I2).",
                "quote": "",
                "amounts": [],
            }
        return reading_response(system, user)

    llm = FakeLLM(
        planning=lambda system, user: plan_response(),
        reading=reading,
        writing=writing_response,
    )
    return run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(_corpus()),
            statutes=FakeStatutes(ALL_ARTICLES),
            llm=llm,
            similar_case_law=similar,
        ),
        ResearchOptions(),
    )


def test_the_memo_traces_the_similar_searches_apart() -> None:
    similar = FakeSimilarCaseLaw(_corpus(), MATCHES)
    memo = _research(similar)
    trace = memo["search_trace"]
    assert len(similar.calls) == 1
    assert [record["issues"] for record in trace["similar"]] == [
        ["I1"],
        ["I2"],
        ["I3"],
        [],
    ]
    assert {record["kind"] for record in trace["similar"]} == {"similar"}
    assert "similar" not in {record["kind"] for record in trace["queries"]}
    assert "AARP/9009/2099" in {d["citation"] for d in memo["case_law"]}


def test_without_the_dense_leg_the_memo_traces_no_similar_search() -> None:
    memo = _research(None)
    assert memo["search_trace"]["similar"] == []
    assert "AARP/9009/2099" not in {d["citation"] for d in memo["case_law"]}
