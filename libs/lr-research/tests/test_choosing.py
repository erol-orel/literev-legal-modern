"""Choosing the decisions to read with the model (``lr_research.choosing``)."""

from __future__ import annotations

import re
import threading

from typing import Any

import pytest

from lr_contracts.research import CaseLawHit
from lr_research import choosing
from lr_research.case_law import FORUM_MIN
from lr_research.choosing import (
    choose_decisions,
    chooser_pool,
    keep_authorities,
    keep_forum,
    parse_pick,
)
from lr_research.llm import SchemaError
from lr_research.model import Candidate, Plan, PlannedIssue
from lr_research.prompts import choosing_messages


def _candidate(index: int) -> Candidate:
    hit = CaseLawHit(
        source="atf",
        record_key=f"k{index}",
        court="Tribunal fédéral",
        level="federal",
        citation=f"ATF 1{index:02d} IV {index}",
        decision_date="2020-01-01",
        language="fr",
        title=f"Titre {index}",
        summary="",
        url="",
        score=1.0,
        passages=(f"passage {index}",),
    )
    return Candidate(hit=hit, order=index)


def _local(index: int, forum_score: float) -> Candidate:
    """A Geneva decision found by the forum's searches alone."""
    hit = CaseLawHit(
        source="chambre_penale",
        record_key=f"ge{index}",
        court="Chambre pénale d'appel et de révision",
        level="cantonal",
        citation=f"AARP/{index}/2021",
        decision_date="2021-01-01",
        language="fr",
        title=f"Arrêt {index}",
        summary="",
        url="",
        score=1.0,
        canton="GE",
    )
    return Candidate(hit=hit, order=100 + index, forum_score=forum_score)


def _plan() -> Plan:
    return Plan(
        language="fr",
        title="t",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[PlannedIssue(id="I1", question="Tort moral ?")],
        procedure=[],
        evidence=[],
        forum_canton="GE",
    )


class _LLM:
    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, *, system: str, user: str, **_: Any) -> Any:
        self.calls.append((system, user))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def complete_text(self, **_: Any) -> str:
        raise AssertionError


RANKED = [_candidate(i) for i in range(8)]
SELECTED = RANKED[:3]


@pytest.fixture(autouse=True)
def _one_pass(monkeypatch: Any) -> None:
    # One pass unless a test says otherwise: each reply is one pass's.
    monkeypatch.setattr(choosing, "CHOOSING_PASSES", 1)


class _OrderedLLM:
    """Picks the decisions it is told to, whatever the order shown: reads
    the ``[cN]`` id of each record key in the prompt."""

    def __init__(self, *picks: list[str] | Exception) -> None:
        self.picks = list(picks)
        self.users: list[str] = []
        self.lock = threading.Lock()

    def complete_json(self, *, system: str, user: str, **_: Any) -> Any:
        with self.lock:
            self.users.append(user)
            pick = self.picks.pop(0)
        if isinstance(pick, Exception):
            raise pick
        ids = {}
        for match in re.finditer(r"\[(c\d+)\][^\n]*?ATF 1(\d\d) IV", user):
            ids[f"k{int(match.group(2))}"] = match.group(1)
        return {"pick": [ids[key] for key in pick]}

    def complete_text(self, **_: Any) -> str:
        raise AssertionError


def test_the_passes_see_the_pool_in_other_orders() -> None:
    candidates = RANKED[:4]
    orders = choosing.pass_orders(candidates, 3)
    assert orders[0] == [0, 1, 2, 3]
    assert orders[1] == [3, 2, 1, 0]
    assert sorted(orders[2]) == [0, 1, 2, 3]
    assert choosing.pass_orders(candidates, 1) == [[0, 1, 2, 3]]
    assert len(choosing.pass_orders(candidates, 5)) == 5


def test_the_decisions_most_passes_pick_come_first() -> None:
    # 1 and 5: three passes; then 3 (place 1), 2 and 7 (place 2).
    assert choosing.vote([[5, 1, 2], [1, 5, 7], [1, 3, 5]]) == [1, 5, 3, 2, 7]


