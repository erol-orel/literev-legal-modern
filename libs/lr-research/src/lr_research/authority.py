"""Co-citation authority: the decisions the decisions found keep citing.

A lawyer recognises the leading decision on a point because every judgment
on that point cites it: ATF 143 IV 339 for the daily rate of moral damages
after unjustified detention, BGE 130 III 28 for the days an employer has to
dismiss with immediate effect. A keyword search does not see it: the leading
decision is short, often written in another language than the question, and
ranks below the many judgments applying it, when its words match at all.
Citation chaining (``lr_research.chaining``) finds such decisions only after
the reading, among the few the reader lists; this step finds them before the
reading set is chosen, from what the searches returned.

:func:`add_authorities` runs on the merged ranking. It reads the decisions
cited in the matched passages of the best ``AUTHORITY_POOL`` candidates and
of the forum's best ``FORUM_CITING`` (by ``forum_score``). Passages are
where a search's terms are, so the decisions cited there are cited for the
point searched, not for the admissibility of an appeal. A decision's
``cited_by`` is the number of those candidates citing it, under any of its
citations (an ATF and the docket it was published from are one decision);
a candidate never counts for itself. A decision cited by at least
``COCITED_MIN`` of them is an authority:

- **ranking:** its ``authority`` is ``AUTHORITY_BONUS * (RANK_K + 1) /
  (RANK_K + 1 + r)``, where ``r`` counts the authorities cited by more
  candidates; ``case_law.final_score`` adds it, as it adds the leading
  bonus;
- **recall:** the ``AUTHORITY_LOOKUPS`` most cited authorities that no
  search found are looked up by their citation (one search each, in
  parallel, accepted only when the hit is that decision, as citation
  chaining does) and join the candidates. Their search passages are
  dropped (a lookup's highlights only repeat the citation); they take the
  issues the candidates citing them rank high for (their ``strong_issues``;
  none when no citing candidate ranks high for one, and the reader then
  reads it against every issue) and their queries, which the reader's
  excerpts centre on. They have no strong issue of their own, so they
  answer no issue in the quota selection.

The step costs no search for the decisions already found and at most
``AUTHORITY_LOOKUPS`` searches; a failed lookup is skipped. Setting
``AUTHORITY_POOL`` to 0 turns it off.
"""

from __future__ import annotations

import dataclasses
import logging

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from lr_contracts.research import CaseLawHit, CaseLawSearchPort

# Through the module: scripts/replay_retrieval.py --set patches its
# constants (RANK_K, OTHER_LANGUAGE_FACTOR) for this step too.
from . import case_law
from .citations import DecisionCitation, decision_keys, find_decision_citations
from .model import Candidate

logger = logging.getLogger(__name__)

# Best-ranked candidates whose passages are read for citations, and the
# forum's decisions (best forum_score first) read on top of them.
AUTHORITY_POOL = 200
FORUM_CITING = 10
# Citing candidates from which a decision is an authority. Replayed on 55
# stored runs (27 of G1, 28 of G2 to G8), a pool of 200 and a minimum of 2
# (100 and 3 before) put 0.26 more gold decisions of G1 in the chooser's
# pool and 0.29 more of G2 to G8, found 0.45 and 0.14 more among the first
# 300, at no more lookups (AUTHORITY_LOOKUPS): ATF 142 IV 237 and 144 IV 202,
# which the planner's wording found in 12 and 10 runs of 27, were found in
# 22 and 14.
COCITED_MIN = 2
# Bonus of the most cited authority; the others get less by their rank.
AUTHORITY_BONUS = 0.75
# Authorities no search found that are looked up by their citation, and the
# hits each lookup returns.
AUTHORITY_LOOKUPS = 10
LOOKUP_SIZE = 5
# Queries of the citing candidates an added authority takes for its reading.
AUTHORITY_QUERIES = 6

Key = tuple[str, str]


@dataclass(slots=True)
class Cited:
    """A decision cited in the passages of the candidates.

    ``key`` is its citation key (``atf:143:IV:339``), ``label`` the citation
    to look it up by, ``first`` the order it was first seen in, ``citing``
    the candidates citing it, ``issues`` the issues they rank high for
    (their ``strong_issues``) and ``queries`` theirs.
    """

    key: str
    label: str
    first: int
    citing: set[Key] = field(default_factory=set)
    issues: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)


