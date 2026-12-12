"""Tests of the search after reading, for the issues without a source."""

from __future__ import annotations

import copy

from typing import Any

import pytest

from research_fixtures import (
    ALL_ARTICLES,
    QUESTION,
    READINGS,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    StoredDecision,
    _hit,
    french_corpus,
    plan_response,
    writing_response,
)

from lr_contracts.research import CaseLawHit
from lr_research import ResearchOptions, ResearchPorts, run_research
from lr_research.after_reading import (
    AFTER_READING_MAX_SEARCHES,
    AFTER_READING_MAX_TOKENS,
    AFTER_READING_RESERVE_S,
    AfterReading,
    add_round,
    after_reading_searches,
    issues_without_source,
    parse_after_reading,
    round_outcome,
    unread,
)
from lr_research.case_law import CaseLawResult, Search
from lr_research.llm import SchemaError
from lr_research.model import Candidate, Plan, PlannedIssue, ReadDecision

# A Geneva order on the proof of a sex worker's income: no planned query
# finds it (none of their words is in it), the queries written after the
# reading do.
INCOME_TEXT = """\
Ordonnance fictive de la Chambre pénale de recours.
La recourante exerçait une activité lucrative de travailleuse du sexe, \
déclarée au fisc. Le salaire hypothétique d'une activité lucrative se prouve \
par des pièces comptables ; à défaut, l'autorité statue en équité.
"""
INCOME_QUOTE = (
    "Le salaire hypothétique d'une activité lucrative se prouve par des "
    "pièces comptables"
)
INCOME_QUERIES = [
    "429 CPP activité lucrative travailleuse du sexe",
    "salaire hypothétique pièces comptables",
]


def _income_order(number: int = 9002) -> StoredDecision:
    return StoredDecision(
        _hit(
            "chambre_penale",
            f"ACPR_{number}_2099",
            court="Chambre pénale de recours (GE)",
            level="cantonal",
            citation=f"ACPR/{number}/2099",
            date="2099-04-04",
            language="fr",
            title="Ordonnance fictive : activité lucrative, salaire "
            "hypothétique",
        ),
        INCOME_TEXT,
    )


def _readings(*, i2_sourced: bool = False) -> dict[str, dict[str, Any]]:
    """The fixture's readings, I2 without a source unless ``i2_sourced``.

    The Geneva decision is read for the tort moral only, so that no
    decision read is a source for the loss of earnings (I2); the Geneva
    orders on the proof of income are.
    """
    readings = copy.deepcopy(READINGS)
    if not i2_sourced:
        readings["ACPR/9001/2099"]["issues"] = ["I1"]
    for number in (9002, 9003, 9004):
        readings[f"ACPR/{number}/2099"] = {
            "relevance_level": "high",
            "stance": "favourable",
            "issues": ["I2"],
            "holding": "Le salaire hypothétique se prouve par pièces.",
            "relevance": "Preuve du revenu (I2).",
            "quote": INCOME_QUOTE,
            "amounts": [],
        }
    return readings


def _llm(
    readings: dict[str, dict[str, Any]],
    after: Any = None,
) -> FakeLLM:
    def reading(system: str, user: str) -> dict[str, Any]:
        for citation, reply in readings.items():
            if f"Citation: {citation}" in user:
                return reply
        raise AssertionError("unexpected decision")

    def queries(system: str, user: str) -> dict[str, Any]:
        return {"issues": [{"id": "I2", "queries": {"fr": INCOME_QUERIES}}]}

    return FakeLLM(
        planning=lambda system, user: plan_response(),
        reading=reading,
        writing=writing_response,
        after_reading=after or queries,
    )


def _research(
    llm: FakeLLM,
    corpus: list[StoredDecision],
    options: ResearchOptions | None = None,
    **callbacks: Any,
) -> tuple[dict[str, Any], FakeCaseLaw]:
    port = FakeCaseLaw(corpus)
    memo = run_research(
        QUESTION,
        ResearchPorts(
            case_law=port, statutes=FakeStatutes(ALL_ARTICLES), llm=llm
        ),
        options or ResearchOptions(),
        **callbacks,
    )
    return memo, port


