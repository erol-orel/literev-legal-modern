"""Choosing the decisions to read with the model.

The case-law stage ranks the decisions its keyword searches found by rank
fusion and fills the reading set by quotas (issue, court level, leading,
forum, adverse). Keyword scores cannot tell a decision on the same legal issue
from one that only shares its words, so the model is shown the best
``CHOOSING_POOL`` candidates (citation, title, matched passages) and picks
the ones worth reading, best first. Replayed on the research gold set, this
lifted the gold decisions read from 6 to 13 of 30 with the same 12 slots,
while the quotas applied to the model's order kept only 9 to 10.

The decisions of the forum canton's courts found by its own searches alone
have no keyword score and rank last, so the best ``CHOOSING_FORUM`` of them
(by ``forum_score``) are shown on top of the pool. So are up to
``CHOOSING_TOP_EXTRA`` decisions one search ranked within the first
``CHOOSING_TOP_RANK + 1`` of their court level but few others found, best
place first: the fusion ranks a decision many searches return mid-list
above one a single precise search puts first (research 32 and 33: 8 of 22
gold cases were ranked 1st to 8th by a search and 68th to 2,175th after
fusion). And when the model picks
fewer of the forum's decisions than the case-law stage reserved for it
(``case_law.FORUM_MIN``), the reserved ones replace its last picks whose
issues the other decisions read still cover (else its last picks).

Each candidate carries the signals keyword scores hide from the model: a
published leading decision, how many of the decisions found cite it, its
best place in a single search, a court of the forum canton, and the issues
whose searches found it. The model still left out decisions the others
cite (research 32: ATF 143 IV 339, the daily rate of moral damages, cited by
five decisions found), so the ``AUTHORITY_READS`` most cited authorities of
the pool are read whatever it picks (:func:`keep_authorities`).

The model's picks vary from run to run on the same pool (research 46 and 47:
2 and 4 of 11 gold decisions read), and with the order the candidates are
shown in. It is asked ``CHOOSING_PASSES`` times, in parallel, each time with
the pool in another order (as ranked, reversed, interleaved by court level),
and the decisions most passes pick are read first (:func:`vote`).

A failed or unusable reply keeps the case-law stage's own selection. The
model's picks keep the case-law stage's cap on practice decisions
(administrative authorities, private tribunals: ``model.practice_cap``).
"""

from __future__ import annotations

import logging
import re

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from lr_contracts.research import LLMPort

from . import case_law
from .llm import SchemaError, call_json
from .model import Candidate, Plan, is_practice, practice_cap
from .prompts import choosing_messages

logger = logging.getLogger(__name__)

# How many of the best-ranked candidates the model chooses from; 0 turns the
# step off. Wider pools did not help on the gold set (60: 13/30, 100: 12/30).
CHOOSING_POOL = 60
# Decisions of the forum canton's courts shown on top of the pool.
CHOOSING_FORUM = 6
# Decisions a search ranked within the first CHOOSING_TOP_RANK + 1 of their
# court level shown on top of the pool and the forum's, best place first
# (then the fused rank); 0 extra turns it off. Not yet measured on the
# server's replay: sweep both with scripts/replay_retrieval.py --set.
CHOOSING_TOP_RANK = 4
CHOOSING_TOP_EXTRA = 12
# The most cited authorities of the pool (cited by at least
# authority.COCITED_MIN of the decisions found) read whatever the model
# picks; 0 turns it off.
AUTHORITY_READS = 2
# How many times the model chooses, each pass seeing the pool in another
# order; 1 is a single pass in ranked order.
CHOOSING_PASSES = 3
CHOOSING_MAX_TOKENS = 1000
_ID_RE = re.compile(r"^\s*c?(\d+)\s*$", re.IGNORECASE)