def test_three_passes_vote_on_the_reading_set(monkeypatch: Any) -> None:
    # Research 46 and 47: the same pool, 2 and 4 gold decisions read. The
    # decisions every pass picks come first, then the one picked highest.
    monkeypatch.setattr(choosing, "CHOOSING_PASSES", 3)
    llm = _OrderedLLM(
        ["k6", "k1", "k7"], ["k1", "k6", "k2"], ["k1", "k5", "k6"]
    )
    trace: dict[str, Any] = {}

    chosen = choose_decisions(
        llm,
        "Question ?",
        _plan(),
        RANKED,
        SELECTED,
        max_decisions=3,
        trace=trace,
    )

    assert [c.hit.record_key for c in chosen] == ["k1", "k6", "k5"]
    # One court level: the third pass shows the ranked order again.
    assert len(llm.users) == 3 and llm.users[0] != llm.users[1]
    assert trace["passes"][0] == [
        "ATF 106 IV 6",
        "ATF 101 IV 1",
        "ATF 107 IV 7",
    ]
    assert trace["chosen"] == ["ATF 101 IV 1", "ATF 106 IV 6", "ATF 105 IV 5"]


def test_a_failed_pass_leaves_the_others(monkeypatch: Any) -> None:
    monkeypatch.setattr(choosing, "CHOOSING_PASSES", 3)
    llm = _OrderedLLM(["k6", "k1"], RuntimeError("quota"), ["k1", "k7"])
    trace: dict[str, Any] = {}

    chosen = choose_decisions(
        llm, "Q", _plan(), RANKED, SELECTED, max_decisions=3, trace=trace
    )

    assert [c.hit.record_key for c in chosen] == ["k1", "k6", "k7"]
    assert trace["passes"][1] is None


def test_every_pass_failing_keeps_the_stage_selection(
    monkeypatch: Any,
) -> None:
    monkeypatch.setattr(choosing, "CHOOSING_PASSES", 3)
    llm = _OrderedLLM(*(RuntimeError("quota") for _ in range(3)))

    chosen = choose_decisions(
        llm, "Q", _plan(), RANKED, SELECTED, max_decisions=3
    )

    assert chosen == SELECTED


def test_parse_pick_keeps_valid_ids_once_in_order() -> None:
    assert parse_pick({"pick": ["c4", "2", "c4", "c99", "x", "C0"]}, 5) == [
        4,
        2,
        0,
    ]


@pytest.mark.parametrize("value", [{}, {"pick": "c1"}, {"pick": ["c9"]}])
def test_parse_pick_rejects_unusable_replies(value: dict[str, Any]) -> None:
    with pytest.raises(SchemaError):
        parse_pick(value, 5)


def test_the_model_order_decides_the_reading_set() -> None:
    llm = _LLM({"pick": ["c6", "c1", "c7"]})

    chosen = choose_decisions(
        llm, "Question ?", _plan(), RANKED, SELECTED, max_decisions=3
    )

    assert [c.hit.record_key for c in chosen] == ["k6", "k1", "k7"]


def test_a_short_pick_is_completed_from_the_stage_selection() -> None:
    llm = _LLM({"pick": ["c5"]})

    chosen = choose_decisions(
        llm, "Question ?", _plan(), RANKED, SELECTED, max_decisions=3
    )

    assert [c.hit.record_key for c in chosen] == ["k5", "k0", "k1"]


def test_the_pool_limits_what_the_model_sees() -> None:
    llm = _LLM({"pick": ["c0", "c1"]})

    choose_decisions(
        llm, "Q", _plan(), RANKED, SELECTED, max_decisions=2, pool=4
    )

    user = llm.calls[0][1]
    assert "[c3]" in user and "[c4]" not in user


def test_nothing_to_choose_skips_the_model() -> None:
    llm = _LLM()

    chosen = choose_decisions(
        llm, "Q", _plan(), RANKED[:3], SELECTED, max_decisions=3
    )

    assert chosen == SELECTED
    assert llm.calls == []


def test_a_failing_model_keeps_the_stage_selection() -> None:
    llm = _LLM(RuntimeError("quota"))

    chosen = choose_decisions(
        llm, "Q", _plan(), RANKED, SELECTED, max_decisions=3
    )

    assert chosen == SELECTED


def test_an_unusable_reply_is_retried_once_then_falls_back() -> None:
    llm = _LLM({"pick": []}, {"pick": ["nope"]})

    chosen = choose_decisions(
        llm, "Q", _plan(), RANKED, SELECTED, max_decisions=3
    )

    assert chosen == SELECTED
    assert len(llm.calls) == 2


