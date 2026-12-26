"""Choosing the decisions to read with the model.

The case-law stage ranks the decisions its keyword searches found by rank
fusion and fills the reading set by quotas (issue, court level, leading,
forum, adverse). Keyword scores cannot tell a decision on the same legal issue
from one that only shares its words, so the model is shown the best
``CHOOSING_POOL`` candidates (citation, title, matched passages) and picks
the ones worth reading, best first. Replayed on the research gold set, this
lifted the gold decisions read from 6 to 13 of 30 with the same 12 slots,
while the quotas applied to the model's order kept only 9 to 10.

When the question names the forum canton, its courts' decisions are chosen
apart: they are ranked against each other (``forum_score``), not against
the Federal Court's, and the model is shown the best
``CHOOSING_FORUM_POOL`` of them in a call of its own, run beside the main
one, to fill the forum's reading slots (``case_law.forum_reads``) with the
practice the judge will follow. The main pool holds the other decisions.
Research 219 and 220 read 7 and 2 of the forum's decisions: the forum had
12 places in a pool of 66 and a minimum of 2 reads, so its share depended
on the model's draw, and its decisions ranked by their best hit alone.
Up to ``CHOOSING_TOP_EXTRA`` decisions one search ranked within the first
``CHOOSING_TOP_RANK + 1`` of their court level but few others found, best
place first: the fusion ranks a decision many searches return mid-list
above one a single precise search puts first (research 32 and 33: 8 of 22
gold cases were ranked 1st to 8th by a search and 68th to 2,175th after
fusion). Decisions in another language than the question's (leading ones
excepted) take at most ``CHOOSING_OTHER_LANGUAGE_SHARE`` of the pool: every
Italian query returns the same few Italian decisions, which gather many
contributions and took 17 of the first 60 places of a French question
(G1).

Each candidate carries the signals keyword scores hide from the model: a
published leading decision, how many of the decisions found cite it, its
best place in a single search, a court of the forum canton, and the issues
whose searches found it. The model still left out decisions the others
cite (research 32: ATF 143 IV 339, the daily rate of moral damages, cited by
five decisions found), so the ``AUTHORITY_READS`` most cited authorities of
the pool are read whatever it picks (:func:`keep_authorities`). When the
decisions of the pool state daily rates in their passages, the one stating
the lowest is read beside the picks (:func:`keep_low_award`): the memo's
range starts at the lowest rate the decisions read award
(``content_rules.comparable_low_rate``), and the model picked the decisions
at CHF 150 to 200 a day (G1, candidate F: the decisions awarding CHF 100 a
day were in the pool in two runs of three, never picked). The decisions of
the forum canton's courts found beyond the pool count too
(:func:`low_award_pool`): Geneva's awards rarely reach the pool, and in 4
of 12 stored G1 runs ACPR/434/2014, a gold award at CHF 100 a day ranked
124th to 2,360th, was the one whose passages stated the lowest rate.

The model also left out leading decisions the fusion ranks on top of the
pool (G1, candidate H, run 1: ATF 146 IV 332, 143 IV 339 and 137 IV 352,
ranked 3rd, 12th and 13th, while the five other runs of G and H missed at
most one gold decision of their pool each), so the ``TOP_LEADING_READS``
best ranked ATF among the first ``TOP_LEADING_RANK`` of the pool are read
beside the picks (:func:`keep_top_leading`), and so are the first
``FIRST_LEADING_READS`` ATF of the pool a single search ranked first: ATF
146 IV 332, first of a search but fused far down the pool, was left out in
four of 18 stored G1 runs. Not the ECtHR's Grand Chamber
cases: Naït-Liman v. Switzerland ranked among the first 20 of the pool in 12
of the 21 runs of G2 to G8 (employment, tenancy, debt collection, data
protection), and the model never read it.

A failed or unusable reply keeps the case-law stage's own selection (for
the forum's call, its best decisions by ``forum_score``), with the pool's
most cited authorities put back all the same, and the memo's
``search_trace.chooser`` (``forum_chooser``) says so
(``fallback:<error type>``). The model's
picks keep the case-law stage's cap on practice decisions (administrative
authorities, private tribunals: ``model.practice_cap``).
"""

