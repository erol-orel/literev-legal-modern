"""The lawyer's own choice of decisions, for « Mettre à jour avec ma sélection ».

A research can be run again with decisions the lawyer chose to read and
decisions the lawyer set aside (``ResearchOptions.lawyer_reads`` and
``lawyer_excluded``):

- the decisions set aside are dropped from every search, by wrapping the
  case-law ports (:class:`ExcludingCaseLaw`, :class:`ExcludingSimilarCaseLaw`),
  so no later round (citation chaining, the search after reading, the
  forum's daily rate) brings them back;
- the decisions chosen are read first (:func:`lawyer_first`): taken from the
  decisions found when the searches found them again, else looked up by their
  citation; the engine's own choice fills the places left up to
  ``max_decisions``.

A memo that is updated also keeps its best decisions (:func:`keep_known`,
``ResearchOptions.known_reads``). Two runs of one question write other
queries: on 32 plans of the gold questions, a third of the decisions shown to
the choosing model were the same from one run to the next, and the memos of
one question shared 20 to 70 % of the decisions read. An update that lost
what the first memo relied on would be no update.
"""

from __future__ import annotations

import logging

from collections.abc import Sequence
from typing import Any

from lr_contracts.research import (
    CaseLawHit,
    CaseLawHits,
    CaseLawSearchPort,
    CourtLevel,
    SimilarCaseLawPort,
)

from .case_law import is_leading
from .chaining import find_cited
from .citations import find_decision_citations
from .model import Candidate

logger = logging.getLogger(__name__)

# Decisions the lawyer can have read in one run, on top of none of the
# engine's (a reading is one model call each).
MAX_LAWYER_READS = 20

# Decisions of the memo being updated read again beside the engine's choice.
MAX_KNOWN_READS = 8

# Decisions read when looking one up by its citation in its own source.
LOOKUP_SIZE = 10

# A decision: its source (index) and record key.
DecisionKey = tuple[str, str]
# A decision the lawyer chose: source, record key and citation (to look it
# up when the searches do not find it again).
LawyerPick = tuple[str, str, str]


def _kept(
    hits: list[CaseLawHit], excluded: frozenset[DecisionKey]
) -> list[CaseLawHit]:
    kept = [
        hit for hit in hits if (hit.source, hit.record_key) not in excluded
    ]
    if isinstance(hits, CaseLawHits):
        return CaseLawHits(kept, hits.report)
    return kept


class ExcludingCaseLaw:
    """A case-law port whose searches never return the ``excluded``
    decisions."""

    def __init__(
        self, port: CaseLawSearchPort, excluded: frozenset[DecisionKey]
    ) -> None:
        self._port = port
        self._excluded = excluded

    def search(
        self,
        query: str,
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
        cantons: Sequence[str] | None = None,
        require_most_terms: bool = False,
        levels: Sequence[CourtLevel] | None = None,
    ) -> list[CaseLawHit]:
        kwargs: dict[str, Any] = {
            "languages": languages,
            "sources": sources,
            "size": size,
        }
        # Passed only when set, as the engine does (a port may predate them).
        if cantons is not None:
            kwargs["cantons"] = cantons
        if require_most_terms:
            kwargs["require_most_terms"] = True
        if levels is not None:
            kwargs["levels"] = levels
        return _kept(self._port.search(query, **kwargs), self._excluded)

    def fetch_text(self, source: str, record_key: str) -> str:
        return self._port.fetch_text(source, record_key)


class ExcludingSimilarCaseLaw:
    """A semantic port whose results never hold the ``excluded``
    decisions."""

    def __init__(
        self, port: SimilarCaseLawPort, excluded: frozenset[DecisionKey]
    ) -> None:
        self._port = port
        self._excluded = excluded

    def similar(
        self,
        texts: Sequence[str],
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
    ) -> list[list[CaseLawHit]]:
        return [
            _kept(hits, self._excluded)
            for hits in self._port.similar(
                texts, languages=languages, sources=sources, size=size
            )
        ]


