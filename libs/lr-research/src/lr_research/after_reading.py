"""Searching again after reading, for the issues still without a source.

The case-law stage searches once, from the planner's queries, before any
decision is read; citation chaining then follows what the decisions read
cite. An issue whose searches only found decisions that touch it, or none,
stays without a source, and the memo says the corpus has nothing on it.
Once the reading is done (the chained and authority reads included),
:func:`search_after_reading` searches once more, for those issues only: one
model call writes new queries from what the reading taught (the courts'
words, the provisions they apply, what the searches found instead), the
queries run as the planner's rule queries do, their decisions are fused and
deduplicated as in the case-law stage, and
:func:`~lr_research.case_law.select_decisions` keeps a few that nobody has
read yet: each issue's best first, ``AFTER_READING_PER_ISSUE`` per issue
in all and at most ``ResearchOptions.after_reading_reads``. The pipeline reads them with the
same checks as every other decision, beside the decisions already read.

The round is bounded: one call, at most ``AFTER_READING_MAX_SEARCHES``
searches, one wave of reads, never twice, and not at all when every issue
has a source, when ``after_reading_reads`` is 0 or when less than
``AFTER_READING_RESERVE_S`` of the run's time limit would be left
(:func:`round_outcome`). It fails open: a failed call or search leaves the
reads as they are.
"""

from __future__ import annotations

import dataclasses
import logging

from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from lr_contracts.research import CaseLawHit, CaseLawSearchPort, LLMPort

from .authority import own_keys
from .case_law import (
    CaseLawResult,
    Search,
    apply_regime_changes,
    merge_hits,
    run_search,
    search_outcome,
    select_decisions,
)
from .chaining import dedupe_reads, read_keys
from .llm import CallTrace, SchemaError, as_text, call_json
from .model import Candidate, Plan, ReadDecision, StatuteEntry
from .planning import clean_query
from .prompts import after_reading_messages
from .search_budget import (
    NEAR_DUPLICATE,
    budget_searches,
    overlap,
    query_stems,
)

logger = logging.getLogger(__name__)

# What the reader must judge a decision for it to be an issue's source.
SOURCE_LEVELS = frozenset({"high", "medium"})
# Decisions the round reads per issue without a source, in all (each
# issue's best first; at most ResearchOptions.after_reading_reads).
AFTER_READING_PER_ISSUE = 2
# Queries the model writes at most per issue and query language, and the
# searches run at most (each language its share, budget_searches).
AFTER_READING_QUERIES = 2
AFTER_READING_MAX_SEARCHES = 12
# Seconds of the run's time limit that must be left once the reading is
# done: the round (one call, its searches and one wave of reads, typically
# one to three minutes) and the writing (one call of up to
# RESEARCH_LLM_DEADLINE_S, 420 s by default).
AFTER_READING_RESERVE_S = 900.0
AFTER_READING_MAX_TOKENS = 1500

OUTCOME_RAN = "ran"


@dataclass(slots=True)
class AfterReading:
    """What the search after reading did.

    ``outcome`` is ``off``, ``not_needed``, ``time`` (:func:`round_outcome`),
    ``no_queries`` (the model wrote no query not run already),
    ``failed:<error type>`` (the call or the round failed) or ``ran``;
    ``issues`` the issues without a source, in plan order. ``searches``
    are the searches run (kind ``after_reading``) and ``dropped`` those
    ``AFTER_READING_MAX_SEARCHES`` left out, ``results`` and ``outcomes`` the
    hits of each search and how it went; ``found`` the decisions found
    and not read yet (:func:`unread`), best first; ``selected`` those to
    read; ``call`` the model call's trace
    (``None`` when no call was made).
    """

    outcome: str
    issues: list[str] = field(default_factory=list)
    searches: list[Search] = field(default_factory=list)
    dropped: list[Search] = field(default_factory=list)
    results: list[list[CaseLawHit]] = field(default_factory=list)
    outcomes: list[dict[str, Any]] = field(default_factory=list)
    found: list[Candidate] = field(default_factory=list)
    selected: list[Candidate] = field(default_factory=list)
    call: CallTrace | None = None

    def record(self) -> dict[str, Any]:
        """The round as the memo's ``search_trace.after_reading`` holds it."""
        return {
            "outcome": self.outcome,
            "issues": list(self.issues),
            "read": len(self.selected),
        }


