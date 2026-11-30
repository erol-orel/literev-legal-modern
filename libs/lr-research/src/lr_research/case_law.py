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

logger = logging.getLogger(__name__)

INTERNATIONAL_SOURCES: tuple[str, ...] = ("echr",)
"""Source keys searched with the English queries."""

SEARCH_SIZE = 20
ISSUE_BONUS = 1.0
LEADING_BONUS = 0.75
ADVERSE_MIN = 2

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


def build_searches(
    plan: Plan,
    *,
    languages: list[str],
    sources: tuple[str, ...] | None,
    include_international: bool,
) -> list[Search]:
    """List the searches to run, deduplicated by language and query.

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
    list[Search]
        In plan order: issue by issue, language by language, supporting
        queries before adverse ones.
    """
    international = tuple(
        s for s in INTERNATIONAL_SOURCES if sources is None or s in sources
    )
    query_languages = list(languages)
    if include_international and international:
        query_languages.append("en")
    merged: dict[tuple[str, str], Search] = {}
    for issue in plan.issues:
        for lang in query_languages:
            scope = international if lang == "en" else sources
            for adverse, pool in (
                (False, issue.queries),
                (True, issue.adverse_queries),
            ):
                for query in pool.get(lang, []):
                    key = (lang, query.lower())
                    known = merged.get(key)
                    if known is None:
                        merged[key] = Search(
                            lang, query, scope, (issue.id,), adverse
                        )
                    else:
                        issues = known.issues
                        if issue.id not in issues:
                            issues = (*issues, issue.id)
                        merged[key] = Search(
                            lang,
                            known.query,
                            scope,
                            issues,
                            known.adverse or adverse,
                        )
    return list(merged.values())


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


def merge_hits(
    searches: list[Search], results: list[list[CaseLawHit]]
) -> list[Candidate]:
    """Merge search results into ranked candidates.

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
        scores = [h.score for h in hits if math.isfinite(h.score)]
        top = max(scores, default=0.0)
        seen: set[tuple[str, str]] = set()
        for rank, hit in enumerate(hits):
            key = (hit.source, hit.record_key)
            if key in seen:
                continue
            seen.add(key)
            if top > 0 and math.isfinite(hit.score):
                norm = max(0.0, min(1.0, hit.score / top))
            else:
                norm = 1.0 / (1 + rank)
            candidate = candidates.get(key)
            if candidate is None:
                candidate = Candidate(
                    hit=hit, order=len(candidates), leading=is_leading(hit)
                )
                candidates[key] = candidate
            candidate.score += norm
            for issue_id in search.issues:
                if issue_id not in candidate.issues:
                    candidate.issues.append(issue_id)
            if search.query not in candidate.queries:
                candidate.queries.append(search.query)
            candidate.adverse = candidate.adverse or search.adverse
            for passage in hit.passages:
                cleaned = clean_passage(passage)
                if cleaned and cleaned not in candidate.passages:
                    candidate.passages.append(cleaned)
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
        The selection, in rank order. After the level minimum come up to
        ``ADVERSE_MIN`` decisions found by adverse queries, then one decision
        per uncovered issue, then the best remaining ones.
    """
    chosen: list[Candidate] = []
    keys: set[tuple[str, str]] = set()

    def take(candidate: Candidate) -> None:
        if len(chosen) < max_decisions and candidate.key not in keys:
            chosen.append(candidate)
            keys.add(candidate.key)

    pools = {
        level: [c for c in ranked if c.hit.level == level] for level in LEVELS
    }
    for rank in range(per_level_min):
        for level in LEVELS:
            if rank < len(pools[level]):
                take(pools[level][rank])
    missing_adverse = ADVERSE_MIN - sum(1 for c in chosen if c.adverse)
    for candidate in [c for c in ranked if c.adverse and c.key not in keys][
        : max(0, missing_adverse)
    ]:
        take(candidate)
    for issue_id in issue_ids:
        if any(issue_id in c.issues for c in chosen):
            continue
        for candidate in ranked:
            if issue_id in candidate.issues and candidate.key not in keys:
                take(candidate)
                break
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
    searches = build_searches(
        plan,
        languages=languages,
        sources=sources,
        include_international=include_international,
    )
    results: list[list[CaseLawHit]] = [[] for _ in searches]
    failed: dict[int, Exception] = {}
    if searches:
        with ThreadPoolExecutor(
            max_workers=max(1, min(max_workers, len(searches)))
        ) as pool:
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
                for future in futures:
                    future.cancel()
                raise
    if searches and len(failed) == len(searches):
        raise SearchUnavailable(str(next(iter(failed.values()))))
    warnings = [
        t(
            "warn.search_failed",
            language,
            query=searches[index].query,
            language=searches[index].language,
        )
        for index in sorted(failed)
    ]
    ranked = merge_hits(searches, results)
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
        if any(s.language == "en" for s in searches):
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
