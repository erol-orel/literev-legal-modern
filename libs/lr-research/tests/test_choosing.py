"""Choosing the decisions to read with the model (``lr_research.choosing``)."""

from __future__ import annotations

from typing import Any

import pytest

from lr_contracts.research import CaseLawHit
from lr_research.choosing import choose_decisions, parse_pick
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