def issues_without_source(plan: Plan, reads: list[ReadDecision]) -> list[str]:
    """The issues no decision read is a source for.

    Parameters
    ----------
    plan
        The research plan.
    reads
        Every decision read.

    Returns
    -------
    list[str]
        The ids of the plan's issues, in its order, that no decision read
        successfully (``ok``) and judged ``high`` or ``medium``
        (``SOURCE_LEVELS``) lists among its ``issues`` (the reader's ids,
        else those of the searches that found it). The two readings of one
        judgment (its ATF and its docket) count as the memo keeps them
        (:func:`~lr_research.chaining.dedupe_reads`). A decision only
        tangential to the issue (``low``), judged irrelevant (``none``) or
        whose reading failed is no source.
    """
    kept = dedupe_reads(
        # dedupe_reads merges issues into the reading it keeps: work on
        # copies, the pipeline still owns the readings.
        [dataclasses.replace(read, issues=list(read.issues)) for read in reads]
    )
    sourced = {
        issue_id
        for read in kept
        if read.ok and read.relevance_level in SOURCE_LEVELS
        for issue_id in read.issues
    }
    return [issue.id for issue in plan.issues if issue.id not in sourced]


def round_outcome(
    *,
    max_reads: int,
    missing: list[str],
    elapsed_s: float,
    time_limit_s: float | None,
) -> str:
    """Why the search after reading does not run, or ``""`` when it does.

    Parameters
    ----------
    max_reads
        ``ResearchOptions.after_reading_reads``.
    missing
        The issues without a source (:func:`issues_without_source`).
    elapsed_s
        Seconds the run has taken so far.
    time_limit_s
        The run's time limit (``ResearchOptions.time_limit_s``); ``None``
        or 0 for none.

    Returns
    -------
    str
        ``off`` when ``max_reads`` is 0, ``not_needed`` when every issue
        has a source, ``time`` when less than ``AFTER_READING_RESERVE_S`` of
        the time limit would be left, else ``""``.
    """
    if max_reads <= 0:
        return "off"
    if not missing:
        return "not_needed"
    if time_limit_s and elapsed_s + AFTER_READING_RESERVE_S > time_limit_s:
        return "time"
    return ""


