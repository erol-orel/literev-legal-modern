"""Choosing the decisions to read with the model.

The case-law stage ranks the decisions its keyword searches found by rank
fusion and fills the reading set by quotas (issue, court level, leading,
forum, adverse). Keyword scores cannot tell a decision on the same legal issue
from one that only shares its words, so the model is shown the best
``CHOOSING_POOL`` candidates (citation, title, matched passages) and picks
the ones worth reading, best first. Replayed on the research gold set, this
lifted the gold decisions read from 6 to 13 of 30 with the same 12 slots,
while the quotas applied to the model's order kept only 9 to 10.

A failed or unusable reply keeps the case-law stage's own selection. The
model's picks keep the case-law stage's cap on practice decisions
(administrative authorities, private tribunals: ``model.practice_cap``).
"""

from __future__ import annotations

import logging
import re

from typing import Any

from lr_contracts.research import LLMPort

from .llm import SchemaError, call_json
from .model import Candidate, Plan, is_practice, practice_cap
from .prompts import choosing_messages

logger = logging.getLogger(__name__)

# How many of the best-ranked candidates the model chooses from; 0 turns the
# step off. Wider pools did not help on the gold set (60: 13/30, 100: 12/30).
CHOOSING_POOL = 60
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
        The model's picks, best first, completed from ``selected`` and then
        ``ranked`` when it picked fewer than ``max_decisions``; ``selected``
        unchanged when there is nothing to choose or the model fails. At
        most ``practice_cap(max_decisions)`` of them are practice decisions:
        the picks beyond it are left out.
    """
    candidates = ranked[: max(0, pool)]
    if max_decisions <= 0 or len(candidates) <= max_decisions:
        return selected
    room = practice_cap(max_decisions)
    system, user = choosing_messages(
        question, plan, candidates, max_decisions, practice=room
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
    return chosen