def _extend(values: list[str], more: Sequence[str]) -> None:
    for value in more:
        if value not in values:
            values.append(value)


def lookup_label(citation: DecisionCitation) -> str:
    """The citation to look a decision up by.

    A leading decision cited in a list (« ATF 143 IV 339; 142 IV 237 »)
    loses its collection after the first; it is looked up as ``ATF 142 IV
    237``, which matches the ATF, BGE and DTF citations alike.
    """
    parts = citation.key.split(":")
    if parts[0] == "atf" and len(parts) == 4:
        return f"ATF {parts[1]} {parts[2]} {parts[3]}"
    return citation.label


def own_keys(candidate: Candidate) -> set[str]:
    """Every key the candidate may be cited under, its twin's included."""
    keys = decision_keys(candidate.hit)
    if candidate.twin is not None:
        keys |= decision_keys(candidate.twin)
    return keys


def citing_pool(ranked: list[Candidate], forum: str) -> list[Candidate]:
    """The candidates whose passages are read for citations.

    The best ``AUTHORITY_POOL`` of ``ranked``, then up to ``FORUM_CITING``
    decisions of the ``forum`` canton's courts found by a search (best
    ``forum_score`` first) that are not among them: a decision found by
    the forum's searches alone ranks last, yet cites the forum's practice.
    """
    pool = ranked[: max(0, AUTHORITY_POOL)]
    local = case_law.forum_decisions(
        ranked, forum, skip={candidate.key for candidate in pool}
    )
    return pool + local[: max(0, FORUM_CITING)]


def count_citations(pool: list[Candidate]) -> dict[str, Cited]:
    """The decisions cited in the passages of ``pool``, by citation key.

    Parameters
    ----------
    pool
        The citing candidates (:func:`citing_pool`).

    Returns
    -------
    dict[str, Cited]
        Each citation key with the candidates citing it, in the order the
        keys were first seen. A candidate's own keys (its twin's included)
        are skipped.
    """
    cited: dict[str, Cited] = {}
    for candidate in pool:
        own = own_keys(candidate)
        for passage in (*candidate.passages, *candidate.twin_passages):
            for citation in find_decision_citations(passage):
                if citation.key in own:
                    continue
                entry = cited.get(citation.key)
                if entry is None:
                    entry = Cited(
                        citation.key, lookup_label(citation), len(cited)
                    )
                    cited[citation.key] = entry
                if candidate.key in entry.citing:
                    continue
                entry.citing.add(candidate.key)
                # Only the issues the citing decision ranks high for: one
                # found far down an issue's searches (or by the forum's
                # alone) does not answer it, and the issue's place in the
                # reading set would go to a decision no search found.
                _extend(entry.issues, candidate.strong_issues)
                _extend(entry.queries, candidate.queries)
    return cited


def authority_bonus(count: int, counts: Sequence[int]) -> float:
    """The bonus of a decision cited by ``count`` candidates.

    Parameters
    ----------
    count
        How many candidates cite the decision.
    counts
        The citing counts of every authority.

    Returns
    -------
    float
        ``AUTHORITY_BONUS * (RANK_K + 1) / (RANK_K + 1 + r)`` where ``r`` is
        the number of authorities cited more often; 0 below
        ``COCITED_MIN``.
    """
    if count < COCITED_MIN:
        return 0.0
    above = sum(1 for other in counts if other > count)
    rank_k = case_law.RANK_K
    return AUTHORITY_BONUS * (rank_k + 1) / (rank_k + 1 + above)


def _look_up(
    port: CaseLawSearchPort,
    entries: list[Cited],
    *,
    sources: tuple[str, ...] | None,
    max_workers: int,
) -> list[CaseLawHit | None]:
    """Each entry's decision, looked up by its citation (``None`` if not
    found or the lookup failed)."""

    def one(entry: Cited) -> CaseLawHit | None:
        try:
            hits = port.search(
                entry.label, languages=(), sources=sources, size=LOOKUP_SIZE
            )
        except Exception as exc:  # a lookup never fails the research
            logger.warning(
                "Looking up a cited decision failed (%s).", type(exc).__name__
            )
            return None
        return next(
            (hit for hit in hits if entry.key in decision_keys(hit)), None
        )

    if not entries:
        return []
    workers = max(1, min(max_workers, len(entries)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, entries))