def _kinds(memo: dict[str, Any]) -> list[str]:
    return [query["kind"] for query in memo["search_trace"]["queries"]]


# The round in the pipeline ---------------------------------------------------


def test_an_issue_without_a_source_gets_one_search_round_and_reads() -> None:
    llm = _llm(_readings())
    memo, port = _research(llm, [*french_corpus(), _income_order()])

    calls = llm.stage_calls("after_reading")
    assert len(calls) == 1
    user = calls[0][2]
    issues = user.split("ISSUES WITHOUT A SOURCE")[1].split("DECISIONS READ")
    # Only the issue without a source, with what was searched for it and
    # what the reading taught.
    assert "- I2: Indemnisation de la perte de gain" in issues[0]
    assert "- I1:" not in issues[0] and "- I3:" not in issues[0]
    assert "[fr] 429 CPP perte de gain prostitution revenus" in issues[0]
    assert "Art. 429 al. 1 CPP" in issues[0]
    assert "ACPR/9001/2099" in issues[1]
    assert "Sans pièce sur les revenus" in issues[1]

    # Its queries ran once each, after every planned search, with their
    # kind and issue in the trace; the outcomes stay one per query.
    trace = memo["search_trace"]
    ran = [call[0] for call in port.calls]
    assert ran[-2:] == INCOME_QUERIES
    assert [q for q in trace["queries"] if q["kind"] == "after_reading"] == [
        {
            "language": "fr",
            "query": query,
            "kind": "after_reading",
            "issues": ["I2"],
        }
        for query in INCOME_QUERIES
    ]
    assert _kinds(memo)[-2:] == ["after_reading", "after_reading"]
    assert len(trace["search_outcomes"]) == len(trace["queries"])
    assert [o["hits"] for o in trace["search_outcomes"][-2:]] == [2, 1]
    assert trace["after_reading"] == {
        "outcome": "ran",
        "issues": ["I2"],
        "read": 1,
    }
    assert (
        trace["llm_calls"]["after_reading"]["max_tokens"]
        == AFTER_READING_MAX_TOKENS
    )
    assert trace["llm_calls"]["after_reading"]["retries"] == 0

    # The order found was read with the same checks and is the source of
    # I2 in the memo; the decisions already read were not read again.
    found = {d["citation"]: d for d in memo["case_law"]}
    assert found["ACPR/9002/2099"]["issues"] == ["I2"]
    assert found["ACPR/9002/2099"]["quote"] == INCOME_QUOTE
    reads = [call[2] for call in llm.stage_calls("reading")]
    assert sum("Citation: ACPR/9001/2099" in user for user in reads) == 1
    assert sum("Citation: ACPR/9002/2099" in user for user in reads) == 1
    assert trace["levels"]["cantonal"]["read"] == 3


def test_no_round_when_every_issue_has_a_source() -> None:
    llm = _llm(_readings(i2_sourced=True))
    memo, port = _research(llm, [*french_corpus(), _income_order()])

    assert llm.stage_calls("after_reading") == []
    assert "after_reading" not in _kinds(memo)
    assert not set(INCOME_QUERIES) & {call[0] for call in port.calls}
    assert memo["search_trace"]["after_reading"] == {
        "outcome": "not_needed",
        "issues": [],
        "read": 0,
    }
    assert "after_reading" not in memo["search_trace"]["llm_calls"]
    assert "ACPR/9002/2099" not in {d["citation"] for d in memo["case_law"]}


def test_the_round_can_be_turned_off() -> None:
    llm = _llm(_readings())
    memo, _ = _research(
        llm,
        [*french_corpus(), _income_order()],
        ResearchOptions(after_reading_reads=0),
    )

    assert llm.stage_calls("after_reading") == []
    assert memo["search_trace"]["after_reading"]["outcome"] == "off"
    assert memo["search_trace"]["after_reading"]["issues"] == ["I2"]


