"""Reading the forum's practice on a daily rate the reads leave without it.

A daily line's range starts at the lowest base rate the decisions read
award for a comparable duration (:func:`~lr_research.content_rules.
comparable_low_rate`): the moral damages for a detention, CHF 200 a day for
a short one, reduced for several months. Which decisions are read is the
model's choice among those found, and the forum's chambers, whose practice
on the reduction the lawyer pleads before, are often not among them: in G1
runs 76 and 77 (4.5 months of detention in Geneva) AARP/605/2013, first of
the forum's search on the daily rate, was found and not read, and the range
was CHF 27'400 alone where earlier runs gave CHF 13'700 - 27'400.

Once the reading is done (the search after reading included),
:func:`forum_rate_round` looks at the daily rates the reads give on a basis
of :data:`~lr_research.content_rules.SAME_RATE_BASES`. When none of the
forum canton's decisions read gives a base rate below the reference for the
question's duration (:func:`~lr_research.content_rules._base_rates`, a
decision's stated base rate included), it runs one keyword search per
language of the forum on its courts (:data:`FORUM_RATE_QUERIES`, the
chamber's own words: « montant généralement admis ») and keeps
up to :data:`FORUM_RATE_READS` of the forum's decisions not read yet: those
the search ranks first, then those the case-law stage found for the forum
whose passages write a rate per day. The pipeline reads them beside the
others. No model call; the round fails open and is skipped when less than
``AFTER_READING_RESERVE_S`` of the time limit would be left.
"""

from __future__ import annotations

import logging
import statistics

from collections.abc import Callable, Sequence
from typing import Any

from lr_contracts.research import CaseLawSearchPort

from .after_reading import (
    AFTER_READING_RESERVE_S,
    AfterReading,
    _search_all,
    unread,
)
from .case_law import (
    CaseLawResult,
    Search,
    canton_of,
    forum_decisions,
    merge_hits,
)
from .content_rules import (
    CalculationSources,
    _base_rates,
    _same_rate,
    per_day_rates,
    reference_top,
)
from .model import CANTON_LANGUAGES, Candidate, ReadDecision
from .quantum import basis_key
from .text import durations_in_days
from .verifying import SourceIndex, calculation_sources

logger = logging.getLogger(__name__)

# Decisions of the forum the round reads at most; 0 turns it off.
FORUM_RATE_READS = 2

# The forum search on the daily rate, per language, ``{article}`` the
# article of the reads' awards (429 or 431 CPP). Measured on the Geneva
# chambers (read-only probe, 2026-12-12): the French query ranks
# AARP/605/2013 1st and ACPR/434/2014 2nd of the canton's decisions, both
# CHF 100 a day for several months (with « montant journalier » instead,
# 1st and 18th); the planner's own forum query on the daily rate ranked
# ACPR/434/2014 41st. The German and Italian queries are untested beyond
# returning decisions of ZH, BE and TI.
FORUM_RATE_QUERIES = {
    "fr": (
        "{article} CPP tort moral détention injustifiée montant généralement "
        "admis Chambre"
    ),
    "de": (
        "{article} StPO Genugtuung ungerechtfertigte Haft Tagessatz "
        "praxisgemäss"
    ),
    "it": (
        "{article} CPP riparazione torto morale detenzione ingiustificata "
        "importo giornaliero"
    ),
}

# The line the round measures the reads against: the basis of the moral
# damages for a detention (its family, :data:`SAME_RATE_BASES`).
LINE_BASIS = "art. 429 al. 1 let. c CPP"


def _family(basis: str) -> bool:
    """Whether a basis key is one of the line's rate
    (:data:`SAME_RATE_BASES`, through :func:`_same_rate`): never an excess
    detention (art. 431 al. 2 CPP), alone or beside art. 429 al. 1 let. c,
    whose awards do not set the line's rate (AARP/167/2024)."""
    return bool(basis) and _same_rate(basis_key(LINE_BASIS), basis)


def _sources(
    reads: list[ReadDecision], question: str
) -> tuple[CalculationSources, list[str]]:
    """The calculation sources the reads give, under ids ``R1``, ``R2``…
    in their order, and those ids."""
    ids = [f"R{index}" for index in range(1, len(reads) + 1)]
    memo = {
        "case_law": [
            {
                "id": source_id,
                "quote": read.quote,
                "quote_verified": read.quote_verified,
                "points": [{"quote": point.quote} for point in read.points],
                "amounts": [
                    {
                        "amount": amount.amount,
                        "currency": amount.currency,
                        "unit": amount.unit,
                        "days": amount.days,
                        "months": amount.months,
                        "basis": amount.basis,
                        "kind": amount.kind,
                        "context": amount.context,
                    }
                    for amount in read.amounts
                ],
            }
            for source_id, read in zip(ids, reads, strict=True)
        ]
    }
    return calculation_sources(memo, SourceIndex([], []), question), ids