def test_the_prompt_carries_issues_forum_and_candidates() -> None:
    system, user = choosing_messages("Ma question", _plan(), RANKED[:2], 1)

    assert "Choose the 1 candidates" in system
    assert "I1: Tort moral ?" in user
    assert "FORUM CANTON\nGE" in user
    assert "[c1] ATF 101 IV 1 (federal, 2020-01-01) Titre 1" in user
    assert "passage 1" in user


def test_the_prompt_names_the_canton_and_the_citing_count() -> None:
    cited = _candidate(1)
    cited.cited_by, cited.authority = 4, 0.5
    local = _local(1, 0.3)

    _, user = choosing_messages("Q", _plan(), [cited, local, _candidate(2)], 1)

    assert "(federal, 2020-01-01; cited by 4)" in user
    assert "(cantonal GE, 2021-01-01)" in user
    assert "[c2] ATF 102 IV 2 (federal, 2020-01-01) Titre 2" in user


def test_the_forum_decisions_join_the_pool() -> None:
    weak, strong = _local(1, 0.2), _local(2, 0.6)
    ranked = [*RANKED, weak, strong]

    pool = chooser_pool(ranked, "GE", pool=4)

    assert pool == [*RANKED[:4], strong, weak]
    assert chooser_pool(ranked, "", pool=4) == RANKED[:4]
    assert chooser_pool(ranked, "GE", pool=0) == []


def test_a_decision_one_search_ranks_first_joins_the_pool() -> None:
    # Research 33: AARP/318/2021 was 8th in one search and 2,175th after
    # fusion; 6B_528/2021 5th, then 181st.
    ranked = [_candidate(i) for i in range(30)]
    for candidate in ranked[:10]:
        candidate.contributions, candidate.best_rank = [0.5, 0.5, 0.5], 6
    precise, third, fifth, sixth = (
        ranked[20],
        ranked[12],
        ranked[25],
        ranked[15],
    )
    precise.contributions, precise.best_rank = [1.0], 0
    third.contributions, third.best_rank = [0.67], 2
    fifth.contributions, fifth.best_rank = [0.55], 4
    sixth.contributions, sixth.best_rank = [0.5], 5
    local = _local(1, 0.4)

    pool = chooser_pool([*ranked, local], "GE", pool=4)

    # The best four, the forum's decision, then the high single ranks, best
    # place first; the sixth place is beyond CHOOSING_TOP_RANK.
    assert pool == [*ranked[:4], local, precise, third, fifth]


def test_the_high_single_ranks_are_bounded(monkeypatch: Any) -> None:
    monkeypatch.setattr(choosing, "CHOOSING_TOP_EXTRA", 2)
    ranked = [_candidate(i) for i in range(10)]
    for candidate in ranked:
        candidate.contributions, candidate.best_rank = [1.0], 0

    assert chooser_pool(ranked, "", pool=3) == ranked[:5]
    monkeypatch.setattr(choosing, "CHOOSING_TOP_EXTRA", 0)
    assert chooser_pool(ranked, "", pool=3) == ranked[:3]


def test_the_model_sees_the_forum_decisions_beyond_the_pool() -> None:
    llm = _LLM({"pick": ["c4", "c0"]})
    local = _local(1, 0.4)

    chosen = choose_decisions(
        llm,
        "Q",
        _plan(),
        [*RANKED, local],
        SELECTED,
        max_decisions=2,
        pool=4,
    )

    assert "[c4] AARP/1/2021 (cantonal GE" in llm.calls[0][1]
    assert chosen == [local, RANKED[0]]


def test_forum_decisions_the_model_leaves_out_are_put_back() -> None:
    first, second = _local(1, 0.5), _local(2, 0.4)
    selected = [RANKED[0], first, second]
    chosen = [RANKED[3], RANKED[4], first]

    kept = keep_forum(chosen, selected, "GE")

    # Two forum decisions are reserved: the last pick of another court
    # makes room for the missing one.
    assert kept == [RANKED[3], first, second]
    assert keep_forum(chosen, selected, "") == chosen
    assert keep_forum([first, second, RANKED[1]], selected, "GE") == [
        first,
        second,
        RANKED[1],
    ]