def test_no_round_when_the_time_limit_is_near() -> None:
    llm = _llm(_readings())
    memo, _ = _research(
        llm,
        [*french_corpus(), _income_order()],
        ResearchOptions(time_limit_s=AFTER_READING_RESERVE_S),
    )

    assert llm.stage_calls("after_reading") == []
    assert memo["search_trace"]["after_reading"]["outcome"] == "time"


def test_reads_are_capped_per_issue_and_in_all() -> None:
    corpus = [*french_corpus(), *map(_income_order, (9002, 9003, 9004))]
    llm = _llm(_readings())
    memo, _ = _research(llm, corpus)
    # Three orders found for one issue: two are read.
    assert memo["search_trace"]["after_reading"]["read"] == 2

    llm = _llm(_readings())
    memo, _ = _research(llm, corpus, ResearchOptions(after_reading_reads=1))
    assert memo["search_trace"]["after_reading"]["read"] == 1
    orders = {"ACPR/9002/2099", "ACPR/9003/2099", "ACPR/9004/2099"}
    assert len(orders & {d["citation"] for d in memo["case_law"]}) == 1


def test_a_failed_call_leaves_the_research_as_it_was() -> None:
    def broken(system: str, user: str) -> dict[str, Any]:
        raise TimeoutError("the model did not answer")

    llm = _llm(_readings(), after=broken)
    memo, _ = _research(llm, [*french_corpus(), _income_order()])

    assert memo["search_trace"]["after_reading"] == {
        "outcome": "failed:TimeoutError",
        "issues": ["I2"],
        "read": 0,
    }
    assert "after_reading" not in _kinds(memo)
    assert "ACPR/9002/2099" not in {d["citation"] for d in memo["case_law"]}
    assert memo["case_law"]


def test_queries_without_new_decisions_read_nothing() -> None:
    def known(system: str, user: str) -> dict[str, Any]:
        # Finds only decisions read already.
        return {"issues": [{"id": "I2", "queries": {"fr": ["prostitution"]}}]}

    llm = _llm(_readings(), after=known)
    memo, _ = _research(llm, [*french_corpus(), _income_order()])

    assert memo["search_trace"]["after_reading"]["outcome"] == "ran"
    assert memo["search_trace"]["after_reading"]["read"] == 0
    assert _kinds(memo)[-1] == "after_reading"
    reads = [call[2] for call in llm.stage_calls("reading")]
    assert sum("Citation: ACPR/9001/2099" in user for user in reads) == 1


def test_progress_stays_monotonic_and_snapshots_show_the_new_reads() -> None:
    seen: list[tuple[str, int]] = []
    snapshots: list[dict[str, Any]] = []
    llm = _llm(_readings())
    _research(
        llm,
        [*french_corpus(), _income_order()],
        on_progress=lambda stage, percent, message: seen.append(
            (stage, percent)
        ),
        on_snapshot=snapshots.append,
    )

    percents = [percent for _, percent in seen]
    assert percents == sorted(percents)
    assert ("reading", 75) in seen
    reading = [p for stage, p in seen if stage == "reading"]
    assert max(reading) < 80
    last = snapshots[-1]
    citations = {d["citation"] for d in last["decisions"]}
    assert "ACPR/9002/2099" in citations


# Its parts -------------------------------------------------------------------


def _plan() -> Plan:
    return Plan(
        language="fr",
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue("I1", "Tort moral"),
            PlannedIssue("I2", "Perte de gain"),
            PlannedIssue("I3", "Réduction"),
        ],
        procedure=[],
        evidence=[],
    )


def _case(
    key: str,
    *,
    source: str = "bundesgericht",
    citation: str = "",
    level: str = "federal",
    issues: tuple[str, ...] = ("I2",),
    twin: CaseLawHit | None = None,
) -> Candidate:
    return Candidate(
        hit=CaseLawHit(
            source=source,
            record_key=key,
            court="",
            level=level,  # type: ignore[arg-type]
            citation=citation or key,
            decision_date="2020-01-01",
            language="fr",
            title="",
            summary="",
            url="",
            score=1.0,
            canton="GE" if level == "cantonal" else "",
        ),
        order=0,
        issues=list(issues),
        twin=twin,
    )


