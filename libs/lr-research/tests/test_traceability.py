"""The memo's ``search_trace`` records what failed open (audit Lot 3).

The validated plan and what its caps left out (1-F5, 1-F10), the statutes
the cap cut, each search's partial shards and retries (2-F5, 2-F9), who
chose the decisions read (3-R6), the planner's and writer's repair retries
and truncations (4-W4) and the reader's amounts before the cap.
"""

from __future__ import annotations

from typing import Any

import pytest

from research_fixtures import (
    ALL_ARTICLES,
    ART_5_CEDH,
    ART_429,
    ART_430,
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    french_corpus,
    plan_response,
    reading_response,
    writing_response,
)

from lr_contracts.research import (
    CaseLawHit,
    CaseLawHits,
    ReplyTruncated,
    SearchReport,
)
from lr_research import (
    ResearchOptions,
    ResearchPorts,
    run_research,
)
from lr_research import statutes as statutes_stage
from lr_research.case_law import Search, run_searches
from lr_research.llm import CallTrace, SchemaError, call_json
from lr_research.memo import plan_record
from lr_research.mentions import is_queried, named_articles
from lr_research.model import Plan, PlannedBasis, PlannedIssue
from lr_research.planning import MAX_BASES_PER_ISSUE, validate_plan
from lr_research.statutes import resolve_statutes
from lr_research.writing import WRITE_MAX_TOKENS


def _plan(*issues: PlannedIssue) -> Plan:
    return Plan("fr", "", "", [], [], list(issues), [], [])


# 1-F5 / 1-F10: what the plan's validation leaves out ---------------------


def test_validate_plan_records_what_it_leaves_out() -> None:
    # 1-F5: a basis beyond the cap of 12 (G4's thirteenth basis was art.
    # 321 al. 2 CPC: since S7 the queried one stays and another goes);
    # 1-F10: a language name as a key, a Swiss date and a canton's name were
    # dropped without a trace.
    bases = [f"art. {n} CPC" for n in range(300, 312)]
    plan = validate_plan(
        {
            "language": "fr",
            "forum_canton": "Genève",
            "regime_changes": [{"act": "CPC", "since": "01.01.2011"}],
            "issues": [
                {
                    "question": "Délai de recours",
                    "legal_bases": [*bases, "art. 321 al. 2 CPC"],
                    "queries": {
                        "fr": ["321 CPC délai recours"],
                        "german": ["Art. 321 Abs. 2 ZPO Frist"],
                    },
                }
            ],
        },
        query_languages=["fr", "de"],
        fallback_language="fr",
    )

    assert len(plan.issues[0].bases) == MAX_BASES_PER_ISSUE
    assert plan.regime_changes == []
    assert plan.dropped == [
        {
            "kind": "query",
            "value": "Art. 321 Abs. 2 ZPO Frist",
            "reason": "unknown_language",
            "issue": "I1",
            "language": "german",
        },
        {
            "kind": "basis",
            "value": "art. 311 CPC",
            "reason": "cap",
            "issue": "I1",
        },
        {
            "kind": "regime_change",
            "value": "CPC 01.01.2011",
            "reason": "invalid",
        },
        {"kind": "forum_canton", "value": "Genève", "reason": "not_a_canton"},
    ]


def test_validate_plan_records_the_folded_issues() -> None:
    plan = validate_plan(
        {
            "language": "fr",
            "issues": [
                {"question": f"Question {n}", "queries": {"fr": [f"q {n}"]}}
                for n in range(1, 6)
            ],
        },
        query_languages=["fr"],
        fallback_language="fr",
    )

    assert len(plan.issues) == 4
    assert {
        "kind": "issue",
        "value": "Question 5",
        "reason": "folded",
        "issue": "I4",
        "into": "I4",
    } in plan.dropped


# Which bases the planner's queries name ------------------------------------


@pytest.mark.parametrize(
    ("query", "named"),
    [
        ("Art. 321 Abs. 2 ZPO Berufung", {("cpc", "321")}),
        ("429 CPP tort moral détention", {("cpp", "429")}),
        ("Beschwerde 319 ZPO Frist", {("cpc", "319")}),
        ("tort moral 49 CO 429 CPP", {("co", "49"), ("cpp", "429")}),
        ("art. 29 Cst. droit d'être entendu", {("cst", "29")}),
        # A year before an act is not an article.
        ("détention dès 2011 CPP", set()),
        ("Switzerland Article 5 § 5 compensation", set()),
    ],
)
def test_named_articles_reads_the_planner_query_forms(
    query: str, named: set[tuple[str, str]]
) -> None:
    assert named_articles([query]) == named


