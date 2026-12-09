"""One candidate per decision when two sources hold the same decision.

The Geneva rulings of the Chambre des assurances sociales are both in
``chambre_administrative`` (the court's export) and in ``ge_cj_014``
(entscheidsuche.ch), those of the Chambre constitutionnelle in
``chambre_administrative`` and ``ge_cj_015``. The two records have
different keys, so each search could return the decision twice. They are
matched here by their decision number (``ATAS/1030/2014``, the ``citation``
of both; :func:`lr_legal.identity_keys`, the rule projects use too), and
every copy is replaced by the richer record, filled with what only the other
holds. A hit carries no case number apart from its citation, so a copy whose
header gave no number (cited by its case number) is not merged: shown twice
rather than merged with another instance's decision of the same case. A
copy with the whole text is preferred to one whose text is cut
(``truncated``), whatever else it holds.
"""

from __future__ import annotations

import dataclasses
import math

from typing import Any

from lr_contracts.research import CaseLawHit
from lr_legal import DecisionRecord, duplicate_groups, identity_keys

# The fields compared to tell the richer record, and filled from the other
# copies when the richer one lacks them.
_FILLED_FIELDS = ("summary", "title", "url", "language", "decision_date")


def _richness(hit: CaseLawHit) -> int:
    """The whole text first, then how many of :data:`_FILLED_FIELDS`."""
    filled = sum(bool(getattr(hit, name)) for name in _FILLED_FIELDS)
    return (0 if hit.truncated else len(_FILLED_FIELDS) + 1) + filled


def _filled(kept: CaseLawHit, others: list[CaseLawHit]) -> CaseLawHit:
    """``kept`` with its empty fields taken from the first copy having them."""
    changes: dict[str, Any] = {}
    for name in _FILLED_FIELDS:
        if getattr(kept, name):
            continue
        for other in others:
            if getattr(other, name):
                changes[name] = getattr(other, name)
                break
    return dataclasses.replace(kept, **changes) if changes else kept


def _better(score: float, other: float) -> float:
    """The higher of two scores, a non-finite one counting as lowest."""
    if not math.isfinite(other):
        return score
    if not math.isfinite(score):
        return other
    return max(score, other)


def merge_duplicates(
    results: list[list[CaseLawHit]],
) -> list[list[CaseLawHit]]:
    """Replace the copies of one decision by its richer record.

    Parameters
    ----------
    results
        The hits of each search.

    Returns
    -------
    list[list[CaseLawHit]]
        The same lists in which every copy of a decision held by several
        sources (same court level; see :func:`lr_legal.duplicate_groups`)
        is its kept record: a copy with its whole text before a
        ``truncated`` one, then the copy with most of summary, title, URL,
        language and date (ties: the first found), those it lacks taken
        from the other copies. A copy keeps its own score and passages; a
        decision found twice in one search appears once, at its first
        place, with the better score and the passages of both. Lists
        without duplicates are returned as they are.
    """
    unique: dict[tuple[str, str], CaseLawHit] = {}
    for hits in results:
        for hit in hits:
            unique.setdefault((hit.source, hit.record_key), hit)
    hits_once = list(unique.values())
    records = [
        DecisionRecord(
            source=hit.source,
            level=hit.level,
            keys=identity_keys(
                [hit.citation],
                canton=hit.canton,
                decision_date=hit.decision_date,
            ),
            richness=_richness(hit),
        )
        for hit in hits_once
    ]
    kept: dict[tuple[str, str], CaseLawHit] = {}
    for group in duplicate_groups(records):
        copies = [hits_once[index] for index in group]
        merged = _filled(copies[0], copies[1:])
        for copy in copies:
            kept[(copy.source, copy.record_key)] = merged
    if not kept:
        return results
    return [_replaced(hits, kept) for hits in results]


def _replaced(
    hits: list[CaseLawHit], kept: dict[tuple[str, str], CaseLawHit]
) -> list[CaseLawHit]:
    merged: list[CaseLawHit] = []
    places: dict[tuple[str, str], int] = {}
    for hit in hits:
        record = kept.get((hit.source, hit.record_key))
        if record is None:
            merged.append(hit)
            continue
        key = (record.source, record.record_key)
        place = places.get(key)
        if place is None:
            places[key] = len(merged)
            merged.append(
                dataclasses.replace(
                    record, score=hit.score, passages=hit.passages
                )
            )
            continue
        first = merged[place]
        merged[place] = dataclasses.replace(
            first,
            score=_better(first.score, hit.score),
            passages=tuple(dict.fromkeys((*first.passages, *hit.passages))),
        )
    return merged