def test_at_most_forum_min_picks_make_room_for_the_forum() -> None:
    locals_ = [_local(i, 0.9 - i / 10) for i in range(1, 5)]
    selected = [RANKED[0], *locals_]
    chosen = [RANKED[i] for i in range(1, 7)]

    kept = keep_forum(chosen, selected, "GE")

    # The stage selected four forum decisions; FORUM_MIN (2) of them
    # replace the model's last two picks, the others stay out.
    assert FORUM_MIN == 2
    assert kept == [*chosen[:4], locals_[0], locals_[1]]


def test_the_forum_takes_the_place_of_a_pick_whose_issue_is_covered() -> None:
    first, second, third = _candidate(1), _candidate(2), _candidate(3)
    first.strong_issues = second.strong_issues = ["I1"]
    third.strong_issues = ["I2"]
    local = _local(1, 0.5)
    local.issues = ["I1"]

    kept = keep_forum([first, second, third], [first, third, local], "GE")

    # The model's last pick is its only one for I2: the second pick for I1
    # makes room for the forum's decision instead.
    assert kept == [first, third, local]
    # A pick whose issue the forum's decision answers goes first.
    fourth = _candidate(4)
    fourth.strong_issues = ["I3"]
    assert keep_forum([first, third, fourth], [local], "GE") == [
        third,
        fourth,
        local,
    ]
    # When every pick is the only one for its issue, the last one goes.
    other = _local(2, 0.4)
    other.issues = ["I4"]
    assert keep_forum([first, third, fourth], [other], "GE") == [
        first,
        third,
        other,
    ]


def test_the_prompt_shows_what_the_searches_say() -> None:
    first = _candidate(1)
    first.leading, first.cited_by, first.authority = True, 4, 0.5
    first.contributions, first.best_rank = [1.0], 0
    first.strong_issues = ["I1", "I2"]
    local = _local(1, 0.3)
    local.contributions, local.best_rank, local.issues = [0.5], 6, ["I1"]

    _, user = choosing_messages(
        "Q", _plan(), [first, local], 1, forum_keys=frozenset({local.key})
    )

    assert (
        "(federal, 2020-01-01; leading, cited by 4, #1 in a search, "
        "issues I1/I2)"
    ) in user
    assert (
        "(cantonal GE, 2021-01-01; #7 in a search, forum court, issues I1)"
    ) in user


def _authority(index: int, cited_by: int) -> Candidate:
    candidate = _candidate(index)
    candidate.cited_by, candidate.authority = cited_by, 0.5
    return candidate


def test_the_most_cited_authorities_are_read() -> None:
    # Research 32: ATF 143 IV 339, cited by five decisions found, was in
    # the pool and the model left it out.
    picks = [_candidate(i) for i in range(1, 5)]
    for pick in picks:
        pick.strong_issues = ["I1"]
    most, second, third = _authority(7, 5), _authority(8, 3), _authority(9, 4)
    pool = [*picks, second, most, third]

    kept = keep_authorities(picks, pool, "GE", max_decisions=4)

    # The two most cited replace the model's last picks (their issue
    # stays covered); the third most cited stays out.
    assert kept == [picks[0], picks[1], most, third]
    # Already read: nothing changes; a free slot takes it without a swap.
    assert keep_authorities([most, third], pool, "GE", 4) == [most, third]
    assert keep_authorities(picks[:3], pool, "GE", 4) == [
        *picks[:2],
        most,
        third,
    ]


def test_an_authority_never_takes_an_issues_only_pick_or_the_forum() -> None:
    first, second = _candidate(1), _candidate(2)
    first.strong_issues, second.strong_issues = ["I1"], ["I2"]
    local = _local(1, 0.5)
    local.issues = ["I3"]
    cited = _authority(7, 6)
    cited.strong_issues = ["I1"]

    # The first pick's issue is the authority's: it goes; the second is
    # the only one for I2, and the forum's decision stays.
    assert keep_authorities([first, second, local], [cited], "GE", 3) == [
        second,
        local,
        cited,
    ]
    cited.strong_issues = ["I4"]
    assert keep_authorities([first, second, local], [cited], "GE", 3) == [
        first,
        second,
        local,
    ]


def test_authority_reads_can_be_turned_off(monkeypatch: Any) -> None:
    monkeypatch.setattr(choosing, "AUTHORITY_READS", 0)
    picks = [_candidate(1), _candidate(2)]
    assert keep_authorities(picks, [_authority(7, 5)], "", 2) == picks
