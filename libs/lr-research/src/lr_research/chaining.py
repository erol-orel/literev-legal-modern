"""Citation chaining: follow the leading decisions the decisions read rely on.

A Swiss lawyer finds ATF 149 IV 289 or ATF 146 IV 332 by reading the cantonal
decisions that cite them, not by luck in a keyword search. After the reading
stage, the decisions most often listed in ``cited`` and not yet read (leading
decisions first) are taken from the decisions the searches already found, or
looked up in the case-law index by their citation; a hit is accepted only
when its own citation designates the same decision. Targets missing from the
index are skipped until ``MAX_CHAINED`` decisions are found. The same judgment
appearing twice (as ``ATF 143 IV 339`` and as its docket ``6B_478/2016``) is
read once.
"""

from __future__ import annotations

import logging

from collections.abc import Sequence

from lr_contracts.research import CaseLawHit, CaseLawSearchPort

from .case_law import is_leading
from .citations import decision_keys, find_decision_citations
from .model import Candidate, ReadDecision

logger = logging.getLogger(__name__)

# Cited decisions added after the first reading round, and the most
# citations tried to find them (a cited decision may not be in the index).
MAX_CHAINED = 4
MAX_CHAIN_LOOKUPS = 12
CHAIN_SEARCH_SIZE = 5
_HEADER_CHARS = 800
_RELEVANCE_ORDER = {"high": 0, "medium": 1, "low": 2, "none": 3}


def read_keys(read: ReadDecision) -> set[str]:
    """Every key under which a decision read may be cited.

    For a leading decision (ATF series) the docket printed in its header
    (``6B_478/2016 du 8 juin 2017``) is an alias of the ATF citation.
    """
    hit = read.candidate.hit
    keys = decision_keys(hit)
    if read.candidate.leading and any(key.startswith("atf:") for key in keys):
        keys |= {
            citation.key
            for citation in find_decision_citations(
                read.source_text[:_HEADER_CHARS]
            )
            if citation.key.startswith("docket:")
        }
    return keys


def cited_targets(
    reads: list[ReadDecision], known: set[str]
) -> list[tuple[str, str, list[str], list[str]]]:
    """The decisions most often cited by the reads and not yet read.

    Returns
    -------
    list[tuple[str, str, list[str], list[str]]]
        ``(key, citation, issues, queries)`` best first: leading decisions
        (ATF / BGE / DTF) before the others, then the most cited, ties in
        order of first citation; at most ``MAX_CHAIN_LOOKUPS``.
    """
    counts: dict[str, int] = {}
    labels: dict[str, str] = {}
    issues: dict[str, list[str]] = {}
    queries: dict[str, list[str]] = {}
    order: list[str] = []
    for read in reads:
        if not read.ok or read.relevance_level == "none":
            continue
        for entry in read.cited:
            for citation in find_decision_citations(entry):
                if citation.key in known:
                    continue
                if citation.key not in counts:
                    order.append(citation.key)
                    counts[citation.key] = 0
                    labels[citation.key] = citation.label
                    issues[citation.key] = []
                    queries[citation.key] = []
                counts[citation.key] += 1
                for issue_id in read.issues:
                    if issue_id not in issues[citation.key]:
                        issues[citation.key].append(issue_id)
                for query in read.candidate.queries:
                    if query not in queries[citation.key]:
                        queries[citation.key].append(query)
    ranked = sorted(
        order,
        key=lambda key: (
            not key.startswith("atf:"),
            -counts[key],
            order.index(key),
        ),
    )
    return [
        (key, labels[key], issues[key], queries[key])
        for key in ranked[:MAX_CHAIN_LOOKUPS]
    ]


def find_cited(
    port: CaseLawSearchPort,
    targets: list[tuple[str, str, list[str], list[str]]],
    first_order: int,
    *,
    found: Sequence[Candidate] = (),
) -> list[Candidate]:
    """Find the cited decisions, until ``MAX_CHAINED`` are found.

    A decision the searches already found (in ``found``) is taken from
    there; any other is looked up by its citation, and a hit is kept only if
    it is that decision.
    """
    candidates: list[Candidate] = []
    for key, label, issue_ids, queries in targets:
        if len(candidates) >= MAX_CHAINED:
            break
        known = next((c for c in found if key in decision_keys(c.hit)), None)
        if known is not None:
            known.chained = True
            for issue_id in issue_ids:
                if issue_id not in known.issues:
                    known.issues.append(issue_id)
            candidates.append(known)
            continue
        try:
            hits: list[CaseLawHit] = list(
                port.search(
                    label, languages=(), sources=None, size=CHAIN_SEARCH_SIZE
                )
            )
        except Exception:
            logger.exception("Looking up %s failed", label)
            continue
        for hit in hits:
            if key in decision_keys(hit):
                candidates.append(
                    Candidate(
                        hit=hit,
                        order=first_order + len(candidates),
                        issues=list(issue_ids),
                        queries=[label, *queries],
                        leading=is_leading(hit),
                        chained=True,
                    )
                )
                break
    return candidates


def dedupe_reads(reads: list[ReadDecision]) -> list[ReadDecision]:
    """Keep one reading per judgment, merging the issues of duplicates.

    A judgment read twice (its ATF citation and its docket) keeps the
    leading, successfully read, most relevant reading.
    """
    kept: list[ReadDecision] = []
    keys: list[set[str]] = []
    for read in reads:
        own = read_keys(read)
        twin = next(
            (index for index, other in enumerate(keys) if own & other), None
        )
        if twin is None:
            kept.append(read)
            keys.append(own)
            continue
        other = kept[twin]
        better, worse = (
            (read, other) if _rank(read) < _rank(other) else (other, read)
        )
        for issue_id in worse.issues:
            if issue_id not in better.issues:
                better.issues.append(issue_id)
        kept[twin] = better
        keys[twin] = keys[twin] | own
    return kept


def _rank(read: ReadDecision) -> tuple[int, int, int]:
    return (
        0 if read.candidate.leading else 1,
        0 if read.ok else 1,
        _RELEVANCE_ORDER.get(read.relevance_level, 2),
    )
