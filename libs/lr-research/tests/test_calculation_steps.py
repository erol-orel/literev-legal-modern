"""A court's calculation steps are no awards (``quantum.calculation_steps``)."""

from __future__ import annotations

from typing import Any

from lr_research.quantum import (
    calculation_steps,
    rate_groups,
    without_calculation_steps,
)

BASIS = "art. 429 al. 1 let. c et 431 al. 2 CPP"


def _rate(amount: float, **extra: Any) -> dict[str, Any]:
    return {
        "amount": amount,
        "unit": "per_day",
        "days": None,
        "basis": "",
        "kind": "awarded",
        **extra,
    }


def _total(amount: float, days: float, basis: str = BASIS) -> dict[str, Any]:
    return {
        "amount": amount,
        "unit": "total",
        "days": days,
        "basis": basis,
        "kind": "awarded",
    }


def test_the_rates_before_the_last_reduction_are_steps() -> None:
    # AARP/167/2024: 200 fr., lowered to 120 fr., halved to 60 fr.;
    # 25'500 fr. awarded for 425 days.
    amounts = [
        _rate(200),
        _rate(120, basis="art. 431 al. 2 CPP"),
        _rate(60, days=425),
        _total(25500, 425),
    ]
    assert calculation_steps(amounts) == {0, 1}


def test_rates_for_parts_of_the_period_are_kept() -> None:
    # 200 fr. for 30 days, then 100 fr. for 60 days: 12'000 fr. for 90.
    amounts = [_rate(200, days=30), _rate(100, days=60), _total(12000, 90)]
    assert calculation_steps(amounts) == set()


def test_a_rate_on_another_basis_is_kept() -> None:
    amounts = [
        _rate(50, basis="art. 431 al. 1 CPP"),
        _total(14000, 70, basis="art. 429 al. 1 let. c CPP"),
    ]
    assert calculation_steps(amounts) == set()


def test_nothing_is_a_step_without_a_total_and_its_basis() -> None:
    # Without a total, or a total stating no basis, nothing says which rate
    # the court awarded.
    assert calculation_steps([_rate(200), _rate(120)]) == set()
    assert (
        calculation_steps([_rate(120), _total(25500, 425, basis="")]) == set()
    )


def test_a_rate_the_total_implies_stays_an_award() -> None:
    # 14'000 fr. for 70 days is 200 fr. a day.
    assert calculation_steps([_rate(200), _total(14000, 70)]) == set()


def test_claims_and_costs_are_left_alone() -> None:
    amounts = [_rate(200, kind="claimed"), _total(25500, 425)]
    assert calculation_steps(amounts) == set()


def test_stored_comparables_lose_the_steps_of_each_decision() -> None:
    def row(source: str, amount: dict[str, Any]) -> dict[str, Any]:
        daily = (
            amount["amount"]
            if amount["unit"] == "per_day"
            else amount["amount"] / amount["days"]
        )
        return {
            **amount,
            "source_id": source,
            "currency": "CHF",
            "daily_rate": daily,
        }

    rows = [
        row("S1", _rate(120)),
        row("S1", _total(25500, 425)),
        # Another decision's 120 fr. is its own award.
        row("S2", _rate(120)),
    ]
    cleaned = without_calculation_steps(rows)
    assert [r["kind"] for r in cleaned] == ["other", "awarded", "awarded"]
    assert rows[0]["kind"] == "awarded"

    def rates(table: list[dict[str, Any]]) -> list[float]:
        return sorted(rate for g in rate_groups(table) for rate in g.rates)

    # The rate statistics no longer count S1's step.
    assert rates(rows) == [60.0, 120.0, 120.0]
    assert rates(cleaned) == [60.0, 120.0]
