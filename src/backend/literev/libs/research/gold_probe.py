"""Why a case-law search finds a decision or not.

``scripts/diagnose_gold.py`` asks, for each gold decision of the research
gold set, whether the indexes hold it and, for each search a research plan
runs or drops, whether the very sub-search the engine sends
(:meth:`~literev.libs.research.case_law.ElasticsearchCaseLawSearch
.level_searches`) matches it and at what rank. :class:`GoldProbe` answers
both, read-only:

- :meth:`GoldProbe.locate` finds the decision's documents (an ATF and the
  docket it was published from are both kept) by citation, docket or record
  key in every registered case-law index;
- :meth:`GoldProbe.probe` runs each search's sub-search for the decision's
  court level, restricted to the decision by an ``ids`` filter (no
  ``_index`` filter: Elasticsearch would then skip the level's other
  indexes and gather term statistics from the decision's alone, changing
  its score), then counts the decisions of the level that score higher
  (``min_score``): its rank among BM25's hits. When the
  exact query does not match, three variants say which clause excludes it:
  without the language filter, without requiring most terms, and without
  both. The query's words (as the decision's index analyses them) are
  checked one by one against the decision's searched fields, to name the
  words it lacks.

Ranks are Elasticsearch's, before the cross-encoder (``RERANK_ENABLED``)
reorders a level's hits.
"""

from __future__ import annotations

import logging
import math

from dataclasses import dataclass, field
from typing import Any, Hashable, Sequence, TypeVar

# Its constants are read through the module: scripts/diagnose_gold.py --set
# patches them there (KEYWORD_MINIMUM_SHOULD_MATCH).
from literev.libs.research import case_law
from literev.libs.research.case_law import (
    HIT_SOURCE_FIELDS,
    SEARCH_FIELDS,
    ElasticsearchCaseLawSearch,
    describe_error,
    hit_to_case_law,
    most_terms,
    msearch_with_retries,
    query_anchor,
)
from literev.libs.sources import SOURCES
from lr_research.case_law import Search, search_arguments
from lr_research.citations import decision_keys

logger = logging.getLogger(__name__)

# Documents a citation lookup reads before keeping those cited by the key.
LOCATE_SIZE = 50
# Strictly above the decision's own score, for float noise.
SCORE_MARGIN = 1e-6
# Hits of a restricted sub-search: the documents of the level's indexes
# sharing the decision's _id (one per index at most).
RESTRICTED_SIZE = 10
# Sub-searches sent in one msearch request.
MSEARCH_CHUNK = 100

Key = TypeVar("Key", bound=Hashable)


@dataclass(frozen=True)
class IndexedDecision:
    """One document of a gold decision in the case-law indexes."""

    source: str
    level: str
    index: str
    doc_id: str
    record_key: str
    language: str
    date: str
    citation: str


@dataclass
class Probe:
    """What one search does with one indexed decision.

    ``rank`` is the decision's 1-based rank among the hits of its court
    level for the exact sub-search (``None``: it does not match).
    ``unfiltered``, ``lenient`` and ``loose`` say whether it matches without
    the language filter, without requiring most terms, and without both.
    ``words`` are the query's words as the index analyses them, ``present``
    those the decision holds, ``needed`` how many must match.
    """

    in_scope: bool
    rank: int | None = None
    unfiltered: bool = False
    lenient: bool = False
    loose: bool = False
    words: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)
    needed: int = 1
    error: str = ""

    @property
    def missing(self) -> list[str]:
        """The query's words the decision lacks."""
        return [word for word in self.words if word not in self.present]


def needed_words(count: int, share: str) -> int:
    """How many of ``count`` words a search must match.

    Parameters
    ----------
    count
        Words of the query after analysis.
    share
        The search's ``minimum_should_match`` (``case_law.most_terms``: a
        percentage or a number of words), ``""`` when any word will do.

    Returns
    -------
    int
        At least one; the percentage of ``count`` rounded down, as
        Elasticsearch does, or the number, at most ``count``.
    """
    if not share:
        return 1
    if share.endswith("%"):
        return max(1, math.floor(float(share[:-1]) / 100 * count))
    return max(1, min(count, int(share)))


def restricted(
    body: dict[str, Any], decision: IndexedDecision
) -> dict[str, Any]:
    """``body`` matching ``decision``'s ``_id`` only, its score unchanged.

    The query becomes the ``must`` of a bool whose ``ids`` filter (no
    score) keeps the documents with the decision's ``_id``, one per index
    at most: :func:`_score` picks the decision's. No highlight and no
    ``_source`` come back.
    """
    return {
        "size": RESTRICTED_SIZE,
        "_source": False,
        "query": {
            "bool": {
                "must": [body["query"]],
                "filter": [{"ids": {"values": [decision.doc_id]}}],
            }
        },
    }