def parse_pick(value: dict[str, Any], size: int) -> list[int]:
    """Indices of the candidates the model picked, in its order.

    Parameters
    ----------
    value
        The model's JSON object: ``{"pick": ["c3", "c0", ...]}``.
    size
        How many candidates the model was shown.

    Returns
    -------
    list[int]
        Valid indices, without duplicates, best first.

    Raises
    ------
    SchemaError
        When ``pick`` is missing, not a list, or names no valid candidate.
    """
    pick = value.get("pick")
    if not isinstance(pick, list):
        raise SchemaError(
            '"pick" must be a list of candidate ids such as "c3"'
        )
    indices: list[int] = []
    for item in pick:
        match = _ID_RE.match(str(item))
        if match is None:
            continue
        index = int(match.group(1))
        if 0 <= index < size and index not in indices:
            indices.append(index)
    if not indices:
        raise SchemaError(
            f'"pick" names none of the candidate ids c0 to c{size - 1}'
        )
    return indices


def chooser_pool(
    ranked: list[Candidate], forum: str, pool: int = CHOOSING_POOL
) -> list[Candidate]:
    """The candidates the model chooses from.

    Parameters
    ----------
    ranked
        Every decision found, best first.
    forum
        The forum canton's code, or ``""``.
    pool
        How many of ``ranked`` to show (``CHOOSING_POOL``; 0: none).

    Returns
    -------
    list[Candidate]
        The best ``pool`` of ``ranked``, then up to ``CHOOSING_FORUM``
        decisions of the forum's courts not among them, best
        ``forum_score`` first: found by the forum's searches alone, they
        would rank last. Then up to ``CHOOSING_TOP_EXTRA`` decisions not
        shown yet whose best place in a search (``best_rank``, within their
        court level) is at most ``CHOOSING_TOP_RANK``, best place first,
        then in ``ranked`` order.
    """
    candidates = ranked[: max(0, pool)]
    if not candidates:
        return candidates
    shown = {candidate.key for candidate in candidates}
    local = case_law.forum_decisions(ranked, forum, skip=shown)[
        : max(0, CHOOSING_FORUM)
    ]
    shown.update(candidate.key for candidate in local)
    top = sorted(
        (
            candidate
            for candidate in ranked
            if candidate.key not in shown
            and candidate.contributions
            and candidate.best_rank <= CHOOSING_TOP_RANK
        ),
        key=lambda candidate: candidate.best_rank,
    )
    return candidates + local + top[: max(0, CHOOSING_TOP_EXTRA)]


def pass_orders(candidates: list[Candidate], passes: int) -> list[list[int]]:
    """The order each pass shows the pool in, as indices of ``candidates``.

    The first pass shows them as ranked, the second reversed, the third
    interleaved by court level (one of each level in turn, each level in
    ranked order); further passes rotate the ranked order.
    """
    size = len(candidates)
    ranked = list(range(size))
    orders = [ranked, ranked[::-1]]
    by_level: dict[str, list[int]] = {}
    for index, candidate in enumerate(candidates):
        by_level.setdefault(candidate.hit.level, []).append(index)
    queues = list(by_level.values())
    interleaved: list[int] = []
    while any(queues):
        for queue in queues:
            if queue:
                interleaved.append(queue.pop(0))
    orders.append(interleaved)
    for turn in range(3, max(passes, 1)):
        shift = turn * size // max(passes, 1)
        orders.append(ranked[shift:] + ranked[:shift])
    return orders[: max(passes, 1)]


def vote(picks: list[list[int]]) -> list[int]:
    """The candidates the passes picked, as one order.

    The candidates more passes picked come first; among them, the better
    their mean place in the picks, then the better their rank.
    """
    tally: dict[int, list[int]] = {}
    for pick in picks:
        for place, index in enumerate(pick):
            tally.setdefault(index, []).append(place)
    return sorted(
        tally,
        key=lambda index: (
            -len(tally[index]),
            sum(tally[index]) / len(tally[index]),
            index,
        ),
    )


def is_forum(candidate: Candidate, forum: str) -> bool:
    """Whether ``candidate`` is a decision of the forum canton's courts."""
    return (
        bool(forum)
        and candidate.hit.level == "cantonal"
        and case_law.canton_of(candidate.hit) == forum
    )