def _added(
    hit: CaseLawHit, entry: Cited, order: int, language: str
) -> Candidate:
    """A candidate for an authority no search found.

    It has no strong issue (``case_law._strong_issues``): it answers no
    issue in the quotas, whose issues it only takes for the reader.
    """
    leading = case_law.is_leading(hit)
    tagged = (hit.language or "").lower()
    languages = case_law.TAGGED_LANGUAGES
    foreign = (
        language in languages
        and not leading
        and tagged in languages
        and tagged != language
    )
    return Candidate(
        hit=dataclasses.replace(hit, passages=()),
        order=order,
        issues=list(entry.issues),
        queries=[entry.label, *entry.queries[:AUTHORITY_QUERIES]],
        leading=leading,
        language_factor=case_law.OTHER_LANGUAGE_FACTOR if foreign else 1.0,
    )


def add_authorities(
    ranked: list[Candidate],
    port: CaseLawSearchPort,
    *,
    sources: tuple[str, ...] | None,
    max_workers: int,
    forum: str = "",
    language: str = "",
) -> list[Candidate]:
    """Rank the authorities higher and add those no search found.

    Parameters
    ----------
    ranked
        The merged candidates, best first.
    port
        The case-law search, for the lookups.
    sources
        The sources searched (``None`` for all): an authority is looked up
        among them only.
    max_workers
        Lookups run in parallel.
    forum
        The forum canton's code, or ``""``.
    language
        The question's language (an added decision in another one keeps
        ``OTHER_LANGUAGE_FACTOR`` of its score, as a found one does).

    Returns
    -------
    list[Candidate]
        ``ranked`` and the authorities added, each with its ``cited_by`` and
        ``authority``, ranked again by ``case_law.final_score``; the added
        ones come after the others for equal scores.
    """
    if AUTHORITY_POOL <= 0 or not ranked:
        return ranked
    cited = count_citations(citing_pool(ranked, forum))
    owner: dict[str, Candidate] = {}
    for candidate in ranked:
        for key in own_keys(candidate):
            owner.setdefault(key, candidate)
    citing: dict[Key, set[Key]] = {}
    missing: list[Cited] = []
    for entry in cited.values():
        target = owner.get(entry.key)
        if target is not None:
            citing.setdefault(target.key, set()).update(
                entry.citing - {target.key}
            )
        elif len(entry.citing) >= COCITED_MIN:
            missing.append(entry)
    missing.sort(
        key=lambda e: (-len(e.citing), not e.key.startswith("atf:"), e.first)
    )
    wanted = missing[: max(0, AUTHORITY_LOOKUPS)]
    hits = _look_up(port, wanted, sources=sources, max_workers=max_workers)
    by_key = {candidate.key: candidate for candidate in ranked}
    added: list[Candidate] = []
    resolved: set[str] = set()
    for entry, hit in zip(wanted, hits, strict=True):
        if hit is None:
            continue
        known = by_key.get((hit.source, hit.record_key)) or next(
            (owner[key] for key in decision_keys(hit) if key in owner), None
        )
        if known is None:
            known = _added(hit, entry, len(ranked) + len(added), language)
            added.append(known)
            by_key[known.key] = known
        elif any(known is other for other in added):
            # Two citations of one judgment (an ATF and its docket).
            _extend(known.issues, entry.issues)
            _extend(known.queries, entry.queries[:AUTHORITY_QUERIES])
        for key in decision_keys(hit):
            owner.setdefault(key, known)
        citing.setdefault(known.key, set()).update(entry.citing - {known.key})
        resolved.add(entry.key)
    # A citation not found may still name a decision found or added under
    # another of its citations (the docket of an ATF).
    unresolved = []
    for entry in missing:
        if entry.key in resolved:
            continue
        target = owner.get(entry.key)
        if target is None:
            unresolved.append(len(entry.citing))
        else:
            citing.setdefault(target.key, set()).update(
                entry.citing - {target.key}
            )
    counts = [len(keys) for keys in citing.values()] + unresolved
    counts = [count for count in counts if count >= COCITED_MIN]
    for candidate in [*ranked, *added]:
        candidate.cited_by = len(citing.get(candidate.key, ()))
        candidate.authority = authority_bonus(candidate.cited_by, counts)
    logger.info(
        "Co-citation: %d authorities, %d looked up, %d added",
        len(counts),
        len(wanted),
        len(added),
    )
    return sorted(
        [*ranked, *added], key=lambda c: (-case_law.final_score(c), c.order)
    )
