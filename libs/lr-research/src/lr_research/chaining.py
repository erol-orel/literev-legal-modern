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

Then up to ``AUTHORITY_CHAINED`` leading decisions still unread are read on
the evidence that they are the authorities on the point
(:func:`authority_targets`): each decision read that cites one counts
``READ_CITATION_WEIGHT``, each decision found whose search passages cite it
(``Candidate.cited_by``, :mod:`lr_research.authority`) one, and
``AUTHORITY_EVIDENCE`` is needed: cited by two decisions read, by one read
and one found, or by three found. A decision read whose search passages cite
it too counts once, as a read. The chaining above follows the decisions
the reads cite most and, among those cited once (most of them), the first
listed; the model choosing the reading set leaves out leading decisions the
others cite. On the 23 saved G1 memos, the six leading gold decisions the
searches find were read 106 times out of 138: 15 of the 32 misses were cited
by a decision read, and gold read ranged from 2 to 7 of 11 on one question.
"""

from __future__ import annotations

import logging

from collections.abc import Sequence

from lr_contracts.research import CaseLawHit, CaseLawSearchPort

from .authority import own_keys
from .case_law import is_leading
from .citations import decision_keys, find_decision_citations, published_from
from .model import Candidate, ReadDecision, is_practice

logger = logging.getLogger(__name__)

# Cited decisions added after the first reading round, and the most
# citations tried to find them (a cited decision may not be in the index).
MAX_CHAINED = 4
MAX_CHAIN_LOOKUPS = 12
CHAIN_SEARCH_SIZE = 5
# Leading decisions read after the chained ones on the evidence that they are
# authorities (0 turns it off), the evidence needed, and what one decision
# read citing it counts (one decision found citing it counts 1).
AUTHORITY_CHAINED = 2
AUTHORITY_EVIDENCE = 3
READ_CITATION_WEIGHT = 2
_RELEVANCE_ORDER = {"high": 0, "medium": 1, "low": 2, "none": 3}

# (citation key, citation to look it up by, issues, queries)
Target = tuple[str, str, list[str], list[str]]


def read_keys(read: ReadDecision) -> set[str]:
    """Every key under which a decision read may be cited.

    For a leading decision (ATF series) the docket its header names as the
    judgment it was published from (``6B_478/2016 du 8 juin 2017``) is an
    alias of the ATF citation.
    """
    hit = read.candidate.hit
    keys = decision_keys(hit)
    if read.candidate.leading and any(key.startswith("atf:") for key in keys):
        keys |= {citation.key for citation in published_from(read.source_text)}
    return keys


def cited_targets(
    reads: list[ReadDecision], known: set[str]
) -> list[tuple[str, str, list[str], list[str]]]:
    """The decisions most often cited by the reads and not yet read.

    Returns
    -------
    list[tuple[str, str, list[str], list[str]]]
        ``(key, citation, issues, queries)`` best first: leading decisions
        (ATF / BGE / DTF) before the others, those of the part of the
        official collection most of the leading decisions read belong to
        (:func:`read_part`: IV, criminal law, for a detention) before the
        other parts, then the most cited, then the most recent volume, ties
        in order of first citation; at most ``MAX_CHAIN_LOOKUPS``. In the
        production G1 runs, the four places went to ATF 125 II 554 (victim
        support), 113 Ib 155 and 123 III 10, older decisions of other parts
        cited twice or three times, while ATF 142 IV 237 (the proof of lost
        earnings), cited by one to four decisions read in each run, was
        read in one run of three.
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
    part = read_part(reads)
    ranked = sorted(
        order,
        key=lambda key: (
            not key.startswith("atf:"),
            bool(part) and _atf_part(key) != part,
            -counts[key],
            -_atf_volume(key),
            order.index(key),
        ),
    )
    return [
        (key, labels[key], issues[key], queries[key])
        for key in ranked[:MAX_CHAIN_LOOKUPS]
    ]


def _atf_part(key: str) -> str:
    """The part of an ATF key (``atf:142:IV:237``: ``IV``), else ``""``."""
    fields = key.split(":")
    return fields[2] if key.startswith("atf:") and len(fields) > 2 else ""


def _atf_volume(key: str) -> int:
    """The volume of an ATF key (``atf:142:IV:237``: 142), else 0."""
    fields = key.split(":")
    if key.startswith("atf:") and len(fields) > 1 and fields[1].isdigit():
        return int(fields[1])
    return 0


def read_part(reads: list[ReadDecision]) -> str:
    """The part of the official collection (I, Ia, II, III, IV, V…) most
    of the leading decisions read belong to, ``""`` when none is read or
    two parts tie. Each decision counts once (an ATF read twice, or under
    its docket, too)."""
    parts: dict[str, int] = {}
    seen: set[str] = set()
    for read in reads:
        if not read.ok or read.relevance_level == "none":
            continue
        for key in read_keys(read):
            part = _atf_part(key)
            if part and key not in seen:
                seen.add(key)
                parts[part] = parts.get(part, 0) + 1
    if not parts:
        return ""
    ranked = sorted(parts.values(), reverse=True)
    if len(ranked) > 1 and ranked[0] == ranked[1]:
        return ""
    return max(parts, key=lambda name: parts[name])