def parse_after_reading(
    value: dict[str, Any], issue_ids: list[str], languages: list[str]
) -> dict[str, dict[str, list[str]]]:
    """The queries the model wrote, per issue and language.

    Parameters
    ----------
    value
        The model's JSON object: ``{"issues": [{"id": "I2", "queries":
        {"fr": [...]}}]}``.
    issue_ids
        The issues it was asked about.
    languages
        The query languages.

    Returns
    -------
    dict[str, dict[str, list[str]]]
        Per issue of ``issue_ids``, per language of ``languages``, up to
        ``AFTER_READING_QUERIES`` queries cleaned as the planner's are
        (:func:`~lr_research.planning.clean_query`), without repeats.
        Entries for another issue or language are left out.

    Raises
    ------
    SchemaError
        When ``issues`` is not a list.
    """
    entries = value.get("issues")
    if not isinstance(entries, list):
        raise SchemaError(
            '"issues" must be a list of {"id", "queries"} objects'
        )
    written: dict[str, dict[str, list[str]]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        issue_id = as_text(entry.get("id"), 20)
        queries = entry.get("queries")
        if issue_id not in issue_ids or not isinstance(queries, dict):
            continue
        per_language = written.setdefault(issue_id, {})
        for written_language, items in queries.items():
            language = str(written_language).strip().lower()[:2]
            if language not in languages:
                continue
            kept = per_language.setdefault(language, [])
            for item in items if isinstance(items, list) else [items]:
                query = clean_query(as_text(item, 300))
                if (
                    query
                    and len(kept) < AFTER_READING_QUERIES
                    and query.lower() not in {q.lower() for q in kept}
                ):
                    kept.append(query)
    return written


def after_reading_searches(
    queries: dict[str, dict[str, list[str]]],
    issue_ids: list[str],
    languages: list[str],
    *,
    ran: Sequence[Search],
    sources: tuple[str, ...] | None,
    language: str,
) -> tuple[list[Search], list[Search]]:
    """The searches of the queries written after reading.

    Parameters
    ----------
    queries
        :func:`parse_after_reading`'s reply.
    issue_ids
        The issues without a source, in plan order.
    languages
        The query languages.
    ran
        The searches already run.
    sources
        The sources searched, ``None`` for all.
    language
        The question's language, whose searches come first.

    Returns
    -------
    tuple[list[Search], list[Search]]
        The ``after_reading`` searches to run and those left out: each issue's
        first query in every language before any second one; a query whose
        significant words overlap a query already run in its language by
        ``NEAR_DUPLICATE`` or more is not run again (nor listed); the rest
        go through :func:`~lr_research.search_budget.budget_searches`
        (near duplicates merged, ``AFTER_READING_MAX_SEARCHES`` at most, each
        language its share).
    """
    run_stems: dict[str, list[frozenset[str]]] = {}
    for search in ran:
        if search.kind != "similar":
            run_stems.setdefault(search.language, []).append(
                query_stems(search.query)
            )
    searches: list[Search] = []
    for rank in range(AFTER_READING_QUERIES):
        for issue_id in issue_ids:
            for lang in languages:
                written = queries.get(issue_id, {}).get(lang, [])
                if rank >= len(written):
                    continue
                stems = query_stems(written[rank])
                if not stems or any(
                    overlap(stems, other) >= NEAR_DUPLICATE
                    for other in run_stems.get(lang, [])
                ):
                    continue
                searches.append(
                    Search(
                        lang,
                        written[rank],
                        sources,
                        (issue_id,),
                        False,
                        kind="after_reading",
                    )
                )
    return budget_searches(
        searches, language=language, limit=AFTER_READING_MAX_SEARCHES
    )


def _search_all(
    port: CaseLawSearchPort,
    searches: list[Search],
    *,
    max_workers: int,
    on_step: Callable[[int, int], None],
) -> tuple[list[list[CaseLawHit]], list[dict[str, Any]]]:
    """Run ``searches`` concurrently, failing open.

    Returns each search's hits (empty for a failed one) and how it went
    (:func:`~lr_research.case_law.search_outcome`). A failed search is
    logged and skipped; an exception of ``on_step`` (the run is cancelled)
    propagates.
    """
    results: list[list[CaseLawHit]] = [[] for _ in searches]
    reports: dict[int, Any] = {}
    failed: set[int] = set()
    pool = ThreadPoolExecutor(
        max_workers=max(1, min(max_workers, len(searches)))
    )
    futures: dict[Future[Any], int] = {
        pool.submit(run_search, port, search): index
        for index, search in enumerate(searches)
    }
    try:
        for done, future in enumerate(as_completed(futures), start=1):
            index = futures[future]
            try:
                found = future.result()
                results[index] = list(found)
                reports[index] = found.report
            except Exception:
                logger.exception("Case-law search after reading failed")
                failed.add(index)
            on_step(done, len(searches))
    except BaseException:
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown(wait=True)
    outcomes = [
        search_outcome(
            len(hits), failed=index in failed, report=reports.get(index)
        )
        for index, hits in enumerate(results)
    ]
    return results, outcomes


def unread(
    candidates: list[Candidate], reads: list[ReadDecision]
) -> list[Candidate]:
    """``candidates`` without the decisions already read.

    A decision counts as read by its record (its twin's included) and by
    any citation of it: an ATF and the docket it was published from are one
    judgment (:func:`~lr_research.chaining.read_keys`), and another
    source's copy of a decision bears its number.
    """
    keys = {read.candidate.key for read in reads} | {
        (read.candidate.twin.source, read.candidate.twin.record_key)
        for read in reads
        if read.candidate.twin is not None
    }
    cited: set[str] = set()
    for read in reads:
        cited |= read_keys(read)
    return [
        candidate
        for candidate in candidates
        if candidate.key not in keys
        and not (
            candidate.twin is not None
            and (candidate.twin.source, candidate.twin.record_key) in keys
        )
        and not own_keys(candidate) & cited
    ]


def search_after_reading(
    llm: LLMPort,
    question: str,
    plan: Plan,
    missing: list[str],
    *,
    reads: list[ReadDecision],
    statutes: list[StatuteEntry],
    ran: Sequence[Search],
    port: CaseLawSearchPort,
    languages: list[str],
    sources: tuple[str, ...] | None,
    max_reads: int,
    max_workers: int,
    on_step: Callable[[int, int], None],
) -> AfterReading:
    """Search again for the issues without a source, and choose what to read.

    Parameters
    ----------
    llm
        The chat-model port, which writes the queries.
    question
        The lawyer's question.
    plan
        The research plan.
    missing
        The issues without a source (:func:`issues_without_source`).
    reads
        Every decision read so far.
    statutes
        The provisions found.
    ran
        The searches already run.
    port
        The case-law search.
    languages
        The query languages.
    sources
        The sources searched, ``None`` for all.
    max_reads
        ``ResearchOptions.after_reading_reads``.
    max_workers
        Concurrent searches.
    on_step
        Called as ``on_step(done, total)`` as each search completes.

    Returns
    -------
    AfterReading
        The round. ``selected`` holds up to ``AFTER_READING_PER_ISSUE``
        decisions per issue of ``missing`` in all, at most ``max_reads``,
        chosen among ``found`` (the decisions found and not read yet) by
        :func:`~lr_research.case_law.select_decisions` (each issue's best
        decision first, a court decision before practice; then the leading
        decisions a search ranks among its first, the forum's courts, the
        best; practice decisions at most ``practice_cap`` of them). A
        failed call ends the round with nothing to read (``failed:<error
        type>``); a failed search is skipped.
    """
    round_ = AfterReading(OUTCOME_RAN, issues=list(missing), call=CallTrace())
    system, user = after_reading_messages(
        question,
        plan,
        missing,
        reads=reads,
        statutes=statutes,
        ran=ran,
        languages=languages,
    )
    try:
        queries = call_json(
            llm,
            system=system,
            user=user,
            validate=lambda value: parse_after_reading(
                value, missing, languages
            ),
            max_tokens=AFTER_READING_MAX_TOKENS,
            trace=round_.call,
        )
    except Exception as exc:  # the round must never fail the research
        logger.warning(
            "Writing the queries of the search after reading failed; the "
            "research goes on without it.",
            exc_info=True,
        )
        round_.outcome = f"failed:{type(exc).__name__}"
        return round_
    round_.searches, round_.dropped = after_reading_searches(
        queries,
        missing,
        languages,
        ran=ran,
        sources=sources,
        language=plan.language,
    )
    if not round_.searches:
        round_.outcome = "no_queries"
        return round_
    round_.results, round_.outcomes = _search_all(
        port, round_.searches, max_workers=max_workers, on_step=on_step
    )
    round_.found = unread(
        apply_regime_changes(
            merge_hits(
                round_.searches, round_.results, language=plan.language
            ),
            plan,
            round_.searches,
        ),
        reads,
    )
    round_.selected = select_decisions(
        round_.found,
        max_decisions=min(max_reads, AFTER_READING_PER_ISSUE * len(missing)),
        per_level_min=0,
        issue_ids=missing,
        forum=plan.forum_canton,
    )
    return round_


def add_round(case_law: CaseLawResult, round_: AfterReading) -> None:
    """Record the round's searches and decisions in ``case_law``.

    The searches, their hits and outcomes go before the ``similar`` ones
    (so ``search_trace.search_outcomes`` stays one per entry of
    ``queries``, then of ``similar``), those left out to ``dropped``; the
    decisions found that no earlier search found join ``ranked`` (after
    the others), those found again take the round's issues, and the
    decisions to read join ``selected`` (as the ``ranked`` entry, so a
    decision found again is one candidate).
    """
    position = next(
        (
            index
            for index, search in enumerate(case_law.searches)
            if search.kind == "similar"
        ),
        len(case_law.searches),
    )
    case_law.searches[position:position] = round_.searches
    case_law.results[position:position] = round_.results
    case_law.outcomes[position:position] = round_.outcomes
    case_law.dropped.extend(round_.dropped)
    known = {candidate.key: candidate for candidate in case_law.ranked}
    for candidate in round_.found:
        earlier = known.get(candidate.key)
        if earlier is None:
            candidate.order = len(case_law.ranked)
            case_law.ranked.append(candidate)
            known[candidate.key] = candidate
            continue
        for issue_id in candidate.issues:
            if issue_id not in earlier.issues:
                earlier.issues.append(issue_id)
    round_.selected = [known[candidate.key] for candidate in round_.selected]
    case_law.selected.extend(round_.selected)
