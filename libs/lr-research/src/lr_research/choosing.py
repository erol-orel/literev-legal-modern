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
(by ``forum_score``) are shown on top of the pool; and when the model picks
fewer of the forum's decisions than the case-law stage reserved for it
(``case_law.FORUM_MIN``), the reserved ones replace its last picks.

The ``case_law.AUTHORITY_SEATS`` decisions the others cite most
(``case_law.cited_seats``) are shown too, and put back the same way when the
model leaves them out. Each candidate carries the signals keyword scores
hide from the model: a published leading decision, how many of the
decisions found cite it, its best place in a single search, a court of the
forum canton, and the issues whose searches found it.

A failed or unusable reply keeps the case-law stage's own selection. The
model's picks keep the case-law stage's cap on practice decisions
(administrative authorities, private tribunals: ``model.practice_cap``).
"""

from __future__ import annotations

import logging
import re

from collections.abc import Callable
from typing import Any

from lr_contracts.research import LLMPort

from .case_law import FORUM_MIN, canton_of, cited_seats, forum_decisions
from .llm import SchemaError, call_json
from .model import Candidate, Plan, is_practice, practice_cap
from .prompts import choosing_messages

logger = logging.getLogger(__name__)

# How many of the best-ranked candidates the model chooses from; 0 turns the
# step off. Wider pools did not help on the gold set (60: 13/30, 100: 12/30).
CHOOSING_POOL = 60
# Decisions of the forum canton's courts shown on top of the pool.
CHOOSING_FORUM = 6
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
        would rank last; then the decisions the others cite most
        (:func:`case_law.cited_seats`) not among them yet.
    """
    candidates = ranked[: max(0, pool)]
    if not candidates:
        return candidates
    local = forum_decisions(
        ranked, forum, skip={candidate.key for candidate in candidates}
    )
    candidates += local[: max(0, CHOOSING_FORUM)]
    shown = {candidate.key for candidate in candidates}
    return candidates + [c for c in cited_seats(ranked) if c.key not in shown]


def is_forum(candidate: Candidate, forum: str) -> bool:
    """Whether ``candidate`` is a decision of the forum canton's courts."""
    return (
        bool(forum)
        and candidate.hit.level == "cantonal"
        and canton_of(candidate.hit) == forum
    )


def _put_back(
    chosen: list[Candidate],
    missing: list[Candidate],
    protected: Callable[[Candidate], bool],
) -> list[Candidate]:
    """``missing`` in place of the last picks of ``chosen`` that are not
    ``protected``, after them; as many as there are such picks."""
    if not missing:
        return chosen
    kept = list(chosen)
    for _ in missing:
        drop = next(
            (
                i
                for i in range(len(kept) - 1, -1, -1)
                if not protected(kept[i])
            ),
            None,
        )
        if drop is None:
            break
        del kept[drop]
    return kept + missing[: len(chosen) - len(kept)]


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
        of ``selected`` (best ``forum_score`` first) replace the last picks
        that are not the forum's, and come last.
    """
    if not forum:
        return chosen
    keys = {candidate.key for candidate in chosen}
    wanted = min(FORUM_MIN, sum(1 for c in selected if is_forum(c, forum)))
    missing = sorted(
        (c for c in selected if is_forum(c, forum) and c.key not in keys),
        key=lambda candidate: -candidate.forum_score,
    )[: max(0, wanted - sum(1 for c in chosen if is_forum(c, forum)))]
    return _put_back(chosen, missing, lambda c: is_forum(c, forum))


def keep_cited(
    chosen: list[Candidate],
    ranked: list[Candidate],
    forum: str,
) -> list[Candidate]:
    """Put back the decisions the others cite most that the model left out.

    Parameters
    ----------
    chosen
        The reading set, best first (after :func:`keep_forum`).
    ranked
        Every decision found, best first.
    forum
        The forum canton's code, or ``""``.

    Returns
    -------
    list[Candidate]
        ``chosen`` with the missing :func:`case_law.cited_seats` in place
        of its last picks that are neither such seats nor the forum's
        decisions, after them.
    """
    seats = cited_seats(ranked)
    seat_keys = {candidate.key for candidate in seats}
    keys = {candidate.key for candidate in chosen}
    return _put_back(
        chosen,
        [candidate for candidate in seats if candidate.key not in keys],
        lambda c: c.key in seat_keys or is_forum(c, forum),
    )


def choose_decisions(
    llm: LLMPort,
    question: str,
    plan: Plan,
    ranked: list[Candidate],
    selected: list[Candidate],
    *,
    max_decisions: int,
    pool: int = CHOOSING_POOL,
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

    Returns
    -------
    list[Candidate]
        The model's picks among :func:`chooser_pool`, best first, completed
        from ``selected`` and then ``ranked`` when it picked fewer than
        ``max_decisions``, with the forum decisions of ``selected`` and the
        decisions the others cite most it left out put back
        (:func:`keep_forum`, :func:`keep_cited`); ``selected`` unchanged when there
        is nothing to choose or the model fails. At most
        ``practice_cap(max_decisions)`` of them are practice decisions: the
        picks beyond it are left out.
    """
    candidates = chooser_pool(ranked, plan.forum_canton, pool)
    if max_decisions <= 0 or len(candidates) <= max_decisions:
        return selected
    room = practice_cap(max_decisions)
    system, user = choosing_messages(
        question,
        plan,
        candidates,
        max_decisions,
        practice=room,
        forum_keys=frozenset(
            c.key for c in candidates if is_forum(c, plan.forum_canton)
        ),
    )
    try:
        indices = call_json(
            llm,
            system=system,
            user=user,
            validate=lambda value: parse_pick(value, len(candidates)),
            max_tokens=CHOOSING_MAX_TOKENS,
        )
    except Exception:  # the reading set must not depend on this step
        logger.warning(
            "Choosing the decisions to read failed; keeping the ranked "
            "selection.",
            exc_info=True,
        )
        return selected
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
    return keep_cited(
        keep_forum(chosen, selected, plan.forum_canton),
        ranked,
        plan.forum_canton,
    )