def _shown_issues(candidate: Candidate) -> list[str]:
    """The issues a candidate stands for: those it ranks high for, else
    every issue whose searches found it (as the model is shown)."""
    return candidate.strong_issues or candidate.issues


def _covered(
    picks: list[Candidate], index: int, added: list[Candidate]
) -> bool:
    """Whether the other ``picks`` and ``added`` stand for every issue of
    ``picks[index]``."""
    rest = [*picks[:index], *picks[index + 1 :], *added]
    return all(
        any(issue in _shown_issues(other) for other in rest)
        for issue in _shown_issues(picks[index])
    )


def keep_forum(
    chosen: list[Candidate],
    selected: list[Candidate],
    forum: str,
) -> list[Candidate]:
    """Put back the forum decisions the model left out.

    Parameters
    ----------
    chosen
        The model's reading set, best first.
    selected
        The case-law stage's selection, which reads up to ``FORUM_MIN``
        decisions of the forum's courts.
    forum
        The forum canton's code, or ``""``.

    Returns
    -------
    list[Candidate]
        ``chosen`` when it holds as many of the forum's decisions as
        ``selected`` does (up to ``FORUM_MIN``); otherwise the missing ones
        of ``selected`` (best ``forum_score`` first) come last, each in
        place of a pick that is not the forum's: the last one whose issues
        (those the model is shown: ``strong_issues``, else ``issues``) the
        other decisions read still cover, else the last one. At most
        ``FORUM_MIN`` of the model's picks are replaced.
    """
    if not forum:
        return chosen
    keys = {candidate.key for candidate in chosen}
    wanted = min(
        case_law.FORUM_MIN, sum(1 for c in selected if is_forum(c, forum))
    )
    missing = sorted(
        (c for c in selected if is_forum(c, forum) and c.key not in keys),
        key=lambda candidate: -candidate.forum_score,
    )[: max(0, wanted - sum(1 for c in chosen if is_forum(c, forum)))]
    kept = list(chosen)
    for _ in missing:
        others = [i for i in range(len(kept)) if not is_forum(kept[i], forum)]
        if not others:
            break
        # The forum decisions read once this pick is dropped.
        added = missing[: len(chosen) - len(kept) + 1]
        drop = next(
            (i for i in reversed(others) if _covered(kept, i, added)),
            others[-1],
        )
        del kept[drop]
    return kept + missing[: len(chosen) - len(kept)]


def keep_authorities(
    chosen: list[Candidate],
    candidates: list[Candidate],
    forum: str,
    max_decisions: int,
) -> list[Candidate]:
    """Read the pool's most cited authorities the model left out.

    Parameters
    ----------
    chosen
        The reading set, best first.
    candidates
        The pool the model chose from (:func:`chooser_pool`).
    forum
        The forum canton's code, or ``""``.
    max_decisions
        How many decisions to read.

    Returns
    -------
    list[Candidate]
        ``chosen`` with the ``AUTHORITY_READS`` most cited authorities of
        ``candidates`` (an ``authority`` bonus: cited by at least
        ``authority.COCITED_MIN`` of the decisions found; most cited first,
        then pool order; no practice decision) at the end. Each missing one
        fills a free slot, else takes the place of the last pick that is
        neither the forum's nor an authority and whose issues the other
        decisions read still cover; with no such pick it is left out.
    """
    if AUTHORITY_READS <= 0:
        return chosen
    most_cited = sorted(
        (
            candidate
            for candidate in candidates
            if candidate.authority > 0 and not is_practice(candidate.hit)
        ),
        key=lambda candidate: -candidate.cited_by,
    )[:AUTHORITY_READS]
    keys = {candidate.key for candidate in chosen}
    kept = list(chosen)
    for authority in (c for c in most_cited if c.key not in keys):
        if len(kept) < max_decisions:
            kept.append(authority)
            continue
        drop = next(
            (
                index
                for index in reversed(range(len(kept)))
                if not is_forum(kept[index], forum)
                and kept[index].authority <= 0
                and _covered(kept, index, [authority])
            ),
            None,
        )
        if drop is None:
            continue
        del kept[drop]
        kept.append(authority)
    return kept