def _read(
    candidate: Candidate,
    *,
    level: str = "high",
    issues: tuple[str, ...] = ("I1",),
    ok: bool = True,
) -> ReadDecision:
    return ReadDecision(
        candidate=candidate,
        ok=ok,
        holding="",
        relevance="",
        relevance_level=level,
        stance="neutral",
        pinpoint="",
        quote="",
        quote_verified=False,
        amounts=[],
        issues=list(issues),
        source_text="",
    )


def test_a_source_is_a_successful_read_judged_relevant() -> None:
    plan = _plan()
    reads = [
        _read(_case("6B_1/2020"), level="high", issues=("I1",)),
        _read(_case("6B_2/2020"), level="medium", issues=("I3",)),
        _read(_case("6B_3/2020"), level="low", issues=("I2",)),
    ]
    assert issues_without_source(plan, reads) == ["I2"]
    assert issues_without_source(
        plan, [*reads, _read(_case("6B_4/2020"), level="none", issues=("I2",))]
    ) == ["I2"]
    assert issues_without_source(
        plan, [*reads, _read(_case("6B_5/2020"), ok=False, issues=("I2",))]
    ) == ["I2"]
    assert (
        issues_without_source(
            plan, [*reads, _read(_case("6B_6/2020"), issues=("I2",))]
        )
        == []
    )
    # The readings themselves are left as they were.
    assert [read.issues for read in reads] == [["I1"], ["I3"], ["I2"]]


@pytest.mark.parametrize(
    ("max_reads", "missing", "elapsed", "limit", "expected"),
    [
        (0, ["I2"], 0.0, None, "off"),
        (4, [], 0.0, None, "not_needed"),
        (4, ["I2"], 100.0, 100.0 + AFTER_READING_RESERVE_S - 1, "time"),
        (4, ["I2"], 100.0, 100.0 + AFTER_READING_RESERVE_S, ""),
        (4, ["I2"], 5000.0, None, ""),
        (4, ["I2"], 5000.0, 0, ""),
    ],
)
def test_round_outcome(
    max_reads: int,
    missing: list[str],
    elapsed: float,
    limit: float | None,
    expected: str,
) -> None:
    assert (
        round_outcome(
            max_reads=max_reads,
            missing=missing,
            elapsed_s=elapsed,
            time_limit_s=limit,
        )
        == expected
    )


def test_the_reply_keeps_two_queries_per_issue_and_language() -> None:
    value = {
        "issues": [
            {
                "id": "I2",
                "queries": {
                    "fr": [
                        '"perte de gain" AND preuve',
                        "Perte de gain preuve",
                        "revenu hypothétique",
                        "troisième requête",
                    ],
                    "de": "Erwerbsausfall Beweis",
                    "en": ["loss of earnings"],
                },
            },
            {"id": "I9", "queries": {"fr": ["autre"]}},
            "not an object",
        ]
    }
    assert parse_after_reading(value, ["I2", "I3"], ["fr", "de"]) == {
        "I2": {
            "fr": ["perte de gain preuve", "revenu hypothétique"],
            "de": ["Erwerbsausfall Beweis"],
        }
    }
    with pytest.raises(SchemaError):
        parse_after_reading({"issues": {}}, ["I2"], ["fr"])


