"""The amounts courts awarded, as comparables — computed, never written.

The writing stage and the memo get one row per amount extracted from a
decision read (court, canton, kind, year, amount, days compensated, implied
daily rate, legal basis), and daily-rate statistics of the amounts awarded
(never those claimed, nor costs), computed within one legal basis only:
200 fr. for an unjustified detention, 35 fr. for excess detention and 50 fr.
for unlawful conditions are different things and are never averaged together.
"""

from __future__ import annotations

import math

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .case_law import canton_of
from .model import ReadDecision
from .references import (
    ArticleReference,
    canonical_act,
    parse_reference,
    parse_references,
)


def _number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


#: Between the provisions of a key naming several (:func:`basis_key`).
BASIS_SEPARATOR = " + "


def _reference_key(reference: ArticleReference) -> str:
    return " ".join(
        part
        for part in (
            reference.act,
            reference.article,
            reference.paragraph,
            # The item where it stood as a paragraph: the keys stay the same.
            reference.item,
            reference.letter,
        )
        if part
    )


def basis_key(basis: str) -> str:
    """A canonical key for a legal basis (``Art. 429 Abs. 1 lit. c StPO`` and
    ``art. 429 al. 1 let. c CPP`` are the same); ``""`` when none.

    Every provision the basis names counts, in its order, joined by
    :data:`BASIS_SEPARATOR`: « art. 429 al. 1 let. c et 431 al. 2 CPP » (an
    excess detention, AARP/167/2024) is ``CPP 429 1 c + CPP 431 2``, never
    the unjustified detention of its first provision alone.
    """
    references = parse_references(basis or "")
    if not references:
        single = parse_reference(basis or "")
        references = [single] if single is not None else []
    return BASIS_SEPARATOR.join(
        dict.fromkeys(_reference_key(reference) for reference in references)
    )


def basis_members(key: str) -> tuple[str, ...]:
    """The provisions of a key (:func:`basis_key`); ``()`` for none."""
    return tuple(member for member in key.split(BASIS_SEPARATOR) if member)


#: Two daily rates closer than this are one rate (a total over its days
#: rarely divides into exactly the rate the court wrote).
RATE_TOLERANCE = 0.5


def _articles(basis: str) -> set[tuple[str, str]]:
    """The acts and articles a basis cites (``art. 429 al. 1 let. c et 431
    al. 2 CPP``: 429 and 431 CPP)."""
    return {
        (canonical_act(reference.act).lower(), reference.article.lower())
        for reference in parse_references(basis or "")
    }