def _look_up(
    port: CaseLawSearchPort, pick: LawyerPick, first_order: int
) -> Candidate | None:
    """The chosen decision looked up by its citation, if it is found.

    In its own source first, by its record key: a citation without a known
    form (« CACI 25 janvier 2023/29 ») finds it too.
    """
    source, record_key, citation = pick
    own = next(
        (
            hit
            for hit in port.search(
                citation, languages=(), sources=(source,), size=LOOKUP_SIZE
            )
            if (hit.source, hit.record_key) == (source, record_key)
        ),
        None,
    )
    if own is not None:
        return Candidate(
            hit=own,
            order=first_order,
            queries=[citation],
            leading=is_leading(own),
            chained=True,
        )
    keys = [c.key for c in find_decision_citations(citation)]
    if not keys:
        return None
    found = find_cited(
        port, [(keys[0], citation, [], [])], first_order, limit=1
    )
    return next(
        (c for c in found if c.key == (source, record_key)),
        found[0] if found else None,
    )


def _find(
    picks: Sequence[LawyerPick],
    ranked: list[Candidate],
    port: CaseLawSearchPort,
) -> tuple[list[Candidate], list[str]]:
    """``picks`` as candidates, and the citations of those not found: taken
    from ``ranked``, else looked up by their citation and added to it."""
    by_key = {candidate.key: candidate for candidate in ranked}
    chosen: list[Candidate] = []
    not_found: list[str] = []
    for pick in picks:
        source, record_key, citation = pick
        candidate = by_key.get((source, record_key))
        if candidate is None:
            try:
                candidate = _look_up(port, pick, len(ranked))
            except Exception:  # one lookup must not fail the research
                logger.exception("Looking up %s failed.", citation)
                candidate = None
            if candidate is not None and candidate.key not in by_key:
                ranked.append(candidate)
                by_key[candidate.key] = candidate
        if candidate is None:
            not_found.append(citation or record_key)
        elif candidate not in chosen:
            chosen.append(candidate)
    return chosen, not_found


def keep_known(
    selected: list[Candidate],
    ranked: list[Candidate],
    known: Sequence[LawyerPick],
    port: CaseLawSearchPort,
) -> tuple[list[Candidate], dict[str, Any]]:
    """The decisions to read, with those the memo being updated relied on.

    Parameters
    ----------
    selected
        The decisions chosen in this run, best first; none loses its place.
    ranked
        Every decision found; one looked up by its citation is added to it.
    known
        The earlier memo's highly relevant decisions, best first.
    port
        The case-law port, for those the searches did not find again.

    Returns
    -------
    tuple[list[Candidate], dict[str, Any]]
        ``selected`` and at most ``MAX_KNOWN_READS`` of ``known`` it lacks,
        and the memo's ``search_trace.known``: ``again`` (chosen in this run
        too), ``added`` and ``not_found``, as citations.
    """
    have = {candidate.key for candidate in selected}
    picks = list(dict.fromkeys(known))
    again = [pick[2] for pick in picks if pick[:2] in have]
    missing = [pick for pick in picks if pick[:2] not in have]
    found, not_found = _find(missing[:MAX_KNOWN_READS], ranked, port)
    added = [candidate for candidate in found if candidate.key not in have]
    return selected + added, {
        "again": again,
        "added": [candidate.hit.citation for candidate in added],
        "not_found": not_found,
    }


def lawyer_first(
    selected: list[Candidate],
    ranked: list[Candidate],
    picks: Sequence[LawyerPick],
    port: CaseLawSearchPort,
    *,
    max_decisions: int,
) -> tuple[list[Candidate], dict[str, Any]]:
    """The decisions to read: the lawyer's first, then the engine's.

    Parameters
    ----------
    selected
        The engine's choice, best first.
    ranked
        Every decision found; a chosen decision looked up by its citation is
        added to it.
    picks
        The decisions the lawyer chose, in the lawyer's order (at most
        ``MAX_LAWYER_READS`` are read).
    port
        The case-law port, to look up a chosen decision the searches did not
        find again.
    max_decisions
        How many decisions to read; the lawyer's are read even beyond it.

    Returns
    -------
    tuple[list[Candidate], dict[str, Any]]
        The decisions to read, and what became of the lawyer's choice for
        the memo's ``search_trace.lawyer``: ``read`` (their citations) and
        ``not_found``.
    """
    chosen, not_found = _find(
        list(dict.fromkeys(picks))[:MAX_LAWYER_READS], ranked, port
    )
    keys = {candidate.key for candidate in chosen}
    rest = [candidate for candidate in selected if candidate.key not in keys]
    reads = chosen + rest[: max(0, max_decisions - len(chosen))]
    return reads, {
        "read": [candidate.hit.citation for candidate in chosen],
        "not_found": not_found,
    }