def choose_decisions(
    llm: LLMPort,
    question: str,
    plan: Plan,
    ranked: list[Candidate],
    selected: list[Candidate],
    *,
    max_decisions: int,
    pool: int = CHOOSING_POOL,
    trace: dict[str, Any] | None = None,
) -> list[Candidate]:
    """The decisions to read, chosen by the model among the best ranked.

    Parameters
    ----------
    llm
        The chat-model port.
    question
        The lawyer's question.
    plan
        The planner's analysis.
    ranked
        Every decision found, best first.
    selected
        The case-law stage's own reading set, kept when the model fails.
    max_decisions
        How many decisions to read.
    pool
        How many of ``ranked`` the model chooses from (``CHOOSING_POOL``).
    trace
        Filled, when given, with each pass's picks (``passes``, citations
        best first; ``null`` for a pass that failed) and the reading set
        (``chosen``), for the memo's ``search_trace``.

    Returns
    -------
    list[Candidate]
        The passes' picks among :func:`chooser_pool` (``CHOOSING_PASSES``
        passes, each seeing the pool in another order: :func:`pass_orders`,
        merged by :func:`vote`), best first, completed
        from ``selected`` and then ``ranked`` when it picked fewer than
        ``max_decisions``, with the forum decisions of ``selected`` it left
        out put back (:func:`keep_forum`); ``selected`` unchanged when there
        is nothing to choose or every pass fails. At most
        ``practice_cap(max_decisions)`` of them are practice decisions: the
        picks beyond it are left out. The pool's most cited authorities
        the model left out are then put back (:func:`keep_authorities`).
    """
    candidates = chooser_pool(ranked, plan.forum_canton, pool)
    if max_decisions <= 0 or len(candidates) <= max_decisions:
        return selected
    room = practice_cap(max_decisions)
    forum_keys = frozenset(
        c.key for c in candidates if is_forum(c, plan.forum_canton)
    )

    def one_pass(order: list[int]) -> list[int] | None:
        shown = [candidates[index] for index in order]
        system, user = choosing_messages(
            question,
            plan,
            shown,
            max_decisions,
            practice=room,
            forum_keys=forum_keys,
        )
        try:
            picked = call_json(
                llm,
                system=system,
                user=user,
                validate=lambda value: parse_pick(value, len(shown)),
                max_tokens=CHOOSING_MAX_TOKENS,
            )
        except Exception:  # the reading set must not depend on this step
            logger.warning(
                "A pass choosing the decisions to read failed.", exc_info=True
            )
            return None
        return [order[index] for index in picked]

    orders = pass_orders(candidates, CHOOSING_PASSES)
    if len(orders) == 1:
        picks = [one_pass(orders[0])]
    else:
        with ThreadPoolExecutor(max_workers=len(orders)) as executor:
            picks = list(executor.map(one_pass, orders))
    if trace is not None:
        trace["passes"] = [
            None
            if pick is None
            else [candidates[index].hit.citation for index in pick]
            for pick in picks
        ]
    done = [pick for pick in picks if pick is not None]
    if not done:
        logger.warning(
            "Choosing the decisions to read failed; keeping the ranked "
            "selection."
        )
        return selected
    indices = vote(done)
    chosen: list[Candidate] = []
    keys: set[tuple[str, str]] = set()
    practice = 0
    for candidate in [candidates[i] for i in indices] + selected + ranked:
        if len(chosen) >= max_decisions:
            break
        if candidate.key in keys:
            continue
        if is_practice(candidate.hit):
            if practice >= room:
                continue
            practice += 1
        chosen.append(candidate)
        keys.add(candidate.key)
    kept = keep_authorities(
        keep_forum(chosen, selected, plan.forum_canton),
        candidates,
        plan.forum_canton,
        max_decisions,
    )
    if trace is not None:
        trace["chosen"] = [candidate.hit.citation for candidate in kept]
    return kept
