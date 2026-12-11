"""The amounts courts awarded, as comparables — computed, never written.

The writing stage and the memo get one row per amount extracted from a
decision read (court, canton, kind, year, amount, days compensated, implied
daily rate, legal basis), and daily-rate statistics of the amounts awarded
(never those claimed, nor costs), computed within one legal basis only:
200 fr. for an unjustified detention, 35 fr. for excess detention and 50 fr.
for unlawful conditions are different things and are never averaged together.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .case_law import canton_of
from .model import ReadDecision
from .references import parse_reference


def _number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def basis_key(basis: str) -> str:
    """A canonical key for a legal basis (``Art. 429 Abs. 1 lit. c StPO`` and
    ``art. 429 al. 1 let. c CPP`` are the same); ``""`` when none."""
    reference = parse_reference(basis)
    if reference is None:
        return ""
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
