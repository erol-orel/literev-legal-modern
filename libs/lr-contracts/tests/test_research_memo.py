from __future__ import annotations

from typing import get_args

from lr_contracts.research import (
    AMOUNT_KINDS,
    MEMO_MAX_ISSUES,
    MEMO_MAX_NEXT_STEPS,
    MEMO_MAX_SCENARIOS,
    AmountKind,
)


def test_amount_kinds_match_their_type_and_start_with_awarded() -> None:
    assert AMOUNT_KINDS == get_args(AmountKind)
    assert AMOUNT_KINDS[0] == "awarded"
    assert len(set(AMOUNT_KINDS)) == len(AMOUNT_KINDS)


def test_memo_limits_are_the_documented_ones() -> None:
    # docs/legal-research.md, "Memo v2 fields": at most four issues, three
    # scenarios and five next steps.
    assert (MEMO_MAX_ISSUES, MEMO_MAX_SCENARIOS, MEMO_MAX_NEXT_STEPS) == (
        4,
        3,
        5,
    )
