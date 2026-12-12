"""The keyword-search budget: which planned searches run.

The planner writes, per issue, two to four keyword queries in each query
language, one or two adverse ones per language and two to five for the
ECHR: 70 to 150 searches for a question of six to eight issues.
:func:`lr_research.case_law.build_searches` lists them best first (each
issue's first query before its second, rule queries before adverse ones,
queries with the same words merged); :func:`budget_searches` trims that list
to ``case_law.MAX_SEARCHES``:

1. **Near duplicates are merged.** Two searches of the same kind, language
   and scope whose significant words (numbers, and words longer than two
   letters, folded, a final « s » and then the final « e »s dropped from the
   longer ones, so « indemnités » and « indemnité », « injustifiée » and
   « injustifié » are one word) overlap by ``NEAR_DUPLICATE`` or more
   (Jaccard) return nearly the same
   decisions: the later one is left out and its issues join the earlier
   one's. No other stemming: « Untersuchungshaft » and
   « Untersuchungsrichter » stay two words.
2. **Each language keeps its share.** The Swiss searches of each query
   language form one queue and the ECHR searches another; the queues give
   one search each in turn (the question's language first, the ECHR last)
   until the budget is spent, the ECHR queue stopping at
   ``MAX_ECHR_SEARCHES``. The federal courts publish in French, German and
   Italian, and a search only finds decisions in its own language (or
   untagged), so a leading decision written in German is found by the
   German searches alone: a French question keeps its German searches. A
   language with fewer searches leaves its share to the others. Within a
   queue the order of ``build_searches`` holds, so the searches left out are
   each language's last: third and fourth queries and second adverse ones.
"""

from __future__ import annotations

import dataclasses
import re

from typing import TYPE_CHECKING

from .text import fold

if TYPE_CHECKING:  # case_law imports this module when it builds searches
    from .case_law import Search

# Searches of the ECHR run at most, within the budget.
MAX_ECHR_SEARCHES = 12
# Jaccard overlap of two queries' words from which they are one search.
NEAR_DUPLICATE = 0.8
# Words longer than this lose a final "s", then their final "e"s.
INFLECTED_CHARS = 4
ECHR_LANE = "echr"


def _stem(word: str) -> str:
    """``word`` without a final « s », then its final « e »s, when long."""
    if len(word) > INFLECTED_CHARS:
        return word.removesuffix("s").rstrip("e")
    return word


def query_stems(query: str) -> frozenset[str]:
    """The stems of a query's significant words.

    Parameters
    ----------
    query
        A keyword query.

    Returns
    -------
    frozenset[str]
        Its numbers (an article: « art. 5 » and « art. 6 » differ) and its
        words longer than two letters, folded (lower case, no accents),
        without a final « s » and then their final « e »s when longer than
        ``INFLECTED_CHARS`` letters.
    """
    return frozenset(
        _stem(word)
        for word in re.findall(r"\w+", fold(query))
        if len(word) > 2 or word.isdigit()
    )


def overlap(first: frozenset[str], second: frozenset[str]) -> float:
    """The Jaccard overlap of two queries' stems (:func:`query_stems`)."""
    union = first | second
    return len(first & second) / len(union) if union else 1.0


def _scope(search: Search) -> tuple[object, ...]:
    """What a search runs against: only searches of one scope merge."""
    return (
        search.language,
        search.kind,
        search.adverse,
        search.sources,
        search.cantons,
    )


def merge_near_duplicates(searches: list[Search]) -> list[Search]:
    """Merge the searches whose queries are near duplicates.

    Parameters
    ----------
    searches
        Searches, best first.

    Returns
    -------
    list[Search]
        The searches in the same order without the near duplicates of an
        earlier one (same scope, stems overlapping by ``NEAR_DUPLICATE`` or
        more), whose issues the earlier one takes on.
    """
    kept: list[Search] = []
    stems: list[frozenset[str]] = []
    for search in searches:
        words = query_stems(search.query)
        twin = next(
            (
                index
                for index, other in enumerate(kept)
                if _scope(other) == _scope(search)
                and overlap(stems[index], words) >= NEAR_DUPLICATE
            ),
            None,
        )
        if twin is None:
            kept.append(search)
            stems.append(words)
            continue
        known = kept[twin]
        extra = tuple(i for i in search.issues if i not in known.issues)
        if extra:
            kept[twin] = dataclasses.replace(
                known, issues=(*known.issues, *extra)
            )
    return kept


def budget_searches(
    searches: list[Search], *, language: str, limit: int
) -> tuple[list[Search], list[Search]]:
    """Keep at most ``limit`` searches, each language its share.

    Parameters
    ----------
    searches
        The keyword searches (rule, adverse and ECHR), best first.
    language
        The question's language, whose queue gives first.
    limit
        How many searches to keep (``case_law.MAX_SEARCHES``).

    Returns
    -------
    tuple[list[Search], list[Search]]
        The searches kept, taken in turn from each language's queue, and
        those left out, queue by queue in the same order. Near duplicates
        (:func:`merge_near_duplicates`) are in neither: their issues were
        merged into the search they duplicate.
    """
    from .case_law import search_kind

    queues: dict[str, list[Search]] = {}
    for search in merge_near_duplicates(searches):
        lane = ECHR_LANE if search_kind(search) == "echr" else search.language
        queues.setdefault(lane, []).append(search)
    lanes = sorted(
        queues, key=lambda lane: (lane == ECHR_LANE, lane != language)
    )
    taken = dict.fromkeys(lanes, 0)

    def room(lane: str) -> bool:
        cap = MAX_ECHR_SEARCHES if lane == ECHR_LANE else len(queues[lane])
        return taken[lane] < min(cap, len(queues[lane]))

    kept: list[Search] = []
    while len(kept) < limit and any(room(lane) for lane in lanes):
        for lane in lanes:
            if len(kept) >= limit:
                break
            if room(lane):
                kept.append(queues[lane][taken[lane]])
                taken[lane] += 1
    dropped = [
        search for lane in lanes for search in queues[lane][taken[lane] :]
    ]
    return kept, dropped
