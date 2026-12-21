"""Section-RAG retrieval from Elasticsearch.

For one decision, fetch its most relevant section chunks from the
``<source>_sections`` index with a single dense ``knn`` query, and return them
grouped by section (``{section: [text, ...]}``). The retrieval is dense-only;
the native RRF hybrid retriever is a licensed Elasticsearch feature and 403s
on the free license, so we do not use it.

The index-name and hit-grouping helpers are the pure, unit-tested builders in
:mod:`lr_search`; this module is only the thin Elasticsearch I/O and the query
embedding.
"""

from __future__ import annotations

import logging

from functools import lru_cache
from typing import Any

from django.conf import settings

from literev.libs.embeddings import embed_texts
from lr_search import (
    group_hits_by_section,
    section_index_name,
)

logger = logging.getLogger(__name__)

# The four reasoning sections a decision's chunks carry.
SECTION_NAMES: tuple[str, ...] = (
    "Majeure",
    "Mineure-Faits",
    "Mineure-Subsommation",
    "Conclusion",
)


@lru_cache(maxsize=1)
def _es_client() -> Any:
    """The process-wide Elasticsearch client of the section retrieval: one
    connection pool for every decision of every run (the client is
    thread-safe)."""
    from elasticsearch import Elasticsearch

    return Elasticsearch(
        [getattr(settings, "ES_HOST_URL", "")],
        basic_auth=(
            getattr(settings, "ES_USERNAME", ""),
            getattr(settings, "ES_PASSWORD", ""),
        ),
        verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
    )


def section_index_count(source: str) -> int:
    """Return the number of chunks in ``<source>_sections``.

    Parameters
    ----------
    source
        Source key.

    Returns
    -------
    int
        Document count of the source's section index.

    Raises
    ------
    elasticsearch.NotFoundError
        When the index does not exist.
    """
    return int(_es_client().count(index=section_index_name(source))["count"])


def has_section_index(source: str) -> bool:
    """Whether ``<source>_sections`` exists in Elasticsearch and holds chunks.

    Decides between the section and the generic RAG pipelines
    (``literev.tasks._section_source_for``): a source without a section
    index is answered from each decision's own text.

    Parameters
    ----------
    source
        Source key (``chambre_civile``, ``bundesgericht``...).

    Returns
    -------
    bool
        ``True`` when the index exists and is non-empty. A missing index is
        an expected, quiet ``False``; any other error is logged at WARNING
        and also gives ``False`` (generic pipeline).
    """
    from elasticsearch import NotFoundError

    index = section_index_name(source)
    try:
        return section_index_count(source) > 0
    except NotFoundError:
        logger.debug("No section index %r in Elasticsearch.", index)
        return False
    except Exception:
        logger.warning(
            "Error counting section index %r; treating as unavailable and "
            "using the generic RAG pipeline.",
            index,
            exc_info=True,
        )
        return False


def embed_section_query(question: str) -> list[float]:
    """Embed a query into the section index's vector space.

    Uses ``settings.HYBRID_EMBED_ENGINE`` — the *same* engine the index was
    built with (``embed_sections_to_es``), so the dense leg compares vectors
    from one space. Defaults to OpenAI (``text-embedding-3-large``, 3072-dim),
    matching the Geneva section vectors. The caller embeds the shared question
    once and passes the vector into :func:`get_best_section_chunks_es` for every
    document.

    Parameters
    ----------
    question
        The query.

    Returns
    -------
    list[float]
        Its vector.
    """
    return embed_section_queries([question])[0]


def embed_section_queries(
    texts: list[str], *, timeout: float | None = None
) -> list[list[float]]:
    """Embed several queries into the section index's vector space at once.

    One request to ``settings.HYBRID_EMBED_ENGINE``, the engine the section
    indexes were built with (see :func:`embed_section_query`).

    Parameters
    ----------
    texts
        The queries, in order.
    timeout
        Longest wait for the request, in seconds; ``None`` keeps the
        engine's default.

    Returns
    -------
    list[list[float]]
        One vector per text, in order.
    """
    engine = str(getattr(settings, "HYBRID_EMBED_ENGINE", "openai"))
    return embed_texts(list(texts), engine, timeout=timeout)


def get_best_section_chunks_es(
    record_key: str,
    question: str,
    query_vector: list[float],
    source: str,
) -> dict[str, list[str]]:
    """A decision's most relevant section chunks, retrieved from Elasticsearch.

    One dense ``knn`` query over ``<source>_sections`` on ``query_vector``,
    filtered to this decision (``record_key``), then grouped into per-section
    blocks. Uses plain ``knn`` rather than the RRF hybrid retriever, which
    the free Elasticsearch license does not permit.

    Parameters
    ----------
    record_key
        The decision.
    question
        The question (kept for callers; the query is ``query_vector``).
    query_vector
        The question's embedding (:func:`embed_section_query`).
    source
        Source key, whose ``<source>_sections`` index is searched.

    Returns
    -------
    dict[str, list[str]]
        The chunks of each of :data:`SECTION_NAMES`, best first.
    """
    top_k = int(getattr(settings, "HYBRID_TOP_K_PER_SECTION", 8))
    size = int(getattr(settings, "HYBRID_SEARCH_SIZE", 40))

    # Dense kNN over the section vectors, filtered to this decision. Pure
    # dense because the native RRF *hybrid*
    # retriever is a licensed Elasticsearch feature (403 on the free/basic
    # license), and within a single decision the dense leg already selects the
    # relevant chunks. ``question`` stays in the signature for callers; the
    # query is carried by ``query_vector`` (its embedding).
    body = {
        "knn": {
            "field": "section_vector",
            "query_vector": query_vector,
            "k": size,
            "num_candidates": max(size * 3, 100),
            "filter": [{"term": {"record_key": record_key}}],
        },
        "size": size,
        "_source": ["section", "text"],
    }
    response = _es_client().search(index=section_index_name(source), body=body)
    hits = [
        hit.get("_source", {})
        for hit in response.get("hits", {}).get("hits", [])
    ]
    return group_hits_by_section(hits, SECTION_NAMES, top_k)