def forum_rate_missing(
    reads: list[ReadDecision], forum: str, question: str
) -> str:
    """Whether the reads lack the forum's base rate for the duration.

    Returns
    -------
    str
        ``""`` when the round should run: the reads award a daily rate on a
        basis of :data:`SAME_RATE_BASES`, the question states a duration and
        no decision of the forum canton's courts read gives a base rate for
        a comparable duration at least half the reference and below it
        (:func:`~lr_research.content_rules._base_rates`). Otherwise why not:
        ``no_forum``, ``no_rate`` (no such award read), ``no_duration`` or
        ``covered``.
    """
    if not forum:
        return "no_forum"
    sources, ids = _sources(reads, question)
    if not any(
        _family(daily.basis) and not daily.specific
        for daily in sources.daily_rates
    ):
        return "no_rate"
    durations = sorted(durations_in_days(question))
    if not durations:
        return "no_duration"
    days = statistics.median(durations)
    top = reference_top(LINE_BASIS, 0.0, sources, "CHF")
    forum_ids = {
        source_id
        for source_id, read in zip(ids, reads, strict=True)
        if read.candidate.hit.level == "cantonal"
        and canton_of(read.candidate.hit) == forum
    }
    lower = [
        source_id
        for source_id, daily in _base_rates(
            LINE_BASIS, days, top, sources, "CHF"
        ).items()
        if source_id in forum_ids and daily.rate < top - 0.5
    ]
    return "covered" if lower else ""


def _article(reads: list[ReadDecision]) -> str:
    """The article of the reads' awards on the family (``429`` unless only
    431 CPP is applied)."""
    articles = [
        basis_key(amount.basis).split()[1]
        for read in reads
        for amount in read.amounts
        if amount.kind == "awarded" and _family(basis_key(amount.basis))
    ]
    return "431" if articles and "429" not in articles else "429"


def _states_rate(candidate: Candidate) -> bool:
    """Whether the passages of ``candidate`` write a rate per day."""
    return any(
        per_day_rates(passage)
        for passage in candidate.passages or list(candidate.hit.passages)
    )


def forum_rate_round(
    port: CaseLawSearchPort,
    *,
    question: str,
    forum: str,
    reads: list[ReadDecision],
    case_law: CaseLawResult,
    languages: Sequence[str],
    sources: tuple[str, ...] | None,
    elapsed_s: float,
    time_limit_s: float | None,
    max_workers: int,
    on_step: Callable[[int, int], None],
) -> AfterReading:
    """Search the forum's practice on the daily rate and choose what to read.

    Parameters
    ----------
    port
        The case-law search port.
    question
        The lawyer's question (its duration).
    forum
        The forum canton's code, or ``""``.
    reads
        Every decision read so far.
    case_law
        The case-law stage's result (the forum's decisions found).
    languages
        The search languages; the round searches those of the forum
        (:data:`~lr_research.model.CANTON_LANGUAGES`).
    sources
        The sources searched.
    elapsed_s, time_limit_s
        Seconds since the run started, and its limit (``None``: none).
    max_workers
        Concurrent searches.
    on_step
        Progress of the searches (``done``, ``total``).

    Returns
    -------
    AfterReading
        ``outcome`` is ``off``, ``time``, one of :func:`forum_rate_missing`'s
        reasons, ``nothing_found`` or ``ran``; ``searches`` (kind
        ``after_reading``, on the forum's courts), their ``results`` and
        ``outcomes``, the decisions ``found`` not read yet and those
        ``selected`` to read, for :func:`~lr_research.after_reading.
        add_round`.
    """
    if FORUM_RATE_READS <= 0:
        return AfterReading("off")
    reason = forum_rate_missing(reads, forum, question)
    if reason:
        return AfterReading(reason)
    if time_limit_s and elapsed_s + AFTER_READING_RESERVE_S > time_limit_s:
        return AfterReading("time")
    article = _article(reads)
    issues = tuple(
        dict.fromkeys(
            issue
            for read in reads
            if any(_family(basis_key(amount.basis)) for amount in read.amounts)
            for issue in read.issues
        )
    )
    searches = [
        Search(
            language,
            FORUM_RATE_QUERIES[language].format(article=article),
            sources,
            issues,
            False,
            kind="after_reading",
            cantons=(forum,),
        )
        for language in CANTON_LANGUAGES.get(forum, ())
        if language in FORUM_RATE_QUERIES
        and (not languages or language in languages)
    ]
    results, outcomes = _search_all(
        port, searches, max_workers=max_workers, on_step=on_step
    )
    found = unread(merge_hits(searches, results), reads)
    local = [
        candidate
        for candidate in found
        if candidate.hit.level == "cantonal"
        and canton_of(candidate.hit) == forum
    ]
    known = {candidate.key for candidate in local}
    stage = [
        candidate
        for candidate in unread(
            forum_decisions(case_law.ranked, forum, skip=known), reads
        )
        if _states_rate(candidate)
    ]
    selected = (local + stage)[:FORUM_RATE_READS]
    return AfterReading(
        "ran" if selected else "nothing_found",
        searches=searches,
        results=results,
        outcomes=outcomes,
        found=found,
        selected=selected,
    )


def forum_rate_record(round_: AfterReading) -> dict[str, Any]:
    """The round as the memo's ``search_trace.forum_rates`` holds it:
    its ``outcome``, its ``queries`` and the ``read`` decisions' citations."""
    return {
        "outcome": round_.outcome,
        "queries": [search.query for search in round_.searches],
        "read": [candidate.hit.citation for candidate in round_.selected],
    }