def authority_targets(
    reads: list[ReadDecision],
    ranked: Sequence[Candidate],
    known: set[str],
) -> list[Target]:
    """The unread leading decisions with the evidence of an authority.

    A decision's evidence is ``READ_CITATION_WEIGHT`` for each decision read
    (successfully, and not irrelevant) whose ``cited`` names it, plus its
    ``cited_by`` when the searches found it: the decisions found whose search
    passages cite it (:mod:`lr_research.authority`). The citations of a read
    are counted once per decision, under any of its keys (an ATF and the
    docket it was published from are one decision), and each citing
    decision once, at its strongest weight: a read whose own search
    passages cite the decision is in its ``cited_by`` as well, and counts
    ``READ_CITATION_WEIGHT`` only.

    Parameters
    ----------
    reads
        Every decision read so far, the chained ones included.
    ranked
        Every decision found, best first.
    known
        The keys of the decisions read (:func:`read_keys`).

    Returns
    -------
    list[Target]
        ``(key, citation, issues, queries)`` of the leading decisions not in
        ``known`` whose evidence reaches ``AUTHORITY_EVIDENCE`` (an ATF /
        BGE / DTF the reads cite, or a found candidate that is leading or
        the judgment an ATF was published from; never a practice decision):
        the strongest first, then the best ranked among those found, then
        in order of first citation; at most ``MAX_CHAIN_LOOKUPS``.
        ``issues`` and ``queries`` are those of the reads citing it (a found
        decision keeps its own as well).
    """
    if AUTHORITY_CHAINED <= 0:
        return []
    owner: dict[str, int] = {}
    for index, candidate in enumerate(ranked):
        for key in own_keys(candidate):
            owner.setdefault(key, index)
    citing: dict[str, set[int]] = {}
    # The decisions each read's search passages cite: counted in their
    # ``cited_by`` already.
    in_passages: dict[int, set[str]] = {}
    labels: dict[str, str] = {}
    issues: dict[str, list[str]] = {}
    queries: dict[str, list[str]] = {}
    order: list[str] = []
    for number, read in enumerate(reads):
        if not read.ok or read.relevance_level == "none":
            continue
        own = read_keys(read)
        in_passages[number] = {
            citation.key
            for passage in (
                *read.candidate.passages,
                *read.candidate.twin_passages,
            )
            for citation in find_decision_citations(passage)
        }
        for entry in read.cited:
            for citation in find_decision_citations(entry):
                if citation.key in known or citation.key in own:
                    continue
                found_at = owner.get(citation.key)
                # One entry per decision: a found one under its rank.
                target = citation.key if found_at is None else f"#{found_at}"
                if target not in citing:
                    order.append(target)
                    citing[target] = set()
                    labels[target] = citation.label
                    issues[target] = []
                    queries[target] = []
                citing[target].add(number)
                for issue_id in read.issues:
                    if issue_id not in issues[target]:
                        issues[target].append(issue_id)
                for query in read.candidate.queries:
                    if query not in queries[target]:
                        queries[target].append(query)
    rows: list[tuple[int, int, int, Target]] = []
    for target in order:
        if target.startswith("#"):
            continue
        evidence = READ_CITATION_WEIGHT * len(citing[target])
        if target.startswith("atf:") and evidence >= AUTHORITY_EVIDENCE:
            rows.append(
                (
                    -evidence,
                    len(ranked),
                    order.index(target),
                    (target, labels[target], issues[target], queries[target]),
                )
            )
    for index, candidate in enumerate(ranked):
        keys = own_keys(candidate)
        leading = candidate.leading or any(k.startswith("atf:") for k in keys)
        if (
            not keys
            or not leading
            or is_practice(candidate.hit)
            or keys & known
            # A second candidate for a decision ranked higher.
            or all(owner[key] != index for key in keys)
        ):
            continue
        target = f"#{index}"
        reads_citing = citing.get(target, set())
        # A read whose passages cite it counts as a read, not twice.
        counted = sum(1 for n in reads_citing if in_passages[n] & keys)
        evidence = READ_CITATION_WEIGHT * len(reads_citing) + max(
            0, candidate.cited_by - counted
        )
        if evidence < AUTHORITY_EVIDENCE:
            continue
        key = min(keys, key=lambda k: (not k.startswith("atf:"), k))
        rows.append(
            (
                -evidence,
                index,
                order.index(target) if target in citing else len(order),
                (
                    key,
                    candidate.hit.citation or labels.get(target, key),
                    issues.get(target, []),
                    queries.get(target, []),
                ),
            )
        )
    rows.sort(key=lambda row: row[:3])
    return [row[3] for row in rows[:MAX_CHAIN_LOOKUPS]]


def find_cited(
    port: CaseLawSearchPort,
    targets: list[Target],
    first_order: int,
    *,
    found: Sequence[Candidate] = (),
    limit: int | None = None,
) -> list[Candidate]:
    """Find the cited decisions, until ``limit`` (default ``MAX_CHAINED``)
    are found.

    A decision the searches already found (in ``found``) is taken from
    there; any other is looked up by its citation, and a hit is kept only if
    it is that decision.
    """
    wanted = MAX_CHAINED if limit is None else limit
    candidates: list[Candidate] = []
    for key, label, issue_ids, queries in targets:
        if len(candidates) >= wanted:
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