def test_searches_put_first_queries_first_and_skip_queries_run() -> None:
    queries = {
        "I2": {
            "fr": ["perte de gain prostitution", "salaire hypothétique"],
            "de": ["Erwerbsausfall Prostitution"],
        },
        "I3": {"fr": ["faute du prévenu réduction"]},
    }
    ran = [
        # The same words, inflected: not run again.
        Search("fr", "pertes de gains prostitution", None, ("I2",), False),
        # A semantic search does not count.
        Search(
            "fr",
            "faute du prévenu réduction",
            None,
            ("I3",),
            False,
            kind="similar",
        ),
    ]
    searches, dropped = after_reading_searches(
        queries,
        ["I2", "I3"],
        ["fr", "de"],
        ran=ran,
        sources=("atf",),
        language="fr",
    )
    assert dropped == []
    assert [(s.language, s.query, s.issues) for s in searches] == [
        ("fr", "faute du prévenu réduction", ("I3",)),
        ("de", "Erwerbsausfall Prostitution", ("I2",)),
        ("fr", "salaire hypothétique", ("I2",)),
    ]
    assert {s.kind for s in searches} == {"after_reading"}
    assert {s.sources for s in searches} == {("atf",)}
    assert not any(s.adverse for s in searches)


def test_searches_are_capped() -> None:
    words = iter(f"terme{n} mot{n}" for n in range(100))
    issues = [f"I{n}" for n in range(1, 6)]
    queries = {
        issue: {
            "fr": [next(words), next(words)],
            "de": [next(words), next(words)],
        }
        for issue in issues
    }
    searches, dropped = after_reading_searches(
        queries, issues, ["fr", "de"], ran=[], sources=None, language="fr"
    )
    assert len(searches) == AFTER_READING_MAX_SEARCHES
    assert len(dropped) == 20 - AFTER_READING_MAX_SEARCHES
    # Every issue's first queries run before any second one.
    assert {s.query for s in searches} >= {
        queries[issue][lang][0] for issue in issues for lang in ("fr", "de")
    }


def test_decisions_read_are_not_found_again() -> None:
    atf = _case("ATF_146_IV_231", source="atf", citation="ATF 146 IV 231")
    geneva = _case(
        "ACPR_1_2020",
        source="chambre_penale",
        citation="ACPR/1/2020",
        level="cantonal",
    )
    reads = [_read(atf), _read(geneva)]
    fresh = _case("6B_7/2020")
    candidates = [
        _case("ATF_146_IV_231", source="atf", citation="ATF 146 IV 231"),
        # Another source's copy, by the decision's number.
        _case(
            "GE_CJ_ACPR_1_2020",
            source="ge_cj_007",
            citation="ACPR/1/2020",
            level="cantonal",
        ),
        # A docket whose ATF was read: found with it as its twin.
        _case("6B_8/2020", twin=atf.hit),
        fresh,
    ]
    assert unread(candidates, reads) == [fresh]


def test_add_round_records_the_searches_before_the_semantic_ones() -> None:
    planned = Search("fr", "tort moral", None, ("I1",), False)
    similar = Search("fr", "texte", None, ("I1",), False, kind="similar")
    known = _case("6B_1/2020", issues=("I1",))
    result = CaseLawResult(
        selected=[],
        ranked=[known],
        searches=[planned, similar],
        sources_searched=[],
        sources_without_results=[],
        warnings=[],
        dropped=[],
        results=[[known.hit], []],
        outcomes=[{"hits": 1}, {"hits": 0}],
    )
    again = _case("6B_1/2020", issues=("I2",))
    new = _case("6B_2/2020", issues=("I2",))
    search = Search(
        "fr", "perte de gain", None, ("I2",), False, kind="after_reading"
    )
    left_out = Search(
        "de", "Erwerbsausfall", None, ("I2",), False, kind="after_reading"
    )
    round_ = AfterReading(
        "ran",
        issues=["I2"],
        searches=[search],
        dropped=[left_out],
        results=[[again.hit, new.hit]],
        outcomes=[{"hits": 2}],
        found=[again, new],
        selected=[again, new],
    )
    add_round(result, round_)

    assert result.searches == [planned, search, similar]
    assert result.outcomes == [{"hits": 1}, {"hits": 2}, {"hits": 0}]
    assert result.results[1] == [again.hit, new.hit]
    assert result.dropped == [left_out]
    # A decision found again is one candidate, with the round's issue.
    assert result.ranked == [known, new]
    assert known.issues == ["I1", "I2"]
    assert new.order == 1
    assert result.selected == [known, new]
    assert round_.selected == [known, new]
