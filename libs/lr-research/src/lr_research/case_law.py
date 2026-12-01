"""Case-law stage: run the planned searches, merge, rank and select.

Every query runs in its own language against the Swiss sources (and, in
English, against the ECHR). Hits are merged by ``(source, record_key)`` and
scored by their normalized retrieval score summed over the searches that
found them, a bonus per additional issue they match and a bonus for leading
decisions (ATF / BGE / DTF, ECtHR Grand Chamber). The selection then keeps
``max_decisions`` while guaranteeing a minimum per court level, some adverse
authority, and at least one decision per issue when the search found any.
"""

from __future__ import annotations

import logging
import math
import re

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from lr_contracts.research import CaseLawHit, CaseLawSearchPort

from .i18n import t
from .model import LEVELS, Candidate, Plan
from .text import fold

logger = logging.getLogger(__name__)

INTERNATIONAL_SOURCES: tuple[str, ...] = ("echr",)
"""Source keys searched with the English queries."""

SEARCH_SIZE = 20
MAX_SEARCHES = 60
RANK_K = 5
ISSUE_BONUS = 1.0
LEADING_BONUS = 0.75
ADVERSE_MIN = 2
SCORE_FLOOR = 0.25
"""Per-level quotas only take decisions scoring at least this share of the
best decision's score."""
FORMER_LAW_FACTOR = 0.5

_LEADING_RE = re.compile(
    r"\b(?:ATF|BGE|DTF)\s+\d{1,3}\s+(?:I[AV]?|II|III|IV|V)\b", re.IGNORECASE
)
_GRAND_CHAMBER_RE = re.compile(
    r"\[GC\]|grand(?:e)?\s+cham|gro(?:ß|ss)e\s+kammer|grande\s+camera",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"</?(?:em|mark|b|strong|i|span)(?:\s[^>]*)?>", re.I)


@dataclass(frozen=True, slots=True)
class Search:
    """One case-law query to run."""

    language: str
    query: str
    sources: tuple[str, ...] | None
    issues: tuple[str, ...]
    adverse: bool


@dataclass(slots=True)
class CaseLawResult:
    """Outcome of the case-law stage."""

    selected: list[Candidate]
    ranked: list[Candidate]
    searches: list[Search]
    sources_searched: list[str]
    sources_without_results: list[str]
    warnings: list[str] = field(default_factory=list)


class SearchUnavailable(Exception):
    """Every case-law search failed."""


def is_leading(hit: CaseLawHit) -> bool:
    """Whether ``hit`` is a leading decision (ATF series, ECtHR GC)."""
    if hit.source == "atf" or _LEADING_RE.search(hit.citation or ""):
        return True
    if hit.level == "international":
        text = " ".join((hit.citation or "", hit.title or "", hit.court or ""))
        return bool(_GRAND_CHAMBER_RE.search(text))
    return False


def clean_passage(text: str) -> str:
    """Strip highlight markup and collapse whitespace."""
    return re.sub(r"[ \t]+", " ", _TAG_RE.sub("", text or "")).strip()


def _query_key(language: str, query: str) -> tuple[str, frozenset[str]]:
    """Queries with the same words (in any order) are the same search."""
    words = {w for w in re.findall(r"\w+", fold(query)) if len(w) > 2}
    return language, frozenset(words or {fold(query).strip()})


def build_searches(
    plan: Plan,
    *,
    languages: list[str],
    sources: tuple[str, ...] | None,
    include_international: bool,
) -> tuple[list[Search], int]:
    """List the searches to run, deduplicated and capped.

    Parameters
    ----------
    plan
        The research plan.
    languages
        Swiss query languages.
    sources
        Source keys to search, or ``None`` for all.
    include_international
        Whether to run the English queries against the ECHR.

    Returns
    -------
    tuple[list[Search], int]
        The searches, best first, and how many were planned. Queries with
        the same words are merged; the order takes each issue's first query
        in every language before any second query, so the cap of
        ``MAX_SEARCHES`` trims the least useful ones.
    """
    international = tuple(
        s for s in INTERNATIONAL_SOURCES if sources is None or s in sources
    )
    use_echr = include_international and bool(international)
    merged: dict[tuple[str, frozenset[str]], Search] = {}
    order: list[tuple[str, frozenset[str]]] = []

    def add(
        lang: str,
        query: str,
        scope: tuple[str, ...] | None,
        issue_id: str,
        adverse: bool,
    ) -> None:
        target = "echr" if scope == international else "ch"
        key = (f"{lang}:{target}", _query_key(lang, query)[1])
        known = merged.get(key)
        if known is None:
            merged[key] = Search(lang, query, scope, (issue_id,), adverse)
            order.append(key)
        elif issue_id not in known.issues:
            merged[key] = Search(
                lang,
                known.query,
                scope,
                (*known.issues, issue_id),
                known.adverse,
            )

    pools = [i.queries for i in plan.issues] + [
        i.adverse_queries for i in plan.issues
    ]
    if use_echr:
        pools += [i.echr_queries for i in plan.issues]
    depth = max([len(q) for pool in pools for q in pool.values()] + [0])
    for rank in range(depth):
        for kind in ("rule", "adverse", "echr"):
            if kind == "echr" and not use_echr:
                continue
            for issue in plan.issues:
                if kind == "echr":
                    for lang, queries in issue.echr_queries.items():
                        if rank < len(queries):
                            add(
                                lang,
                                queries[rank],
                                international,
                                issue.id,
                                False,
                            )
                    continue
                pool = (
                    issue.adverse_queries
                    if kind == "adverse"
                    else issue.queries
                )
                for lang in languages:
                    queries = pool.get(lang, [])
                    if rank < len(queries):
                        add(
                            lang,
                            queries[rank],
                            sources,
                            issue.id,
                            kind == "adverse",
                        )
    searches = [merged[key] for key in order]
    return searches[:MAX_SEARCHES], len(searches)