def _positive(value: Any) -> float | None:
    """``value`` as a positive number, else ``None`` (a stored memo may
    hold anything)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


def calculation_steps(amounts: Sequence[Mapping[str, Any]]) -> set[int]:
    """The daily rates one decision gives as awarded that it did not award.

    A court often reaches its award in steps: a base rate of 200 fr.,
    lowered to 120 fr. for a long detention, then halved to 60 fr. for the
    cost of living abroad, and awards « 25'500 fr. (425 x 60 fr.) »
    (AARP/167/2024). The reader may return each step as awarded, and a
    table then shows 120 fr. where the court awarded 60 fr. When the
    decision awards a total for a number of days, the rate it implies is the
    award: a daily rate given as awarded that no such total implies (within
    :data:`RATE_TOLERANCE`) is a step when a total with a stated basis
    covers it, i.e. its articles are among the total's (or it states none)
    and its days are the total's (or it states none). A decision awarding
    200 fr. for 30 days and 100 fr. for 60 days, 12'000 fr. for the 90 days,
    keeps both rates: their days are not the total's.

    Parameters
    ----------
    amounts
        One decision's amounts, each with ``amount``, ``unit``, ``days``,
        ``basis`` and ``kind``.

    Returns
    -------
    set[int]
        The positions in ``amounts`` of the steps.
    """
    totals: list[tuple[set[tuple[str, str]], float, float]] = []
    for amount in amounts:
        total, days = (
            _positive(amount.get("amount")),
            _positive(amount.get("days")),
        )
        if (
            amount.get("kind") == "awarded"
            and amount.get("unit") == "total"
            and total is not None
            and days is not None
        ):
            totals.append(
                (_articles(str(amount.get("basis") or "")), days, total / days)
            )
    implied = [rate for _, _, rate in totals]
    steps: set[int] = set()
    for position, amount in enumerate(amounts):
        rate = _positive(amount.get("amount"))
        if (
            amount.get("kind") != "awarded"
            or amount.get("unit") != "per_day"
            or rate is None
        ):
            continue
        if any(abs(rate - other) <= RATE_TOLERANCE for other in implied):
            continue
        articles = _articles(str(amount.get("basis") or ""))
        days = _positive(amount.get("days"))
        if any(
            covered
            and articles <= covered
            and (days is None or days == total_days)
            for covered, total_days, _ in totals
        ):
            steps.add(position)
    return steps


def without_calculation_steps(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """``rows`` with each decision's calculation steps as ``other`` sums.

    ``rows`` are comparables rows (one ``source_id`` per decision, see
    :func:`build_comparables`) or one decision's amounts (rows without a
    ``source_id`` are taken as one decision's); the steps
    (:func:`calculation_steps`) are no awards, so neither a comparables
    table nor the rate statistics take them. The reading stage classifies
    new reads so; this does the same for memos stored before.
    """
    by_decision: dict[str, list[int]] = {}
    for position, row in enumerate(rows):
        by_decision.setdefault(str(row.get("source_id") or ""), []).append(
            position
        )
    steps: set[int] = set()
    for positions in by_decision.values():
        steps |= {
            positions[index]
            for index in calculation_steps([rows[p] for p in positions])
        }
    return [
        {**row, "kind": "other"} if position in steps else dict(row)
        for position, row in enumerate(rows)
    ]


def memo_without_calculation_steps(memo: Mapping[str, Any]) -> dict[str, Any]:
    """A stored memo with its calculation steps as ``other`` sums.

    Memos written before the reading stage classified the steps
    (:func:`calculation_steps`) list them as awarded; the API serves them
    with the steps reclassified, in ``amounts.comparables`` and in each
    decision's ``amounts``, so the page shows what the export shows. A memo
    is returned as it is when it has neither.
    """
    result = dict(memo)
    amounts = memo.get("amounts")
    if isinstance(amounts, Mapping) and isinstance(
        amounts.get("comparables"), list
    ):
        rows = [
            row for row in amounts["comparables"] if isinstance(row, Mapping)
        ]
        result["amounts"] = {
            **amounts,
            "comparables": without_calculation_steps(rows),
        }
    case_law = memo.get("case_law")
    if isinstance(case_law, list):
        result["case_law"] = [
            {
                **decision,
                "amounts": without_calculation_steps(
                    [a for a in decision["amounts"] if isinstance(a, Mapping)]
                ),
            }
            if isinstance(decision, Mapping)
            and isinstance(decision.get("amounts"), list)
            else decision
            for decision in case_law
        ]
    return result


def build_comparables(
    decisions: list[ReadDecision], forum_canton: str = ""
) -> list[dict[str, Any]]:
    """One row per amount extracted from the numbered decisions.

    Parameters
    ----------
    decisions
        Decisions with their ids assigned.
    forum_canton
        The canton whose courts would hear the matter, or ``""``.

    Returns
    -------
    list[dict[str, Any]]
        Rows with ``source_id``, ``court``, ``canton``, ``kind``, ``year``,
        ``amount``, ``currency``, ``unit``, ``days``, ``months`` (the
        monthly wages a sum amounts to), ``daily_rate`` (the rate itself,
        or a total divided by its days), ``basis`` and
        ``context``. Awarded amounts come first, the forum canton's first
        among them; the order of the decisions is kept otherwise.
    """
    rows: list[dict[str, Any]] = []
    for decision in decisions:
        hit = decision.candidate.hit
        canton = canton_of(hit)
        year = (hit.decision_date or "")[:4]
        seen: set[
            tuple[float, str, str, float | None, str, str, float | None]
        ] = set()
        for amount in decision.amounts:
            # The same award extracted twice is one comparable.
            identity = (
                amount.amount,
                amount.currency,
                amount.unit,
                amount.days,
                amount.basis,
                amount.kind,
                amount.months,
            )
            if identity in seen:
                continue
            seen.add(identity)
            daily: float | None = None
            if amount.unit == "per_day":
                daily = amount.amount
            elif amount.unit == "total" and amount.days:
                daily = round(amount.amount / amount.days, 2)
            rows.append(
                {
                    "source_id": decision.id,
                    "court": hit.court,
                    "canton": canton,
                    "kind": amount.kind,
                    "year": int(year) if year.isdigit() else None,
                    "amount": _number(amount.amount),
                    "currency": amount.currency,
                    "unit": amount.unit,
                    "days": _number(amount.days) if amount.days else None,
                    "months": _number(amount.months)
                    if amount.months
                    else None,
                    "daily_rate": _number(daily)
                    if daily is not None
                    else None,
                    "basis": amount.basis,
                    "context": amount.context,
                }
            )

    def order(row: dict[str, Any]) -> tuple[bool, bool]:
        return (
            not is_award(row),
            not (forum_canton and row["canton"] == forum_canton),
        )

    return sorted(rows, key=order)


def is_award(row: dict[str, Any]) -> bool:
    """Whether a comparables row is a sum the court awarded (a row stored
    before kinds existed counts as one)."""
    return row.get("kind", "awarded") == "awarded"


@dataclass(frozen=True, slots=True)
class RateGroup:
    """Daily rates awarded on one legal basis, in one currency."""

    basis: str
    currency: str
    rates: tuple[float, ...]
    source_ids: tuple[str, ...]


def rate_groups(comparables: list[dict[str, Any]]) -> list[RateGroup]:
    """Group the implied daily rates awarded by legal basis and currency.

    Rows without a stated basis form their own group (``basis`` empty), so
    amounts of different bases are never mixed. One award stated twice by a
    decision (100 fr. per day, and 15'000 fr. for 150 days) counts once.
    Sums claimed, costs and other sums are not awards: they are left out.
    """
    grouped: dict[tuple[str, str], tuple[str, list[float], list[str]]] = {}
    seen: set[tuple[str, str, str, float]] = set()
    for row in comparables:
        if row["daily_rate"] is None or not is_award(row):
            continue
        key = (basis_key(row["basis"]), row["currency"])
        award = (*key, row["source_id"], float(row["daily_rate"]))
        if award in seen:
            continue
        seen.add(award)
        _, rates, ids = grouped.setdefault(key, (row["basis"], [], []))
        rates.append(float(row["daily_rate"]))
        if row["source_id"] not in ids:
            ids.append(row["source_id"])
    return [
        RateGroup(label, currency, tuple(rates), tuple(ids))
        for (_, currency), (label, rates, ids) in grouped.items()
    ]