def test_plan_record_marks_the_queried_bases() -> None:
    queried = named_articles(["Art. 321 Abs. 2 ZPO Beschwerde Frist"])
    assert is_queried("art. 321 al. 2 CPC", queried)
    assert not is_queried("art. 311 CPC", queried)

    issue = PlannedIssue(
        "I1",
        "Recours",
        bases=[
            PlannedBasis("art. 321 al. 2 CPC", "Délai."),
            PlannedBasis(
                "art. 145 CPC", "Féries.", added=True, procedural=True
            ),
        ],
        queries={"de": ["Art. 321 Abs. 2 ZPO Beschwerde Frist"]},
    )
    plan = _plan(issue)
    plan.dropped = [{"kind": "basis", "value": "art. 1 CPC", "reason": "cap"}]

    record = plan_record(plan)

    assert record["dropped"] == plan.dropped
    assert record["issues"][0]["bases"] == [
        {
            "reference": "art. 321 al. 2 CPC",
            "queried": True,
            "added": False,
            "procedural": False,
            "requested": False,
        },
        {
            "reference": "art. 145 CPC",
            "queried": False,
            "added": True,
            "procedural": True,
            "requested": False,
        },
    ]
    assert record["issues"][0]["queries"] == issue.queries
    assert record["issues"][0]["queries"] is not issue.queries


def test_the_statutes_cut_by_the_cap_are_named(monkeypatch: Any) -> None:
    monkeypatch.setattr(statutes_stage, "MAX_STATUTES", 2)
    plan = _plan(
        PlannedIssue(
            "I1",
            "Tort moral",
            bases=[
                PlannedBasis("art. 429 al. 1 let. c CPP", ""),
                PlannedBasis("art. 430 al. 1 let. a CPP", ""),
                PlannedBasis("art. 5 par. 5 CEDH", ""),
            ],
        )
    )

    result = resolve_statutes(
        plan,
        FakeStatutes([ART_429, ART_430, ART_5_CEDH]),
        languages=["fr"],
        on_step=lambda done, total: None,
    )

    # The acts take turns: art. 429 CPP, art. 5 CEDH, then art. 430 CPP.
    assert result.cut == ["Art. 430 al. 1 let. a CPP"]


# 4-W4: the model call's repair retry and truncation -------------------------


class _ScriptedLLM:
    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.max_tokens: list[int | None] = []

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int | None = None,
        **_: Any,
    ) -> Any:
        self.max_tokens.append(max_tokens)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def complete_text(self, **_: Any) -> str:
        raise AssertionError


def _answer(raw: dict[str, Any]) -> int:
    if "answer" not in raw:
        raise SchemaError('"answer" is missing')
    return int(raw["answer"])


def test_call_json_traces_a_truncated_reply_and_its_retry() -> None:
    llm = _ScriptedLLM(ReplyTruncated("cut off"), {"answer": 2})
    trace = CallTrace()

    assert (
        call_json(
            llm,
            system="s",
            user="u",
            validate=_answer,
            max_tokens=10000,
            trace=trace,
        )
        == 2
    )

    assert llm.max_tokens == [10000, 15000]
    assert trace.record() == {
        "max_tokens": 10000,
        "retry_max_tokens": 15000,
        "retries": 1,
        "truncated": 1,
        "error": "ReplyTruncated",
        "reply_chars": len('{"answer": 2}'),
    }


def test_call_json_traces_a_usable_first_reply() -> None:
    trace = CallTrace()
    call_json(
        _ScriptedLLM({"answer": 1}),
        system="s",
        user="u",
        validate=_answer,
        trace=trace,
    )
    assert (trace.retries, trace.truncated, trace.error) == (0, 0, "")


# 2-F5 / 2-F9: each search's partial shards and retries ----------------------


class _ReportingCaseLaw(FakeCaseLaw):
    """Reports partial shards and a retry for one query."""

    def __init__(self, partial: str, **kwargs: Any) -> None:
        super().__init__(french_corpus(), **kwargs)
        self.partial = partial

    def search(self, query: str, **kwargs: Any) -> list[CaseLawHit]:
        hits = super().search(query, **kwargs)
        if query != self.partial:
            return hits
        return CaseLawHits(
            hits,
            SearchReport(
                failed_shards=2,
                total_shards=6,
                retried=1,
                failed_levels=("international",),
            ),
        )


