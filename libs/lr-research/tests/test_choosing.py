"""Choosing the decisions to read with the model (``lr_research.choosing``)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from lr_contracts.research import CaseLawHit
from lr_research import choosing
from lr_research.choosing import (
    choose_decisions,
    chooser_pool,
    forum_pool,
    keep_authorities,
    keep_low_award,
    keep_top_leading,
    low_award_pool,
    low_awards,
    parse_pick,
    stated_rates,
)
from lr_research.llm import SchemaError
from lr_research.model import Candidate, Plan, PlannedIssue
from lr_research.prompts import CHOOSING_FORUM_SYSTEM, choosing_messages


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


def test_the_pool_limits_what_the_model_sees(monkeypatch: Any) -> None:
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


def test_the_forum_decisions_have_a_pool_of_their_own(
    monkeypatch: Any,
) -> None:
    weak, strong = _local(1, 0.2), _local(2, 0.6)
    ranked = [weak, *RANKED, strong]

    # The main pool leaves the forum's decisions out; with no forum, they
    # are decisions like the others.
    assert chooser_pool(ranked, "GE", pool=4) == RANKED[:4]
    assert chooser_pool(ranked, "", pool=4) == [weak, *RANKED[:3]]
    assert chooser_pool(ranked, "GE", pool=0) == []
    # The forum's pool: best forum_score first, up to CHOOSING_FORUM_POOL.
    assert forum_pool(ranked, "GE") == [strong, weak]
    monkeypatch.setattr(choosing, "CHOOSING_FORUM_POOL", 1)
    assert forum_pool(ranked, "GE") == [strong]
    assert forum_pool(ranked, "") == []


def test_the_forum_pool_adds_the_best_of_the_forum_searches(
    monkeypatch: Any,
) -> None:
    # A decision the forum's own searches rank first, below the cut by
    # forum_score (found high by searches of every court only).
    first, second, own = _local(1, 0.9), _local(2, 0.8), _local(3, 0.5)
    own.forum_own = 1.0
    first.forum_own = 0.4
    ranked = [first, second, own, *RANKED]
    monkeypatch.setattr(choosing, "CHOOSING_FORUM_POOL", 1)
    assert forum_pool(ranked, "GE") == [first, own]
    monkeypatch.setattr(choosing, "CHOOSING_FORUM_OWN", 0)
    assert forum_pool(ranked, "GE") == [first]


def test_other_languages_take_a_share_of_the_pool(monkeypatch: Any) -> None:
    # G1: the few Italian decisions every Italian query returns took 17 of
    # the first 60 places of a French question.
    monkeypatch.setattr(choosing, "CHOOSING_OTHER_LANGUAGE_SHARE", 0.25)
    italian = [_candidate(i) for i in range(10, 16)]
    for candidate in italian:
        candidate.language_factor = 0.8
    french = [_candidate(i) for i in range(4)]

    pool = chooser_pool([*italian, *french], "", pool=4)

    assert pool == [italian[0], *french[:3]]
    # Unless nothing else is left.
    assert chooser_pool(italian, "", pool=3) == italian[:3]


def test_a_decision_one_search_ranks_first_joins_the_pool(
    monkeypatch: Any,
) -> None:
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

    pool = chooser_pool(ranked, "GE", pool=4)

    # The best four, then the high single ranks, best place first; the
    # sixth place is beyond CHOOSING_TOP_RANK.
    assert pool == [*ranked[:4], precise, third, fifth]


def test_the_high_single_ranks_are_bounded(monkeypatch: Any) -> None:
    monkeypatch.setattr(choosing, "CHOOSING_TOP_EXTRA", 2)
    ranked = [_candidate(i) for i in range(10)]
    for candidate in ranked:
        candidate.contributions, candidate.best_rank = [1.0], 0

    assert chooser_pool(ranked, "", pool=3) == ranked[:5]
    monkeypatch.setattr(choosing, "CHOOSING_TOP_EXTRA", 0)
    assert chooser_pool(ranked, "", pool=3) == ranked[:3]


class _RoutingLLM:
    """Answers the forum's call and the main one apart (they run side by
    side, in either order)."""

    def __init__(self, main: Any, forum: Any) -> None:
        self.main, self.forum = main, forum
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, *, system: str, user: str, **_: Any) -> Any:
        self.calls.append((system, user))
        reply = (
            self.forum
            if system.startswith(CHOOSING_FORUM_SYSTEM[:40])
            else self.main
        )
        if isinstance(reply, Exception):
            raise reply
        return reply

    def complete_text(self, **_: Any) -> str:
        raise AssertionError


def _forum_case() -> tuple[list[Candidate], list[Candidate]]:
    locals_ = [_local(i, 1.0 - i / 10) for i in range(1, 7)]
    return [*RANKED, *locals_], locals_


def test_the_forum_slots_are_chosen_by_their_own_call() -> None:
    ranked, locals_ = _forum_case()
    llm = _RoutingLLM({"pick": ["c5", "c0"]}, {"pick": ["c3"]})

    chosen = choose_decisions(
        llm, "Q", _plan(), ranked, SELECTED, max_decisions=3, pool=6
    )

    # A third of three slots for the forum, filled from its own pool.
    assert chosen == [RANKED[5], RANKED[0], locals_[3]]
    forum_user = next(
        u
        for s, u in llm.calls
        if s.startswith("You choose which decisions of the courts")
    )
    assert "[c0] AARP/1/2021 (cantonal GE" in forum_user
    main_user = next(
        u
        for s, u in llm.calls
        if not s.startswith("You choose which decisions of the courts")
    )
    assert "AARP/" not in main_user


def test_the_forum_share_grows_with_the_budget() -> None:
    ranked, locals_ = _forum_case()
    llm = _RoutingLLM(
        {"pick": [f"c{i}" for i in range(8)]}, {"pick": ["c4", "c1"]}
    )

    chosen = choose_decisions(
        llm, "Q", _plan(), ranked, SELECTED, max_decisions=9, pool=8
    )

    # Three of nine: the model's two forum picks, completed by forum score.
    assert chosen[-3:] == [locals_[4], locals_[1], locals_[0]]
    assert chosen[:6] == RANKED[:6]


def test_the_forum_slots_need_decisions_above_the_floor() -> None:
    _, locals_ = _forum_case()
    strong = replace(RANKED[0], score=10.0)
    weak_forum = [replace(c, score=0.0) for c in locals_]
    llm = _RoutingLLM({"pick": ["c0", "c1", "c2"]}, {"pick": ["c0"]})

    chosen = choose_decisions(
        llm,
        "Q",
        _plan(),
        [strong, *RANKED[1:], *weak_forum],
        [strong, *SELECTED[1:]],
        max_decisions=3,
        pool=6,
    )

    # No forum decision reaches the floor: every slot goes to the others.
    assert not any(c.hit.canton == "GE" for c in chosen)
    assert len(llm.calls) == 1


def test_a_failing_forum_call_keeps_the_forum_selected() -> None:
    ranked, locals_ = _forum_case()
    llm = _RoutingLLM({"pick": ["c1", "c0"]}, RuntimeError("quota"))
    outcomes: list[str] = []

    chosen = choose_decisions(
        llm,
        "Q",
        _plan(),
        ranked,
        [RANKED[0], locals_[2]],
        max_decisions=3,
        pool=6,
        on_outcome=outcomes.append,
        on_forum_outcome=outcomes.append,
    )

    assert chosen == [RANKED[1], RANKED[0], locals_[2]]
    assert outcomes == ["model", "fallback:RuntimeError"]


def test_the_prompt_shows_what_the_searches_say() -> None:
    first = _candidate(1)
    first.leading, first.cited_by, first.authority = True, 4, 0.5
    first.contributions, first.best_rank = [1.0], 0
    first.strong_issues = ["I1", "I2"]
    local = _local(1, 0.3)
    local.contributions, local.best_rank, local.issues = [0.5], 6, ["I1"]

    _, user = choosing_messages("Q", _plan(), [first, local], 1)

    assert (
        "(federal, 2020-01-01; leading, cited by 4, #1 in a search, "
        "issues I1/I2)"
    ) in user
    assert ("(cantonal GE, 2021-01-01; #7 in a search, issues I1)") in user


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


def test_the_chooser_reports_who_chose() -> None:
    outcomes: list[str] = []

    choose_decisions(
        _LLM({"pick": ["c6"]}),
        "Q",
        _plan(),
        RANKED,
        SELECTED,
        max_decisions=3,
        on_outcome=outcomes.append,
    )
    choose_decisions(
        _LLM(),
        "Q",
        _plan(),
        RANKED[:3],
        SELECTED,
        max_decisions=3,
        on_outcome=outcomes.append,
    )
    choose_decisions(
        _LLM(RuntimeError("quota")),
        "Q",
        _plan(),
        RANKED,
        SELECTED,
        max_decisions=3,
        on_outcome=outcomes.append,
    )

    assert outcomes == ["model", "ranking", "fallback:RuntimeError"]


def test_the_fallback_still_reads_the_most_cited_authorities() -> None:
    # 3-R6: a failed choice kept the stage's selection without the pool's
    # most cited authorities, which the model's picks always get.
    picks = [_candidate(i) for i in range(1, 4)]
    for pick in picks:
        pick.strong_issues = ["I1"]
    most = _authority(7, 5)
    most.strong_issues = ["I1"]
    ranked = [*picks, *(_candidate(i) for i in range(4, 7)), most]
    outcomes: list[str] = []

    chosen = choose_decisions(
        _LLM(RuntimeError("quota")),
        "Q",
        _plan(),
        ranked,
        picks,
        max_decisions=3,
        on_outcome=outcomes.append,
    )

    assert chosen == [picks[0], picks[1], most]
    assert outcomes == ["fallback:RuntimeError"]


def _award(index: int, passage: str) -> Candidate:
    candidate = _local(index, 0.5)
    candidate.passages = [passage]
    return candidate


def test_a_passage_states_a_daily_rate_for_the_duration() -> None:
    assert stated_rates(_award(1, "La Cour alloue 100 fr. par jour.")) == [100]
    # Both ends of a range; a sum claimed, a day-fine or another head of
    # damage is no rate for the duration.
    assert stated_rates(
        _award(2, "Une indemnité de 100 à 200 fr. par jour.")
    ) == [100, 200]
    claimed = _award(3, "Le recourant conclut à 300 fr. par jour.")
    assert stated_rates(claimed) == []
    fine = _award(4, "30 jours-amende, soit 30 fr. par jour.")
    assert stated_rates(fine) == []
    earnings = _award(5, "La perte de gain s'élève à 450 fr. par jour.")
    assert stated_rates(earnings) == []
    assert stated_rates(_award(6, "Une indemnité de 5'000 fr.")) == []
    assert stated_rates(_candidate(1)) == []


def test_the_lowest_daily_rate_of_the_pool_is_read_beside_the_picks() -> None:
    # G1, candidate F: the model read the decisions at CHF 152 and 160 a
    # day; the ones at CHF 100 a day stayed in the pool.
    picks = [
        _award(1, "Une indemnité de 152 fr. 63 par jour."),
        _award(2, "La Cour alloue 160 fr. par jour."),
        _candidate(3),
    ]
    low = _award(4, "La Cour lui alloue CHF 100.- par jour de détention.")
    lower_claim = _award(5, "Il réclame 50 fr. par jour.")
    other = _award(6, "Une indemnité de 120 fr. par jour.")
    pool = [*picks, other, lower_claim, low]

    assert keep_low_award(picks, pool) == [*picks, low]
    assert low_awards(picks, pool) == [(100, low)]
    # Already read, or no lower rate than the ones read: nothing changes.
    assert keep_low_award([*picks, low], pool) == [*picks, low]
    assert keep_low_award([low, *picks], pool) == [low, *picks]
    # Fewer than LOW_AWARD_MIN decisions of the pool state a rate.
    assert keep_low_award(picks[2:], [picks[2], low]) == picks[2:]
    # Equal rates: the pool's order decides.
    twin = _award(7, "La Cour alloue 100 fr. par jour.")
    assert keep_low_award(picks, [*picks, twin, low]) == [*picks, twin]


def test_a_rate_below_half_the_highest_is_no_low_end() -> None:
    # G1, candidate F, research 43: CHF 75 a day (6B_34/2018) came before
    # CHF 100; under half the CHF 200 a day stated, the range never starts
    # there (content_rules.comparable_low_rate).
    guide = _award(1, "Un montant de 200 fr. par jour est approprié.")
    picks = [guide, _award(2, "La Cour alloue 160 fr. par jour.")]
    below = _award(3, "La Cour alloue 75 fr. par jour.")
    low = _award(4, "La Cour alloue 100 fr. par jour.")

    assert keep_low_award(picks, [*picks, below, low]) == [*picks, low]
    # A rate read below the floor does not stop the low end either.
    assert keep_low_award([*picks, below], [*picks, below, low]) == [
        *picks,
        below,
        low,
    ]
    assert keep_low_award(picks, [*picks, below]) == picks


def test_the_low_award_read_can_be_turned_off(monkeypatch: Any) -> None:
    monkeypatch.setattr(choosing, "LOW_AWARD_READS", 0)
    picks = [_award(1, "La Cour alloue 160 fr. par jour.")]
    pool = [*picks, _award(2, "La Cour alloue 100 fr. par jour.")]
    assert keep_low_award(picks, pool) == picks


def test_the_chooser_reads_the_low_award_beyond_its_cap() -> None:
    ranked = [
        _award(1, "La Cour alloue 160 fr. par jour."),
        *(_candidate(i) for i in range(2, 6)),
        _award(6, "La Cour alloue 100 fr. par jour."),
    ]
    llm = _LLM({"pick": ["c0", "c1"]})

    # No forum: the decisions of every court are chosen together.
    chosen = choose_decisions(
        llm,
        "Question ?",
        replace(_plan(), forum_canton=""),
        ranked,
        ranked[:2],
        max_decisions=2,
    )

    assert [c.hit.citation for c in chosen] == [
        "AARP/1/2021",
        "ATF 102 IV 2",
        "AARP/6/2021",
    ]


def _leading(index: int) -> Candidate:
    candidate = _candidate(index)
    candidate.leading = True
    return candidate


def test_the_leading_decisions_ranked_on_top_are_read_beside_the_picks() -> (
    None
):
    # G1, candidate H, run 1: the model left out ATF 146 IV 332, 143 IV 339
    # and 137 IV 352, ranked 3rd, 12th and 13th of its pool.
    pool = [
        _leading(i) if i in (2, 5, 6, 8, 9, 12) else _candidate(i)
        for i in range(20)
    ]
    picks = [pool[0], pool[5], pool[7]]

    assert keep_top_leading(picks, pool) == [
        *picks,
        pool[2],
        pool[6],
        pool[8],
    ]
    # Already read: nothing changes; beyond TOP_LEADING_RANK: never read.
    every = [*picks, pool[2], pool[6], pool[8], pool[9]]
    assert keep_top_leading(every, pool) == every


@pytest.mark.parametrize("level", ["international", "administrative"])
def test_only_the_federal_courts_leading_decisions_are_read(
    level: str,
) -> None:
    # Naït-Liman v. Switzerland [GC] ranked among the first 20 of the pool
    # in 12 of 21 runs of G2 to G8 on employment, tenancy or debt collection.
    other = _leading(1)
    other.hit = replace(other.hit, level=level)
    assert keep_top_leading([_candidate(0)], [_candidate(0), other]) == [
        _candidate(0)
    ]


def test_the_top_leading_reads_can_be_turned_off(monkeypatch: Any) -> None:
    pool = [_candidate(0), _leading(1)]
    monkeypatch.setattr(choosing, "TOP_LEADING_READS", 0)
    assert keep_top_leading(pool[:1], pool) == pool[:1]
    monkeypatch.setattr(choosing, "TOP_LEADING_READS", 3)
    monkeypatch.setattr(choosing, "TOP_LEADING_RANK", 1)
    assert keep_top_leading(pool[:1], pool) == pool[:1]


def test_the_leading_decisions_first_of_a_search_are_read() -> None:
    # G1: ATF 146 IV 332, first of a search but fused far down the pool, was
    # left out in four of 18 stored runs.
    pool = [_candidate(i) for i in range(30)]
    for index in (14, 20, 25, 27):
        pool[index] = _leading(index)
    for index in (20, 25, 27):
        pool[index].best_rank = 0
    pool[3].best_rank = 0  # first of a search, not a leading decision
    picks = [pool[0], pool[25]]

    assert keep_top_leading(picks, pool) == [*picks, pool[20], pool[27]]


def test_the_first_leading_reads_can_be_turned_off(monkeypatch: Any) -> None:
    pool = [_candidate(i) for i in range(12)] + [_leading(12)]
    pool[12].best_rank = 0
    assert keep_top_leading(pool[:1], pool) == [pool[0], pool[12]]
    monkeypatch.setattr(choosing, "FIRST_LEADING_READS", 0)
    assert keep_top_leading(pool[:1], pool) == pool[:1]


def test_the_chooser_reads_the_top_leading_decisions_beyond_its_cap() -> None:
    ranked = [
        _candidate(0),
        _leading(1),
        *(_candidate(i) for i in range(2, 6)),
    ]
    llm = _LLM({"pick": ["c0", "c2"]})

    chosen = choose_decisions(
        llm, "Question ?", _plan(), ranked, ranked[:2], max_decisions=2
    )

    assert [c.hit.citation for c in chosen] == [
        "ATF 100 IV 0",
        "ATF 102 IV 2",
        "ATF 101 IV 1",
    ]


def test_the_low_award_pool_adds_the_forums_decisions_found(
    monkeypatch: Any,
) -> None:
    weak, strong = _local(1, 0.2), _local(2, 0.6)
    ranked = [*RANKED, weak, strong]
    pool = RANKED[:4]

    assert low_award_pool(pool, ranked, "GE") == [*pool, strong, weak]
    assert low_award_pool([*pool, strong], ranked, "GE") == [
        *pool,
        strong,
        weak,
    ]
    assert low_award_pool(pool, ranked, "") == pool
    monkeypatch.setattr(choosing, "LOW_AWARD_FORUM", False)
    assert low_award_pool(pool, ranked, "GE") == pool


def test_the_forums_decision_beyond_the_pool_is_read_for_the_low_award(
    monkeypatch: Any,
) -> None:
    # G1, 4 of 12 stored runs: ACPR/434/2014, a gold award at CHF 100 a
    # day, ranked 124th to 2,360th, far beyond the pool.
    ranked = [
        _award(1, "La Cour alloue 160 fr. par jour."),
        _award(2, "Un montant de 200 fr. par jour est approprié."),
        *(_candidate(i) for i in range(3, 6)),
        _award(6, "La Chambre alloue CHF 100.- par jour de détention."),
    ]

    def chosen() -> list[str]:
        return [
            c.hit.citation
            for c in choose_decisions(
                _RoutingLLM({"pick": ["c0"]}, {"pick": ["c0"]}),
                "Question ?",
                _plan(),
                ranked,
                ranked[:2],
                max_decisions=2,
                pool=5,
            )
        ]

    # One slot for the forum (a third of two), whose call picks the award
    # at CHF 160; the one at CHF 100 is read beside the picks.
    assert chosen() == ["ATF 103 IV 3", "AARP/1/2021", "AARP/6/2021"]
    monkeypatch.setattr(choosing, "LOW_AWARD_FORUM", False)
    assert chosen() == ["ATF 103 IV 3", "AARP/1/2021"]
