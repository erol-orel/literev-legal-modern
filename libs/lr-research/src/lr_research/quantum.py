"""Deterministic aggregation of the amounts courts awarded.

The writing stage receives these groups — count, lowest, highest, median and
the decisions behind them — so the memo's amounts reflect the retrieved
decisions rather than the model's memory.
"""

from __future__ import annotations

from .model import Amount, AmountGroup, ReadDecision
from .text import fold

_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "moral",
        (
            "tort moral",
            "moral",
            "genugtuung",
            "immateriel",
            "riparazione",
            "torto morale",
            "non-pecuniary",
            "non pecuniary",
        ),
    ),
    (
        "costs",
        (
            "frais",
            "depens",
            "honoraires",
            "defense",
            "avocat",
            "anwalt",
            "verteidigung",
            "parteientschadigung",
            "kosten",
            "spese",
            "onorari",
            "difesa",
            "legal fees",
            "costs and expenses",
        ),
    ),
    (
        "material",
        (
            "perte de gain",
            "manque a gagner",
            "dommage economique",
            "dommage materiel",
            "revenu",
            "erwerbsausfall",
            "verdienstausfall",
            "einkommen",
            "schaden",
            "lucro cessante",
            "perdita di guadagno",
            "danno",
            "reddito",
            "pecuniary damage",
            "loss of earnings",
            "loss of income",
        ),
    ),
)
_CATEGORY_ORDER = ("moral", "material", "costs", "other")
_UNIT_ORDER = ("per_day", "total", "percent")


def categorize(context: str) -> str:
    """Return the head of loss an amount's context describes.

    Parameters
    ----------
    context
        The amount's context, in any of the supported languages.

    Returns
    -------
    str
        ``moral``, ``costs``, ``material`` or ``other``.
    """
    folded = fold(context or "")
    for category, keywords in _CATEGORY_KEYWORDS:
        if any(keyword in folded for keyword in keywords):
            return category
    return "other"


def aggregate_amounts(decisions: list[ReadDecision]) -> list[AmountGroup]:
    """Group the amounts of the numbered decisions by kind.

    Parameters
    ----------
    decisions
        Decisions with their ids assigned.

    Returns
    -------
    list[AmountGroup]
        One group per ``(category, unit, currency)``, ordered moral damages,
        material loss, costs, other; daily rates before totals and
        percentages.
    """
    grouped: dict[tuple[str, str, str], list[tuple[Amount, str]]] = {}
    for decision in decisions:
        for amount in decision.amounts:
            key = (amount.category, amount.unit, amount.currency)
            grouped.setdefault(key, []).append((amount, decision.id))
    groups: list[AmountGroup] = []
    for (category, unit, currency), items in grouped.items():
        ids: list[str] = []
        for _, decision_id in items:
            if decision_id not in ids:
                ids.append(decision_id)
        groups.append(
            AmountGroup(
                category=category,
                unit=unit,
                currency=currency,
                values=tuple(amount.amount for amount, _ in items),
                decision_ids=tuple(ids),
                contexts=tuple(
                    f"[{decision_id}] {amount.context}"
                    for amount, decision_id in items
                    if amount.context
                ),
            )
        )
    groups.sort(
        key=lambda g: (
            _CATEGORY_ORDER.index(g.category),
            _UNIT_ORDER.index(g.unit) if g.unit in _UNIT_ORDER else 9,
            g.currency,
        )
    )
    return groups