def _search(query: str) -> Search:
    return Search("fr", query, None, ("I1",), False)


def test_run_searches_records_each_search_outcome() -> None:
    partial, failing = "tort moral détention", "perte de gain revenus"
    plan = _plan(PlannedIssue("I1", "Tort moral"))
    searches = [_search(partial), _search(failing), _search("indemnité")]

    result = run_searches(
        plan,
        searches,
        _ReportingCaseLaw(partial, failing_queries=[failing]),
        dropped=[],
        sources=None,
        max_decisions=4,
        per_level_min=0,
        max_workers=2,
        on_step=lambda done, total: None,
    )

    first, second, third = result.outcomes
    assert first == {
        "hits": len(result.results[0]),
        "failed": False,
        "failed_shards": 2,
        "total_shards": 6,
        "retried": 1,
        "failed_levels": ["international"],
    }
    assert first["hits"] > 0
    assert second == {
        "hits": 0,
        "failed": True,
        "failed_shards": 0,
        "total_shards": 0,
        "retried": 0,
        "failed_levels": [],
    }
    assert third["failed"] is False and third["failed_shards"] == 0
    # The hits are kept as plain lists, the report beside them.
    assert type(result.results[0]) is list


# The whole trace, through the pipeline --------------------------------------


class _FailingChooser:
    """The fake model, failing the choice of the decisions to read."""

    def __init__(self, llm: FakeLLM) -> None:
        self.llm = llm

    def complete_json(self, *, system: str, user: str, **kwargs: Any) -> Any:
        try:
            FakeLLM.stage_of(system)
        except AssertionError:
            raise RuntimeError("quota") from None
        return self.llm.complete_json(system=system, user=user, **kwargs)

    def complete_text(self, **_: Any) -> str:
        raise AssertionError


def _research(
    *, max_decisions: int, writer: Any = writing_response
) -> dict[str, Any]:
    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writer,
    )
    return run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(french_corpus()),
            statutes=FakeStatutes(list(ALL_ARTICLES)),
            llm=_FailingChooser(llm),
        ),
        ResearchOptions(max_decisions=max_decisions, context_tokens=128000),
    )


def test_the_memo_traces_the_plan_searches_chooser_and_model_calls() -> None:
    cut: list[int] = []

    def writer(system: str, user: str) -> dict[str, Any]:
        if not cut:
            cut.append(1)
            raise ReplyTruncated("cut off")
        return writing_response(system, user)

    memo = _research(max_decisions=12, writer=writer)
    trace = memo["search_trace"]

    issues = [issue["id"] for issue in trace["plan"]["issues"]]
    assert issues[:2] == ["I1", "I2"]
    bases = {
        basis["reference"]: basis
        for issue in trace["plan"]["issues"]
        for basis in issue["bases"]
    }
    assert bases["art. 429 al. 1 let. c CPP"]["queried"] is True
    assert bases["art. 431 al. 2 CPP"]["queried"] is False
    assert trace["plan"]["dropped"] == []
    assert len(trace["search_outcomes"]) == len(trace["queries"]) + len(
        trace["similar"]
    )
    assert all(not outcome["failed"] for outcome in trace["search_outcomes"])
    assert trace["statutes_cut"] == []
    # Twelve decisions to read and fewer found: nothing to choose.
    assert trace["chooser"] == "ranking"
    writing = trace["llm_calls"]["writing"]
    assert writing["max_tokens"] == WRITE_MAX_TOKENS == 14000
    assert (writing["retries"], writing["truncated"]) == (1, 1)
    assert writing["error"] == "ReplyTruncated"
    assert writing["retry_max_tokens"] == 21000
    assert trace["llm_calls"]["planning"]["retries"] == 0
    amounts = {row["citation"]: row for row in trace["reader_amounts"]}
    assert (
        amounts["ATF 143 IV 339"]["found"]
        >= amounts["ATF 143 IV 339"]["kept"]
        > 0
    )


def test_a_failed_choice_is_traced_and_warned() -> None:
    memo = _research(max_decisions=5)

    assert memo["search_trace"]["chooser"] == "fallback:RuntimeError"
    assert (
        "Le choix des décisions à lire par le modèle a échoué : les "
        "décisions lues sont celles du classement de la recherche."
    ) in memo["verification"]["warnings"]
