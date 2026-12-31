"""The decisions closest in meaning to one, over the section indexes.

The ``<source>_sections`` indexes hold decisions cut into chunks, each with a
dense ``section_vector`` (``manage.py embed_sections_to_es``,
docs/section-indexes.md). :func:`similar_decisions` runs one ``knn``
sub-search per court level in a single ``msearch``, so a large federal index
cannot crowd the cantonal courts out, keeps each decision's closest chunk and
reads the decision's metadata from its case-law index (one ``mget``).

Only the courts (``COURT_LEVELS``) are searched: the practice levels
(administrative authorities, private tribunals) have no section index, and a
decision whose metadata names one is left out. The legal research does not
search by meaning: measured on its gold decisions, it found no more of them
than the keyword searches (docs/rag-evaluation.md, « What was tried »).
"""

from __future__ import annotations

import logging
import time

from typing import Any, Callable, Sequence

from literev.libs.research.case_law import (
    HIT_SOURCE_FIELDS,
    CaseLawUnavailable,
    describe_error,
    hit_to_case_law,
    interleave_levels,
    msearch_with_retries,
    resolve_sources,
)
from lr_contracts.research import COURT_LEVELS, CaseLawHit
from lr_search import section_index_name
from lr_search.hybrid import DEFAULT_VECTOR_FIELD
from lr_search.indexing import SECTION_INDEX_SUFFIX

logger = logging.getLogger(__name__)

# kNN candidates per shard, for each chunk returned.
CANDIDATES_PER_CHUNK = 5

# The score of each decision's closest chunk, by (source, record_key).
Scores = dict[tuple[str, str], float]


def knn_body(vector: Sequence[float], size: int) -> dict[str, Any]:
    """The body of one ``knn`` sub-search: the ``size`` closest chunks."""
    return {
        "knn": {
            "field": DEFAULT_VECTOR_FIELD,
            "query_vector": list(vector),
            "k": size,
            "num_candidates": size * CANDIDATES_PER_CHUNK,
        },
        "size": size,
        "_source": ["record_key", "source"],
    }


def chunk_source(hit: dict[str, Any]) -> str:
    """The source key of a chunk hit.

    Its ``source`` field, else its index name without the ``_sections``
    suffix (and without the version suffix of an index behind an alias,
    ``chambre_penale_sections-20261204…``).
    """
    document = hit.get("_source") or {}
    source = document.get("source")
    if isinstance(source, str) and source.strip():
        return source.strip()
    index = str(hit.get("_index") or "")
    for name in (index, index.rpartition("-")[0]):
        if name.endswith(SECTION_INDEX_SUFFIX):
            return name[: -len(SECTION_INDEX_SUFFIX)]
    return ""


def closest_chunks(hits: list[dict[str, Any]], allowed: set[str]) -> Scores:
    """The decisions of ``hits`` (chunks, best first) and their best score."""
    found: Scores = {}
    for hit in hits:
        source = chunk_source(hit)
        record_key = str(
            (hit.get("_source") or {}).get("record_key") or ""
        ).strip()
        if source in allowed and record_key:
            found.setdefault(
                (source, record_key), float(hit.get("_score") or 0.0)
            )
    return found


def similar_decisions(
    client: Any,
    vector: Sequence[float],
    *,
    size: int,
    sleep: Callable[[float], None] = time.sleep,
) -> list[CaseLawHit]:
    """The court decisions closest to ``vector``.

    Parameters
    ----------
    client
        An ``elasticsearch.Elasticsearch`` client.
    vector
        An embedding of the engine the section indexes were built with
        (``HYBRID_EMBED_ENGINE``).
    size
        Decisions returned at most, and chunks read per court level.
    sleep
        Sleep function used between retries, injectable for tests.

    Returns
    -------
    list[CaseLawHit]
        The court levels interleaved by rank, each hit with the score of its
        closest chunk; sources without a section index are skipped.

    Raises
    ------
    CaseLawUnavailable
        When Elasticsearch cannot be reached or every sub-search failed.
    """
    sources = [s for s in resolve_sources(None) if s.level in COURT_LEVELS]
    indexes = {
        level: [
            section_index_name(source.key)
            for source in sources
            if source.level == level
        ]
        for level in COURT_LEVELS
    }
    plan: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
        (
            level,
            {
                "index": ",".join(names),
                "ignore_unavailable": True,
                "allow_no_indices": True,
            },
            knn_body(vector, size),
        )
        for level, names in indexes.items()
        if names
    ]
    if not plan:
        return []
    responses = msearch_with_retries(client, plan, sleep=sleep)
    allowed = {source.key for source in sources}
    scores: Scores = {}
    failed = 0
    for level, response in responses.items():
        if response.get("error"):
            failed += 1
            logger.warning(
                "Similar-decision search of the %s courts failed (%s).",
                level,
                describe_error(response["error"]),
            )
            continue
        if int((response.get("_shards") or {}).get("failed") or 0) > 0:
            logger.warning(
                "Similar-decision search of the %s courts was partial "
                "(failed shards).",
                level,
            )
        hits = (response.get("hits") or {}).get("hits") or []
        scores.update(closest_chunks(hits, allowed))
    if failed == len(responses):
        raise CaseLawUnavailable("Every similar-decision search failed.")
    by_level: dict[str, list[CaseLawHit]] = {}
    for (source, record_key), document in _documents(client, scores).items():
        found = hit_to_case_law(
            {
                "_index": source,
                "_id": record_key,
                "_score": scores[(source, record_key)],
                "_source": document,
            }
        )
        if found is not None and found.level in COURT_LEVELS:
            by_level.setdefault(found.level, []).append(found)
    for level_hits in by_level.values():
        level_hits.sort(key=lambda hit: -hit.score)
    return interleave_levels(by_level, size)


def _documents(
    client: Any, scores: Scores
) -> dict[tuple[str, str], dict[str, Any]]:
    """The case-law metadata of the decisions found.

    Importers index a decision under its ``record_key`` as ``_id``; a
    decision missing from its case-law index is left out (and counted in the
    log).

    Raises
    ------
    CaseLawUnavailable
        When Elasticsearch cannot be reached.
    """
    if not scores:
        return {}
    from elasticsearch import ApiError, TransportError

    keys = sorted(scores)
    try:
        response = client.mget(
            docs=[
                {"_index": source, "_id": key, "_source": HIT_SOURCE_FIELDS}
                for source, key in keys
            ]
        )
    except (ApiError, TransportError) as exc:
        raise CaseLawUnavailable(describe_error(exc)) from exc
    documents = {
        key: document["_source"]
        for key, document in zip(keys, response.get("docs") or [])
        if document.get("found") and isinstance(document.get("_source"), dict)
    }
    if len(documents) < len(keys):
        logger.info(
            "Similar-decision search: %d of %d decisions are not in their "
            "case-law index.",
            len(keys) - len(documents),
            len(keys),
        )
    return documents