def outscoring(body: dict[str, Any], score: float) -> dict[str, Any]:
    """``body`` counting the documents scoring above ``score``."""
    return {
        "size": 0,
        "_source": False,
        "track_total_hits": True,
        "min_score": score * (1 + SCORE_MARGIN) if score > 0 else score,
        "query": body["query"],
    }


def _total(item: dict[str, Any]) -> int:
    total = (item.get("hits") or {}).get("total") or 0
    return int(total.get("value", 0) if isinstance(total, dict) else total)


def _score(item: dict[str, Any], index: str = "") -> float | None:
    """The score of the first hit (of ``index`` when given), or ``None``."""
    for hit in (item.get("hits") or {}).get("hits") or []:
        if not index or hit.get("_index") == index:
            return float(hit.get("_score") or 0.0)
    return None


class GoldProbe:
    """Read-only probes of the case-law indexes for one decision.

    Parameters
    ----------
    client
        The Elasticsearch client.
    port
        The case-law adapter whose sub-searches are probed.
    """

    def __init__(self, client: Any, port: ElasticsearchCaseLawSearch) -> None:
        self._client = client
        self._port = port
        self._analysed: dict[tuple[str, str], list[str]] = {}

    def locate(self, key: str, label: str) -> list[IndexedDecision]:
        """The documents of the decision citable as ``key``.

        Parameters
        ----------
        key
            Its citation key (``lr_research.citations``), e.g.
            ``atf:143:IV:339`` or ``docket:6B:528:2021``.
        label
            Its citation as written, e.g. ``ATF 143 IV 339``.

        Returns
        -------
        list[IndexedDecision]
            Every indexed document whose citation, docket or record key
            gives ``key`` (an ATF and the docket it was published from are
            two); empty when no index holds it.
        """
        variants = [label]
        if key.startswith("atf:"):
            _, volume, part, page = key.split(":")
            variants = [
                f"{prefix} {volume} {part} {page}"
                for prefix in ("ATF", "BGE", "DTF")
            ]
        should: list[dict[str, Any]] = [
            {"match_phrase": {name: variant}}
            for variant in dict.fromkeys(variants)
            for name in ("citation", "decision_type", "dockets", "record_key")
        ]
        body = {
            "size": LOCATE_SIZE,
            "_source": HIT_SOURCE_FIELDS,
            "query": {"bool": {"should": should, "minimum_should_match": 1}},
        }
        header = {
            "index": ",".join(source.key for source in SOURCES),
            "ignore_unavailable": True,
            "allow_no_indices": True,
        }
        item = msearch_with_retries(self._client, [("locate", header, body)])[
            "locate"
        ]
        if item.get("error"):
            logger.warning(
                "Locating %s failed: %s", label, describe_error(item["error"])
            )
            return []
        found: list[IndexedDecision] = []
        for hit in (item.get("hits") or {}).get("hits") or []:
            mapped = hit_to_case_law(hit)
            if mapped is None or key not in decision_keys(mapped):
                continue
            found.append(
                IndexedDecision(
                    source=mapped.source,
                    level=mapped.level,
                    index=str(hit.get("_index") or mapped.source),
                    doc_id=str(hit.get("_id") or mapped.record_key),
                    record_key=mapped.record_key,
                    language=mapped.language or "",
                    date=(mapped.decision_date or "")[:10],
                    citation=mapped.citation,
                )
            )
        return found

    def probe(
        self, decision: IndexedDecision, searches: Sequence[Search]
    ) -> list[Probe]:
        """What each search does with ``decision``.

        Parameters
        ----------
        decision
            One of :meth:`locate`'s documents.
        searches
            Keyword searches (``rule``, ``adverse``, ``echr`` or ``forum``),
            probed with the arguments the engine gives them
            (``lr_research.case_law.search_arguments``).

        Returns
        -------
        list[Probe]
            One per search, in order.
        """
        probes = [Probe(in_scope=False) for _ in searches]
        plan: list[tuple[tuple[int, str], dict[str, Any], dict[str, Any]]] = []
        levels: dict[int, tuple[dict[str, Any], dict[str, Any]]] = {}
        for position, search in enumerate(searches):
            arguments = search_arguments(search)
            arguments.pop("size")
            strict = self._level(decision, search.query, **arguments)
            if strict is None:
                continue
            probes[position].in_scope = True
            levels[position] = strict
            bodies = {
                "strict": strict,
                "unfiltered": self._level(
                    decision, search.query, **{**arguments, "languages": ()}
                ),
                "lenient": self._level(
                    decision,
                    search.query,
                    **{**arguments, "require_most_terms": False},
                ),
                "loose": self._level(
                    decision,
                    search.query,
                    **{
                        **arguments,
                        "languages": (),
                        "require_most_terms": False,
                    },
                ),
            }
            for variant, pair in bodies.items():
                if pair is not None:
                    header, body = pair
                    plan.append(
                        (
                            (position, variant),
                            header,
                            restricted(body, decision),
                        )
                    )
        scores: dict[int, float] = {}
        for (position, variant), item in self._msearch(plan).items():
            probe = probes[position]
            if item.get("error"):
                probe.error = describe_error(item["error"])
                continue
            score = _score(item, decision.index)
            if variant == "strict" and score is not None:
                scores[position] = score
            elif variant != "strict":
                setattr(probe, variant, score is not None)
        counts = self._msearch(
            [
                (
                    position,
                    levels[position][0],
                    outscoring(levels[position][1], score),
                )
                for position, score in scores.items()
            ]
        )
        for position, item in counts.items():
            if not item.get("error"):
                probes[position].rank = _total(item) + 1
        self._check_words(
            decision,
            [
                (searches[position], probe)
                for position, probe in enumerate(probes)
                if probe.in_scope and probe.rank is None
            ],
        )
        return probes

    def _msearch(
        self, plan: list[tuple[Key, dict[str, Any], dict[str, Any]]]
    ) -> dict[Key, dict[str, Any]]:
        """Run ``plan`` in ``msearch`` requests of ``MSEARCH_CHUNK``
        sub-searches (:func:`case_law.msearch_with_retries`)."""
        replies: dict[Key, dict[str, Any]] = {}
        for start in range(0, len(plan), MSEARCH_CHUNK):
            replies.update(
                msearch_with_retries(
                    self._client, plan[start : start + MSEARCH_CHUNK]
                )
            )
        return replies

    def _level(
        self,
        decision: IndexedDecision,
        query: str,
        **arguments: Any,
    ) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """The ``(header, body)`` of the sub-search over ``decision``'s level,
        or ``None`` when the search does not reach its index."""
        for level, header, body in self._port.level_searches(
            query, size=1, **arguments
        ):
            if level == decision.level and decision.source in str(
                header.get("index", "")
            ).split(","):
                return header, body
        return None

    def _words(self, index: str, query: str) -> list[str]:
        """The query's words, one per position the index's analyser keeps
        (stop words and elided articles dropped), cached per index."""
        cached = self._analysed.get((index, query))
        if cached is not None:
            return cached
        try:
            reply = self._client.indices.analyze(
                index=index, field="document_text", text=query
            )
        except Exception as exc:
            logger.warning("Analysing a query failed: %s", type(exc).__name__)
            reply = {}
        by_position: dict[int, str] = {}
        for token in reply.get("tokens") or []:
            start, end = int(token["start_offset"]), int(token["end_offset"])
            by_position.setdefault(int(token["position"]), query[start:end])
        words = list(dict.fromkeys(by_position.values()))
        self._analysed[(index, query)] = words
        return words

    def _check_words(
        self, decision: IndexedDecision, pending: list[tuple[Search, Probe]]
    ) -> None:
        """Fill ``words``, ``present`` and ``needed`` of the probes in
        ``pending`` (searches not matching the decision as sent).

        A search asking for most terms needs
        ``case_law.KEYWORD_MINIMUM_SHOULD_MATCH`` of its words; a long
        query opening with an article and act (``case_law.query_anchor``)
        only ``case_law.most_terms`` of them from a decision holding both.
        """
        words_of: dict[int, list[str]] = {}
        looser: dict[int, tuple[str, list[str]]] = {}
        for number, (search, probe) in enumerate(pending):
            words_of[number] = self._words(decision.index, search.query)
            probe.words = words_of[number]
            share = ""
            if search_arguments(search)["require_most_terms"]:
                share = most_terms(search.query)
                anchor = query_anchor(search.query).split()
                strict = case_law.KEYWORD_MINIMUM_SHOULD_MATCH
                if anchor and share != strict:
                    looser[number] = (share, anchor)
                    share = strict
            probe.needed = needed_words(len(probe.words), share)
        distinct = list(
            dict.fromkeys(w for ws in words_of.values() for w in ws)
        )
        if not distinct:
            return
        fields = [name.split("^")[0] for name in SEARCH_FIELDS]
        header = {"index": decision.index}
        replies = self._msearch(
            [
                (
                    word,
                    header,
                    {
                        "size": 1,
                        "_source": False,
                        "query": {
                            "bool": {
                                "must": [
                                    {
                                        "multi_match": {
                                            "query": word,
                                            "fields": fields,
                                        }
                                    }
                                ],
                                "filter": [
                                    {"ids": {"values": [decision.doc_id]}}
                                ],
                            }
                        },
                    },
                )
                for word in distinct
            ]
        )
        held = {
            word for word, item in replies.items() if _score(item) is not None
        }
        for number, (_search, probe) in enumerate(pending):
            probe.present = [word for word in probe.words if word in held]
            share, anchor = looser.get(number, ("", []))
            if anchor and all(word in held for word in anchor):
                probe.needed = needed_words(len(probe.words), share)