from __future__ import annotations

import logging
import re

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from lr_contracts.research import LLMPort

from . import case_law
from .content_rules import LOW_RATE_FLOOR, per_day_rates
from .llm import SchemaError, call_json
from .model import Candidate, Plan, is_practice, practice_cap
from .prompts import CHOOSING_FORUM_SYSTEM, choosing_messages

logger = logging.getLogger(__name__)

# How many of the best-ranked candidates the model chooses from; 0 turns the
# step off. Wider pools did not help on the gold set (60: 13/30, 100: 12/30).
# Six of its places went to the forum (60 and 6 before): replayed on 55
# stored runs (27 of G1, 28 of G2 to G8), 54 and 12 put 0.41 more gold
# decisions of G1 in the pool (Geneva's awards, first of a forum search and
# ranked 100th to 600th by the fusion) and one fewer in one run of G2 to G8.
CHOOSING_POOL = 54
# Decisions of the forum canton's courts the model chooses the forum's
# reading slots from, best forum_score first.
CHOOSING_FORUM_POOL = 30
# Then that many more: the best of the forum's own searches (forum_own),
# which rank the comparable cases where searches of every court bring up the
# forum's older decisions (docs/legal-research.md, replay of nine plans).
CHOOSING_FORUM_OWN = 10
# Share of CHOOSING_POOL the decisions in another language than the
# question's (leading ones excepted) take at most, unless nothing else is
# left. The language pools differ in size: every Italian query returns the
# same few Italian decisions, which then gather many contributions and took
# 17 of the first 60 places of a French question (G1, 27 stored runs). On
# the 55 runs, 0.15 put 0.33 more gold decisions of G1 in the pool and 0.07
# more of G2 to G8 (0.25: 0.22 and 0.04; 0.10: 0.44 and 0.07).
CHOOSING_OTHER_LANGUAGE_SHARE = 0.15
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
# Decisions of the pool whose passages state the lowest daily rate (at
# least content_rules.LOW_RATE_FLOOR of the highest stated) read beside the
# picks (:func:`keep_low_award`), when at least LOW_AWARD_MIN decisions of
# the pool state one; 0 turns it off.
LOW_AWARD_READS = 1
LOW_AWARD_MIN = 2
# Whether the forum canton's decisions found beyond the pool count for the
# low award (:func:`low_award_pool`).
LOW_AWARD_FORUM = True
# Leading decisions of the Federal Court (ATF series) among the first
# TOP_LEADING_RANK candidates of the pool read beside the picks
# (:func:`keep_top_leading`), at most TOP_LEADING_READS of them, best ranked
# first; 0 turns it off. Simulated on the 33 stored runs of A, G and H: 6
# gold decisions gained on G1, 2 reads more per run on G2 to G8.
TOP_LEADING_RANK = 10
TOP_LEADING_READS = 3
# Leading decisions of the Federal Court a single search ranked first in its
# court level (``best_rank`` 0) anywhere in the pool, read beside the picks
# after the ones above, pool order, at most FIRST_LEADING_READS of them; 0
# turns it off. Simulated on 32 stored runs: 6 gold decisions gained on 18
# G1 runs (ATF 146 IV 332 in four), none on 14 runs of G2 to G8, 2 reads
# more per run (reading every such decision: 4.9 reads more on G1 for the
# same gain, 11.4 on G2 to G8).
FIRST_LEADING_READS = 2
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
        The best ``pool`` of ``ranked``, of which the decisions in another
        language than the question's (``language_factor`` below 1: leading
        ones excepted) take at most ``CHOOSING_OTHER_LANGUAGE_SHARE``
        unless nothing else is left, the decisions of the forum's courts
        left out (they have a pool of their own: :func:`forum_pool`).
        Then up to ``CHOOSING_TOP_EXTRA`` decisions not
        shown yet whose best place in a search (``best_rank``, within their
        court level) is at most ``CHOOSING_TOP_RANK``, best place first,
        then in ``ranked`` order.
    """
    if pool <= 0 or not ranked:
        return []
    ranked = [c for c in ranked if not is_forum(c, forum)]
    foreign_cap = int(CHOOSING_OTHER_LANGUAGE_SHARE * pool)
    shown: set[tuple[str, str]] = set()
    candidates: list[Candidate] = []

    def fill(size: int) -> None:
        foreign = sum(1 for c in candidates if c.language_factor < 1.0)
        for capped in (True, False):
            for candidate in ranked:
                if len(candidates) >= size:
                    return
                if candidate.key in shown:
                    continue
                if candidate.language_factor < 1.0:
                    if capped and foreign >= foreign_cap:
                        continue
                    foreign += 1
                candidates.append(candidate)
                shown.add(candidate.key)

    fill(pool)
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
    return candidates + top[: max(0, CHOOSING_TOP_EXTRA)]


def forum_pool(ranked: list[Candidate], forum: str) -> list[Candidate]:
    """The forum's decisions the model chooses the forum's slots from: the
    best ``CHOOSING_FORUM_POOL`` by ``forum_score``, then up to
    ``CHOOSING_FORUM_OWN`` more, the best by ``forum_own`` (what the
    searches of the forum's courts alone gave them)."""
    local = case_law.forum_decisions(ranked, forum, skip=set())
    pool = local[: max(0, CHOOSING_FORUM_POOL)]
    shown = {candidate.key for candidate in pool}
    own = sorted(
        (c for c in local if c.key not in shown and c.forum_own > 0),
        key=lambda candidate: -candidate.forum_own,
    )
    return pool + own[: max(0, CHOOSING_FORUM_OWN)]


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


def keep_top_leading(
    chosen: list[Candidate], candidates: list[Candidate]
) -> list[Candidate]:
    """Read the Federal Court's leading decisions ranked on top of the pool.

    Parameters
    ----------
    chosen
        The reading set, best first.
    candidates
        The pool the model chose from (:func:`chooser_pool`), best ranked
        first.

    Returns
    -------
    list[Candidate]
        ``chosen`` with, at the end, the leading decisions of the Federal
        Court (``leading`` and of the ``federal`` level: the ATF series, not
        the ECtHR's Grand Chamber cases) among the first
        ``TOP_LEADING_RANK`` of ``candidates`` that ``chosen`` lacks, best
        ranked first, at most ``TOP_LEADING_READS`` of them, then the
        ones of the whole pool a single search ranked first in its court
        level (``best_rank`` 0), pool order, at most
        ``FIRST_LEADING_READS`` of them. They are read beside the picks, never in place of one: the cap on decisions read
        does not count them.
    """
    keys = {candidate.key for candidate in chosen}

    def missing(pool: list[Candidate]) -> list[Candidate]:
        return [
            candidate
            for candidate in pool
            if candidate.leading
            and candidate.hit.level == "federal"
            and candidate.key not in keys
        ]

    top = missing(candidates[:TOP_LEADING_RANK])[: max(TOP_LEADING_READS, 0)]
    keys |= {candidate.key for candidate in top}
    first = [
        candidate
        for candidate in missing(candidates)
        if candidate.best_rank == 0
    ][: max(FIRST_LEADING_READS, 0)]
    return chosen + top + first


def stated_rates(candidate: Candidate) -> list[float]:
    """The daily rates the passages of ``candidate`` state as ones for the
    duration (:func:`~lr_research.content_rules.per_day_rates`, not
    specific: no day-fine, sum claimed or other head of damage); none for
    a practice decision."""
    if is_practice(candidate.hit):
        return []
    return [
        rate
        for passage in candidate.passages or list(candidate.hit.passages)
        for rate, specific in per_day_rates(passage)
        if not specific and rate > 0
    ]


def low_awards(
    chosen: list[Candidate], candidates: list[Candidate]
) -> list[tuple[float, Candidate]]:
    """The decisions :func:`keep_low_award` reads beside ``chosen``, each
    with the daily rate it is read for.

    A rate below ``LOW_RATE_FLOOR`` of the highest one the passages of
    ``candidates`` and of ``chosen`` state never counts: the memo's range never
    starts below it (``content_rules.comparable_low_rate``). G1, candidate
    F, research 43: CHF 75 a day (6B_34/2018) came before CHF 100.
    """
    if LOW_AWARD_READS <= 0:
        return []
    rates = [(candidate, stated_rates(candidate)) for candidate in candidates]
    if sum(1 for _, found in rates if found) < LOW_AWARD_MIN:
        return []
    top = max(
        rate
        for found in [*(f for _, f in rates), *map(stated_rates, chosen)]
        for rate in found
    )
    floor = LOW_RATE_FLOOR * top - 0.5

    def lowest(found: list[float]) -> float | None:
        return min((rate for rate in found if rate >= floor), default=None)

    read = [
        low for c in chosen if (low := lowest(stated_rates(c))) is not None
    ]
    ceiling = min(read, default=float("inf")) - 0.5
    keys = {candidate.key for candidate in chosen}
    lower = sorted(
        (low, index, candidate)
        for index, (candidate, found) in enumerate(rates)
        if candidate.key not in keys
        and (low := lowest(found)) is not None
        and low < ceiling
    )
    return [(low, candidate) for low, _, candidate in lower[:LOW_AWARD_READS]]


def low_award_pool(
    candidates: list[Candidate], ranked: list[Candidate], forum: str
) -> list[Candidate]:
    """The decisions :func:`keep_low_award` looks at.

    Parameters
    ----------
    candidates
        The pool the model chose from (:func:`chooser_pool`).
    ranked
        Every decision found, best first.
    forum
        The forum canton's code, or ``""``.

    Returns
    -------
    list[Candidate]
        ``candidates``, then, with ``LOW_AWARD_FORUM``, the decisions of the
        forum canton's courts found beyond them, best ``forum_score`` first
        (``case_law.forum_decisions``): the forum's practice on the daily
        rate is what the lawyer pleads before it, and its awards rarely
        reach the pool (G1: AARP/318/2021 ranked about 2,000th,
        ACPR/434/2014 124th to 2,360th).
    """
    if not LOW_AWARD_FORUM:
        return candidates
    keys = {candidate.key for candidate in candidates}
    return candidates + case_law.forum_decisions(ranked, forum, skip=keys)


def keep_low_award(
    chosen: list[Candidate], candidates: list[Candidate]
) -> list[Candidate]:
    """Read the decision of the pool that states the lowest daily rate.

    Parameters
    ----------
    chosen
        The reading set, best first.
    candidates
        The decisions to look at (:func:`low_award_pool`).

    Returns
    -------
    list[Candidate]
        ``chosen`` with, at the end, the ``LOW_AWARD_READS`` decisions of
        ``candidates`` whose passages state the lowest daily rates
        (:func:`stated_rates`; their order between equal rates), each lower
        than every rate the passages of ``chosen`` state, when at least
        ``LOW_AWARD_MIN`` decisions of ``candidates`` state one. A rate
        below ``LOW_RATE_FLOOR`` of the highest one stated counts for
        neither (:func:`low_awards`). They are read beside the picks, never
        in place of one: the cap on decisions read does not count them.
    """
    return chosen + [
        candidate for _, candidate in low_awards(chosen, candidates)
    ]


def _pick(
    llm: LLMPort,
    question: str,
    plan: Plan,
    candidates: list[Candidate],
    count: int,
    *,
    practice: int,
    system: str | None = None,
) -> list[Candidate]:
    """The model's picks among ``candidates``, best first (raises when the
    call fails or its reply is unusable)."""
    system_prompt, user = choosing_messages(
        question,
        plan,
        candidates,
        count,
        practice=practice,
        system=system,
    )
    indices = call_json(
        llm,
        system=system_prompt,
        user=user,
        validate=lambda value: parse_pick(value, len(candidates)),
        max_tokens=CHOOSING_MAX_TOKENS,
    )
    return [candidates[index] for index in indices]


def _fill(
    picks: list[Candidate], rest: list[Candidate], count: int, practice: int
) -> list[Candidate]:
    """Up to ``count`` of ``picks`` then ``rest``, without duplicates and at
    most ``practice`` practice decisions."""
    chosen: list[Candidate] = []
    keys: set[tuple[str, str]] = set()
    used = 0
    for candidate in [*picks, *rest]:
        if len(chosen) >= count:
            break
        if candidate.key in keys:
            continue
        if is_practice(candidate.hit):
            if used >= practice:
                continue
            used += 1
        chosen.append(candidate)
        keys.add(candidate.key)
    return chosen


def choose_decisions(
    llm: LLMPort,
    question: str,
    plan: Plan,
    ranked: list[Candidate],
    selected: list[Candidate],
    *,
    max_decisions: int,
    pool: int = CHOOSING_POOL,
    on_outcome: Callable[[str], None] | None = None,
    on_forum_outcome: Callable[[str], None] | None = None,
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
    on_outcome
        Called with who chose the decisions other than the forum's:
        ``model``, ``fallback:<error type>`` when the model failed, or
        ``ranking`` when there was nothing to choose.
    on_forum_outcome
        Called likewise for the forum's slots, when the question names a
        forum with decisions to read.

    Returns
    -------
    list[Candidate]
        The forum's slots (``case_law.forum_reads``) filled by the model's
        picks among :func:`forum_pool` (its own call, run beside the main
        one: ``CHOOSING_FORUM_SYSTEM``), completed by ``forum_score``; the
        other slots by its picks among :func:`chooser_pool`, completed from
        ``selected`` and then ``ranked``. A failed call keeps the case-law
        stage's choice for its part (``selected``'s decisions, the forum's
        or the others). At most ``practice_cap(max_decisions)`` of the
        others are practice decisions. The pool's most cited authorities
        left out are then put back (:func:`keep_authorities`), the leading
        decisions ranked on top of the pool are read beside them
        (:func:`keep_top_leading`), and so is the pool's decision stating
        the lowest daily rate among the pool and the forum's decisions found
        (:func:`keep_low_award`, :func:`low_award_pool`), on the model's
        picks and on the fallback alike.
    """
    report = on_outcome if on_outcome is not None else (lambda _: None)
    report_forum = (
        on_forum_outcome if on_forum_outcome is not None else (lambda _: None)
    )
    forum = plan.forum_canton
    slots = case_law.forum_reads(ranked, forum, max_decisions)
    local = forum_pool(ranked, forum) if slots else []
    count = max(0, max_decisions - min(slots, len(local)))
    candidates = chooser_pool(ranked, forum, pool)
    room = practice_cap(max_decisions)
    awards = low_award_pool(candidates, ranked, forum)
    others_selected = [c for c in selected if not is_forum(c, forum)]
    forum_selected = [c for c in selected if is_forum(c, forum)]

    def choose_others() -> tuple[list[Candidate], str]:
        if count <= 0 or len(candidates) <= count:
            return others_selected, "ranking"
        try:
            picks = _pick(
                llm, question, plan, candidates, count, practice=room
            )
        except Exception as exc:  # the reading set must not depend on it
            logger.warning(
                "Choosing the decisions to read failed; keeping the ranked "
                "selection.",
                exc_info=True,
            )
            return others_selected, f"fallback:{type(exc).__name__}"
        rest = [
            c for c in [*others_selected, *ranked] if not is_forum(c, forum)
        ]
        return _fill(picks, rest, count, room), "model"

    def choose_forum() -> tuple[list[Candidate], str]:
        wanted = min(slots, len(local))
        if wanted <= 0:
            return [], ""
        if len(local) <= wanted:
            return local, "ranking"
        try:
            picks = _pick(
                llm,
                question,
                plan,
                local,
                wanted,
                practice=0,
                system=CHOOSING_FORUM_SYSTEM,
            )
        except Exception as exc:  # the reading set must not depend on it
            logger.warning(
                "Choosing the forum's decisions failed; keeping the ranked "
                "ones.",
                exc_info=True,
            )
            return (
                _fill(forum_selected, local, wanted, 0),
                f"fallback:{type(exc).__name__}",
            )
        return _fill(picks, local, wanted, 0), "model"

    with ThreadPoolExecutor(max_workers=2) as executor:
        forum_future = executor.submit(choose_forum)
        others, outcome = choose_others()
        forum_chosen, forum_outcome = forum_future.result()
    report(outcome)
    if forum_outcome:
        report_forum(forum_outcome)
    chosen = others + forum_chosen
    return keep_low_award(
        keep_top_leading(
            keep_authorities(chosen, candidates, forum, max_decisions),
            candidates,
        ),
        awards,
    )