def _run(port: CaseLawSearchPort, search: Search) -> list[CaseLawHit]:
    return list(
        port.search(
            search.query,
            languages=(search.language,),
            sources=search.sources,
            size=SEARCH_SIZE,
        )
    )


def final_score(candidate: Candidate) -> float:
    """Ranking score of a merged decision."""
    bonus = ISSUE_BONUS * max(0, len(candidate.issues) - 1)
    return (
        candidate.score + bonus + (LEADING_BONUS if candidate.leading else 0)
    )


def apply_regime_changes(
    candidates: list[Candidate], plan: Plan
) -> list[Candidate]:
    """Down-weight decisions taken before the governing law applied.

    When the planner reports that the law governing the issues changed on a
    date (for example the CPP on 1 January 2011), a decision dated before
    that date keeps only ``FORMER_LAW_FACTOR`` of its score. Candidates are
    returned re-ranked.
    """
    dates = [change.since for change in plan.regime_changes]
    if not dates:
        return candidates
    cutoff = max(dates)
    for candidate in candidates:
        decided = candidate.hit.decision_date or ""
        if decided and decided[:10] < cutoff:
            candidate.score *= FORMER_LAW_FACTOR
    return sorted(candidates, key=lambda c: (-final_score(c), c.order))


def _level_ranks(hits: list[CaseLawHit]) -> dict[tuple[str, str], int]:
    """Rank of each hit within its court level, best first.

    Scores of different levels (separate sub-searches, reranker logits) are
    not comparable, so only the order within a level is used.
    """
    by_level: dict[str, list[tuple[int, CaseLawHit]]] = {}
    for position, hit in enumerate(hits):
        by_level.setdefault(hit.level, []).append((position, hit))
    ranks: dict[tuple[str, str], int] = {}
    for entries in by_level.values():
        entries.sort(
            key=lambda pair: (
                -(pair[1].score if math.isfinite(pair[1].score) else -1e18),
                pair[0],
            )
        )
        for rank, (_, hit) in enumerate(entries):
            ranks.setdefault((hit.source, hit.record_key), rank)
    return ranks


def merge_hits(
    searches: list[Search], results: list[list[CaseLawHit]]
) -> list[Candidate]:
    """Merge search results into ranked candidates.

    Each search contributes ``(RANK_K + 1) / (RANK_K + 1 + rank)`` to a
    decision, where ``rank`` is its position within its court level in that
    search; contributions add up over searches.

    Parameters
    ----------
    searches
        The searches, in order.
    results
        Their hits (empty list for a failed search).

    Returns
    -------
    list[Candidate]
        Best first; ties keep the order in which decisions were first found.
    """
    candidates: dict[tuple[str, str], Candidate] = {}
    for search, hits in zip(searches, results, strict=True):
        ranks = _level_ranks(hits)
        seen: set[tuple[str, str]] = set()
        for hit in hits:
            key = (hit.source, hit.record_key)
            if key in seen:
                continue
            seen.add(key)
            norm = (RANK_K + 1) / (RANK_K + 1 + ranks[key])
            candidate = candidates.get(key)
            if candidate is None:
                candidate = Candidate(
                    hit=hit, order=len(candidates), leading=is_leading(hit)
                )
                candidates[key] = candidate
            candidate.score += norm
            if search.adverse:
                candidate.adverse_score += norm
            for issue_id in search.issues:
                if issue_id not in candidate.issues:
                    candidate.issues.append(issue_id)
            if search.query not in candidate.queries:
                candidate.queries.append(search.query)
            for passage in hit.passages:
                cleaned = clean_passage(passage)
                if cleaned and cleaned not in candidate.passages:
                    candidate.passages.append(cleaned)
    for candidate in candidates.values():
        # Found mainly by the searches for decisions that reduced or refused
        # such claims.
        candidate.adverse = candidate.adverse_score > (
            candidate.score - candidate.adverse_score
        )
    return sorted(
        candidates.values(), key=lambda c: (-final_score(c), c.order)
    )


