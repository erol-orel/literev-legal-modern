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

The forum's comparable awards. A lawyer pleading a daily rate shows the
chamber its own awards for detentions of about the client's length; the
model's choice read them by chance: in the production G1 runs 93 to 95 the
memo cited 3, 2 and 1 of the 5 gold Geneva awards, while the forum search
ranked three of them among its first eight. So the round also runs when the
reads cover the base rate, with a second query per language
(:data:`FORUM_RATE_QUERIES`), and the first :data:`COMPARABLE_AWARDS`
forum decisions of its results (then of the stage's forum decisions
writing a rate) that award a daily rate for a comparable detention
(:func:`comparable_award`: a rate per day in the text, and a detention of
half to twice the question's duration in one sentence) are read when they
are not yet. Their full texts are fetched for the check, at most
:data:`COMPARABLE_CHECKS`. Measured read-only on the Geneva chambers
(2026-12-16), the two queries put AARP/605/2013, AARP/145/2016,
ACPR/434/2014 and AARP/328/2015 first among the comparable awards.
"""

from __future__ import annotations

import logging
import math
import re
import statistics

from collections.abc import Callable, Sequence
from typing import Any

from lr_contracts.research import CaseLawSearchPort
from lr_fedlex.catalogue import find_act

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
from .page_breaks import without_page_breaks
from .quantum import basis_key, basis_members
from .text import (
    durations_in_days,
    fold,
    plain_separators,
    sentence_spans,
)
from .verifying import SourceIndex, calculation_sources

logger = logging.getLogger(__name__)

# Decisions of the forum the round reads at most; 0 turns it off.
FORUM_RATE_READS = 4
# The forum's decisions read when the reads lack its base rate and none of
# those found is a comparable award (the round's first, as before).
BASE_RATE_READS = 2
# The forum's comparable awards the reads should hold: the first of the
# round's results that award a daily rate for a comparable detention.
COMPARABLE_AWARDS = 4
# A comparable detention lasts from 1/COMPARABLE_SPAN to COMPARABLE_SPAN
# times the question's duration.
COMPARABLE_SPAN = 2.0
# Full texts fetched at most to find them.
COMPARABLE_CHECKS = 20
# The words of a sentence about a detention (folded: no accents, lower case).
_DETENTION_RE = re.compile(
    r"\b(?:detention|detenue?s?\b|incarcer|privation de liberte|"
    r"\w*haft\b|inhaftier|detenzione|carcerazione|detenut)"
)

# The forum search on the daily rate, per language, ``{article}`` the
# article of the reads' awards (429 or 431 CPP). Measured on the Geneva
# chambers (read-only probe, 2026-12-12): the French query ranks
# AARP/605/2013 1st and ACPR/434/2014 2nd of the canton's decisions, both
# CHF 100 a day for several months (with « montant journalier » instead,
# 1st and 18th); the planner's own forum query on the daily rate ranked
# ACPR/434/2014 41st. The German and Italian queries are untested beyond
# returning decisions of ZH, BE and TI.
# The second query per language asks for the daily indemnity per day of
# detention (the French one puts AARP/328/2015, CHF 200 a day for 95 days,
# 5th instead of 8th; untested in German and Italian).
FORUM_RATE_QUERIES = {
    "fr": (
        (
            "{article} CPP tort moral détention injustifiée montant "
            "généralement admis Chambre"
        ),
        (
            "{article} CPP réparation tort moral jours de détention indemnité "
            "journalière"
        ),
    ),
    "de": (
        (
            "{article} StPO Genugtuung ungerechtfertigte Haft Tagessatz "
            "praxisgemäss"
        ),
        "{article} StPO Genugtuung Hafttage Entschädigung pro Tag",
    ),
    "it": (
        (
            "{article} CPP riparazione torto morale detenzione ingiustificata "
            "importo giornaliero"
        ),
        (
            "{article} CPP riparazione torto morale giorni di detenzione "
            "indennità giornaliera"
        ),
    ),
}

# The basis of the moral damages for a detention (its family,
# :data:`SAME_RATE_BASES`): the line the round was measured on, with its
# own queries (:data:`FORUM_RATE_QUERIES`).
DETENTION_BASIS = "art. 429 al. 1 let. c CPP"
# The words of a search for the forum's daily rate on any other basis,
# after its article and act (« 336a CO montant par jour … »). Unmeasured.
RATE_WORDS = {
    "fr": "montant par jour indemnité journalière",
    "de": "Betrag pro Tag Tagessatz",
    "it": "importo giornaliero al giorno",
}


def _family(basis: str, line: str = DETENTION_BASIS) -> bool:
    """Whether a basis key is one of the rate of the line on ``line``
    (:data:`SAME_RATE_BASES`, through :func:`_same_rate`): for the
    detention's, never an excess detention (art. 431 al. 2 CPP), alone or
    beside art. 429 al. 1 let. c, whose awards do not set the line's rate
    (AARP/167/2024)."""
    return bool(basis) and _same_rate(basis_key(line), basis)


def line_basis(reads: list[ReadDecision]) -> str:
    """The basis of the daily line the round measures the reads against:
    the detention's (:data:`DETENTION_BASIS`) when a read awards a sum of
    its family, else the basis on which the reads award a daily rate (per
    day, or a total over its days) most often (first read first on a tie);
    ``""`` when none does."""
    counts: dict[str, int] = {}
    texts: dict[str, str] = {}
    for read in reads:
        for amount in read.amounts:
            key = basis_key(amount.basis)
            if amount.kind != "awarded" or not key:
                continue
            if _family(key):
                return DETENTION_BASIS
            if amount.unit != "per_day" and not (
                amount.unit == "total" and amount.days
            ):
                continue
            counts[key] = counts.get(key, 0) + 1
            texts.setdefault(key, amount.basis)
    if not counts:
        return ""
    return texts[max(counts, key=lambda key: counts[key])]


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


def _question_days(question: str) -> list[float]:
    """The question's durations in days, sorted; one given in years only
    counts when there is no other: it is as often an age (« 30 ans »)."""
    return sorted(
        durations_in_days(question, years_alone=False)
        or durations_in_days(question)
    )


def forum_rate_missing(
    reads: list[ReadDecision], forum: str, question: str
) -> str:
    """Whether the reads lack the forum's base rate for the duration.

    Returns
    -------
    str
        ``""`` when the round should run: the reads award a daily rate on a
        basis (:func:`line_basis`: the detention's family of
        :data:`SAME_RATE_BASES`, else the most frequent), the question
        states a duration and
        no decision of the forum canton's courts read gives a base rate for
        a comparable duration at least half the reference and below it
        (:func:`~lr_research.content_rules._base_rates`). Otherwise why not:
        ``no_forum``, ``no_rate`` (no such award read), ``no_duration`` or
        ``covered``.
    """
    if not forum:
        return "no_forum"
    line = line_basis(reads)
    sources, ids = _sources(reads, question)
    if not line or not any(
        _family(daily.basis, line) and not daily.specific
        for daily in sources.daily_rates
    ):
        return "no_rate"
    durations = _question_days(question)
    if not durations:
        return "no_duration"
    days = statistics.median(durations)
    top = reference_top(line, 0.0, sources, "CHF")
    forum_ids = {
        source_id
        for source_id, read in zip(ids, reads, strict=True)
        if read.candidate.hit.level == "cantonal"
        and canton_of(read.candidate.hit) == forum
    }
    lower = [
        source_id
        for source_id, daily in _base_rates(
            line, days, top, sources, "CHF"
        ).items()
        if source_id in forum_ids and daily.rate < top - 0.5
    ]
    return "covered" if lower else ""


def rate_queries(
    line: str, reads: list[ReadDecision], language: str
) -> tuple[str, ...]:
    """The round's searches in ``language`` for the line on ``line``: the
    detention's measured queries (:data:`FORUM_RATE_QUERIES`, on the
    reads' article), else the line's article and act, in the act's
    abbreviation in ``language``, and :data:`RATE_WORDS`."""
    if line == DETENTION_BASIS:
        return tuple(
            query.format(article=_article(reads))
            for query in FORUM_RATE_QUERIES.get(language, ())
        )
    members = basis_members(basis_key(line))
    if language not in RATE_WORDS or not members:
        return ()
    act, article = members[0].split()[:2]
    found = find_act(act)
    name = (found.abbreviation(language) if found else "") or act
    return (f"{article} {name} {RATE_WORDS[language]}",)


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


def comparable_award(
    text: str, days: float, *, detention: bool = True
) -> bool:
    """Whether a decision's ``text`` awards a daily rate for a duration
    comparable to ``days``: it writes a sum per day
    (:func:`~lr_research.content_rules.per_day_rates`) and one of its
    sentences states a duration from 1/:data:`COMPARABLE_SPAN` to
    :data:`COMPARABLE_SPAN` times ``days``; with ``detention``, a sentence
    about a detention (« a subi 182 jours de détention avant jugement »,
    « détenue provisoirement durant 95 jours »)."""
    if days <= 0 or not text or not per_day_rates(text):
        return False
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        if detention and not _DETENTION_RE.search(fold(sentence)):
            continue
        if any(
            abs(math.log(duration / days)) <= math.log(COMPARABLE_SPAN)
            for duration in durations_in_days(sentence)
            if duration > 0
        ):
            return True
    return False


def _comparable_awards(
    port: CaseLawSearchPort,
    candidates: list[Candidate],
    reads: list[ReadDecision],
    days: float,
    *,
    detention: bool = True,
) -> list[Candidate]:
    """The first :data:`COMPARABLE_AWARDS` of ``candidates`` (best first)
    that are comparable awards (:func:`comparable_award`, on the text read
    or fetched; at most :data:`COMPARABLE_CHECKS` fetched), those read
    already included; a text that cannot be fetched is skipped."""
    texts = {read.candidate.key: read.source_text for read in reads}
    found: list[Candidate] = []
    fetched = 0
    for candidate in candidates:
        if len(found) >= COMPARABLE_AWARDS:
            break
        text = texts.get(candidate.key)
        if text is None:
            if fetched >= COMPARABLE_CHECKS:
                continue
            fetched += 1
            try:
                text = without_page_breaks(
                    plain_separators(
                        port.fetch_text(
                            candidate.hit.source, candidate.hit.record_key
                        )
                        or ""
                    ),
                    candidate.hit.citation,
                )
            except Exception:  # a missing text only skips the decision
                logger.warning(
                    "No text for %s; not checked as a comparable award.",
                    candidate.hit.citation,
                )
                continue
        if comparable_award(text or "", days, detention=detention):
            found.append(candidate)
    return found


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
        reasons but ``covered``, ``covered`` (the reads hold the forum's base
        rate and every comparable award the round finds first),
        ``nothing_found`` or ``ran``; ``searches`` (kind
        ``after_reading``, on the forum's courts), their ``results`` and
        ``outcomes``, the decisions ``found`` not read yet and those
        ``selected`` to read, for :func:`~lr_research.after_reading.
        add_round`.
    """
    if FORUM_RATE_READS <= 0:
        return AfterReading("off")
    reason = forum_rate_missing(reads, forum, question)
    if reason and reason != "covered":
        return AfterReading(reason)
    if time_limit_s and elapsed_s + AFTER_READING_RESERVE_S > time_limit_s:
        return AfterReading("time")
    base_missing = not reason
    days = statistics.median(_question_days(question))
    line = line_basis(reads)
    detention = line == DETENTION_BASIS
    issues = tuple(
        dict.fromkeys(
            issue
            for read in reads
            if any(
                _family(basis_key(amount.basis), line)
                for amount in read.amounts
            )
            for issue in read.issues
        )
    )
    searches = [
        Search(
            language,
            query,
            sources,
            issues,
            False,
            kind="after_reading",
            cantons=(forum,),
        )
        for language in CANTON_LANGUAGES.get(forum, ())
        if not languages or language in languages
        for query in rate_queries(line, reads, language)
    ]
    results, outcomes = _search_all(
        port, searches, max_workers=max_workers, on_step=on_step
    )
    merged = merge_hits(searches, results)
    found = unread(merged, reads)
    every_local = [
        candidate
        for candidate in merged
        if candidate.hit.level == "cantonal"
        and canton_of(candidate.hit) == forum
    ]
    known = {candidate.key for candidate in every_local}
    every_stage = [
        candidate
        for candidate in forum_decisions(case_law.ranked, forum, skip=known)
        if _states_rate(candidate)
    ]
    still = {candidate.key for candidate in found} | {
        candidate.key for candidate in unread(every_stage, reads)
    }
    comparable = [
        candidate
        for candidate in _comparable_awards(
            port, every_local + every_stage, reads, days, detention=detention
        )
        if candidate.key in still
    ]
    selected = comparable[:FORUM_RATE_READS]
    if base_missing and not selected:
        # No comparable award to read: the forum's decisions on the daily
        # rate all the same, the search's first, then the stage's.
        selected = [
            candidate
            for candidate in every_local + every_stage
            if candidate.key in still
        ][: min(FORUM_RATE_READS, BASE_RATE_READS)]
    if not selected and not base_missing:
        return AfterReading(
            "covered",
            searches=searches,
            results=results,
            outcomes=outcomes,
            found=found,
        )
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