def select_decisions(
    ranked: list[Candidate],
    *,
    max_decisions: int,
    per_level_min: int,
    issue_ids: list[str],
) -> list[Candidate]:
    """Choose the decisions to read.

    Parameters
    ----------
    ranked
        Candidates, best first.
    max_decisions
        How many to keep.
    per_level_min
        Minimum per court level (federal, cantonal, international), taken
        round-robin by rank when available.
    issue_ids
        Issues that should each get at least one decision.

    Returns
    -------
    list[Candidate]
        The selection, in rank order: first the best decision of every
        issue that has one (so no issue is left unread while decisions
        exist), then the level minimum, then up to ``ADVERSE_MIN`` decisions
        found mainly by adverse queries, then the best remaining ones.
    """
    chosen: list[Candidate] = []
    keys: set[tuple[str, str]] = set()

    def take(candidate: Candidate) -> None:
        if len(chosen) < max_decisions and candidate.key not in keys:
            chosen.append(candidate)
            keys.add(candidate.key)

    for issue_id in issue_ids:
        if any(issue_id in c.issues for c in chosen):
            continue
        for candidate in ranked:
            if issue_id in candidate.issues:
                take(candidate)
                break
    # Quotas never bring in decisions far below the best one: a generic
    # ECtHR hit is not worth a reading slot because it is international.
    floor = SCORE_FLOOR * max((final_score(c) for c in ranked), default=0.0)
    pools = {
        level: [
            c
            for c in ranked
            if c.hit.level == level and final_score(c) >= floor
        ]
        for level in LEVELS
    }
    for level in LEVELS:
        have = sum(1 for c in chosen if c.hit.level == level)
        for candidate in pools[level]:
            if have >= per_level_min:
                break
            if candidate.key not in keys:
                take(candidate)
                have += 1
    missing_adverse = ADVERSE_MIN - sum(1 for c in chosen if c.adverse)
    for candidate in [c for c in ranked if c.adverse and c.key not in keys][
        : max(0, missing_adverse)
    ]:
        take(candidate)
    for candidate in ranked:
        take(candidate)
    rank_of = {c.key: index for index, c in enumerate(ranked)}
    return sorted(chosen, key=lambda c: rank_of[c.key])


def search_case_law(
    plan: Plan,
    port: CaseLawSearchPort,
    *,
    languages: list[str],
    sources: tuple[str, ...] | None,
    include_international: bool,
    max_decisions: int,
    per_level_min: int,
    max_workers: int,
    on_step: Callable[[int, int], None],
) -> CaseLawResult:
    """Run the case-law stage.

    Raises
    ------
    SearchUnavailable
        When every search failed.
    """
    language = plan.language
    searches, planned = build_searches(
        plan,
        languages=languages,
        sources=sources,
        include_international=include_international,
    )
    results: list[list[CaseLawHit]] = [[] for _ in searches]
    failed: dict[int, Exception] = {}
    if searches:
        pool = ThreadPoolExecutor(
            max_workers=max(1, min(max_workers, len(searches)))
        )
        futures: dict[Future[list[CaseLawHit]], int] = {
            pool.submit(_run, port, search): index
            for index, search in enumerate(searches)
        }
        try:
            for done, future in enumerate(as_completed(futures), start=1):
                index = futures[future]
                try:
                    results[index] = future.result()
                except Exception as exc:
                    logger.exception("Case-law search failed")
                    failed[index] = exc
                on_step(done, len(searches))
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        pool.shutdown(wait=True)
    if searches and len(failed) == len(searches):
        raise SearchUnavailable(str(next(iter(failed.values()))))
    warnings = []
    if planned > len(searches):
        warnings.append(
            t(
                "warn.searches_truncated",
                language,
                kept=len(searches),
                total=planned,
            )
        )
    warnings += [
        t(
            "warn.search_failed",
            language,
            query=searches[index].query,
            language=searches[index].language,
        )
        for index in sorted(failed)
    ]
    ranked = apply_regime_changes(merge_hits(searches, results), plan)
    selected = select_decisions(
        ranked,
        max_decisions=max_decisions,
        per_level_min=per_level_min,
        issue_ids=[issue.id for issue in plan.issues],
    )
    with_hits = {c.hit.source for c in ranked}
    if sources:
        searched = list(sources)
    else:
        searched = sorted(with_hits)
        if any(s.sources == INTERNATIONAL_SOURCES for s in searches):
            searched += [s for s in INTERNATIONAL_SOURCES if s not in searched]
    without = [source for source in searched if source not in with_hits]
    return CaseLawResult(
        selected=selected,
        ranked=ranked,
        searches=searches,
        sources_searched=searched,
        sources_without_results=without,
        warnings=warnings,
    )
