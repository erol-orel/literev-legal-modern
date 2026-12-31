"""Similar-decision search over the section indexes (the research dense leg).

``ElasticsearchSimilarCaseLaw`` implements
``lr_contracts.research.SimilarCaseLawPort`` for the research engine
(docs/legal-research.md, « Case-law searches »). The ``<source>_sections``
indexes hold decisions cut into chunks, each with a dense ``section_vector``
(``manage.py embed_sections_to_es``, docs/hybrid-retrieval.md). For a batch of
texts it:

1. counts the chunks of the selected sources' ``<source>_sections`` indexes
   (missing ones are skipped, an alias works) and stops there when there are
   none, so nothing is embedded for sources without a section index;
2. embeds every text in one request with ``HYBRID_EMBED_ENGINE``, the engine
   the indexes were built with;
3. runs one ``knn`` sub-search per text and court level in a single
   ``msearch``, so a large federal index cannot crowd the cantonal courts
   out (as in the keyword search);
4. keeps each decision's closest chunks, best first, as its passages, and
   reads its metadata from its case-law index (one ``mget``), so a hit has
   the shape of a keyword hit.

Only the courts (``COURT_LEVELS``) are searched: the practice levels
(administrative authorities, private tribunals) have no section index, and a
decision whose metadata names one is left out.

Elasticsearch's basic licence has no ``rrf`` retriever: the engine fuses these
hits with the keyword searches' itself, by rank (``lr_research.case_law``).
Errors raise (:class:`CaseLawUnavailable`, :class:`SimilarSearchUnavailable`)
with fixed messages; the engine logs them and carries on without the dense
leg. Logs carry counts, levels and error types, never a text.
"""

from __future__ import annotations

import dataclasses
import logging
import time

from typing import Any, Callable, Sequence

from django.conf import settings

from literev.libs.embeddings import embed_texts
from literev.libs.research.case_law import (
    HIT_SOURCE_FIELDS,
    KNOWN_LANGUAGES,
    PASSAGES_PER_HIT,
    CaseLawUnavailable,
    describe_error,
    hit_to_case_law,
    interleave_levels,
    msearch_with_retries,
    normalize_languages,
    resolve_sources,
)
from lr_contracts.research import COURT_LEVELS, CaseLawHit
from lr_legal import DEFAULT_CHUNK_CHARS
from lr_search import section_index_name
from lr_search.hybrid import DEFAULT_VECTOR_FIELD
from lr_search.indexing import SECTION_INDEX_SUFFIX

logger = logging.getLogger(__name__)

# What a chunk hit returns; the vector itself is never read back.
CHUNK_FIELDS: list[str] = ["record_key", "source", "text"]
# Longest wait for the embedding request, in seconds.
EMBED_TIMEOUT_S = 20.0
# A passage is one chunk, at most as long as the chunks embed_sections_to_es
# cuts from a decision (those of the Geneva chambers, built by an earlier
# pipeline, can be longer).
PASSAGE_CHARS = DEFAULT_CHUNK_CHARS
MAX_SIZE = 100
# Elasticsearch's ceiling on ``k`` and ``num_candidates``.
MAX_KNN_CANDIDATES = 10_000

Embedder = Callable[[list[str]], list[list[float]]]
# One decision's best chunk score and passages, by (source, record_key).
Chunks = dict[tuple[str, str], tuple[float, list[str]]]


class SimilarSearchUnavailable(RuntimeError):
    """The texts of a similar-decision search could not be embedded."""


def embed_queries(texts: list[str]) -> list[list[float]]:
    """Embed ``texts`` for the section indexes, within ``EMBED_TIMEOUT_S``."""
    # The engine the section indexes were built with: vectors of two engines
    # do not compare.
    engine = str(getattr(settings, "HYBRID_EMBED_ENGINE", "openai"))
    return embed_texts(texts, engine, timeout=EMBED_TIMEOUT_S)


def knn_body(
    vector: Sequence[float], *, k: int, num_candidates: int
) -> dict[str, Any]:
    """The body of one ``knn`` sub-search over section chunks.

    Parameters
    ----------
    vector
        The query embedding.
    k
        Chunks returned (clamped to Elasticsearch's limits).
    num_candidates
        Candidates per shard, at least ``k``.

    Returns
    -------
    dict
        The search body, returning :data:`CHUNK_FIELDS` of the ``k``
        closest chunks.
    """
    k = max(1, min(int(k), MAX_KNN_CANDIDATES))
    return {
        "knn": {
            "field": DEFAULT_VECTOR_FIELD,
            "query_vector": list(vector),
            "k": k,
            "num_candidates": max(
                k, min(int(num_candidates), MAX_KNN_CANDIDATES)
            ),
        },
        "size": k,
        "_source": CHUNK_FIELDS,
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


def decision_chunks(
    hits: list[dict[str, Any]], *, allowed: set[str], size: int
) -> Chunks:
    """Group one sub-search's chunk hits by decision, best first.

    Parameters
    ----------
    hits
        The chunk hits, best first.
    allowed
        Source keys the search was asked for.
    size
        Decisions kept.

    Returns
    -------
    dict
        Up to ``size`` decisions in order of their best chunk: its score
        and up to ``PASSAGES_PER_HIT`` distinct chunk texts, best first.
    """
    found: Chunks = {}
    for hit in hits:
        document = hit.get("_source") or {}
        source = chunk_source(hit)
        record_key = str(document.get("record_key") or "").strip()
        if source not in allowed or not record_key:
            continue
        text = " ".join(str(document.get("text") or "").split())
        text = text[:PASSAGE_CHARS]
        known = found.get((source, record_key))
        if known is None:
            if len(found) >= size:
                continue
            score = float(hit.get("_score") or 0.0)
            found[(source, record_key)] = (score, [text] if text else [])
        elif (
            text
            and text not in known[1]
            and len(known[1]) < (PASSAGES_PER_HIT)
        ):
            known[1].append(text)
    return found


def _tagged_elsewhere(hit: CaseLawHit, languages: list[str]) -> bool:
    """Whether ``hit`` is tagged with a known language not asked for."""
    tagged = (hit.language or "").lower()
    return (
        bool(languages)
        and tagged in KNOWN_LANGUAGES
        and (tagged not in languages)
    )


class ElasticsearchSimilarCaseLaw:
    """``SimilarCaseLawPort`` over the ``<source>_sections`` indexes.

    Safe to call from several threads: it only uses the Elasticsearch client
    (thread-safe) and the embedder.

    Parameters
    ----------
    client
        An ``elasticsearch.Elasticsearch`` client (or a compatible fake).
    embed
        Embeds a list of texts in one request, in the section indexes'
        vector space; injectable for tests.
    k
        Chunks returned per text and court level.
    num_candidates
        kNN candidates per shard.
    default_sources
        Source keys searched when a call passes ``sources=None``; ``None``
        means every registered source.
    sleep
        Sleep function used between retries, injectable for tests.
    """

    def __init__(
        self,
        client: Any,
        *,
        embed: Embedder = embed_queries,
        k: int = 50,
        num_candidates: int = 200,
        default_sources: Sequence[str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._embed = embed
        self._k = k
        self._num_candidates = num_candidates
        self._default_sources = (
            tuple(default_sources) if default_sources is not None else None
        )
        self._sleep = sleep

    def similar(
        self,
        texts: Sequence[str],
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
    ) -> list[list[CaseLawHit]]:
        """Return, for each text, the decisions closest to it in meaning.

        Parameters
        ----------
        texts
            Natural-language texts, embedded together.
        languages
            Decisions tagged with another of ``KNOWN_LANGUAGES`` are
            dropped; untagged ones are kept. Empty keeps every decision.
        sources
            Source keys to search (``None``: the default sources); those
            without a section index are skipped.
        size
            Decisions per text, the court levels interleaved by rank.

        Returns
        -------
        list[list[CaseLawHit]]
            One list per text, in order (empty for an empty text), each hit
            with its closest chunks as ``passages`` and the cosine score of
            the best one as ``score``.

        Raises
        ------
        CaseLawUnavailable
            When Elasticsearch cannot be reached or every sub-search failed.
        SimilarSearchUnavailable
            When the texts could not be embedded.
        """
        cleaned = [" ".join(str(text or "").split()) for text in texts]
        answers: list[list[CaseLawHit]] = [[] for _ in cleaned]
        size = max(1, min(int(size), MAX_SIZE))
        # Courts only: practice (administrative authorities, private
        # tribunals) has no section index and comes after the courts.
        selected = [
            source
            for source in resolve_sources(
                sources if sources is not None else self._default_sources
            )
            if source.level in COURT_LEVELS
        ]
        indexes = {
            level: [
                section_index_name(source.key)
                for source in selected
                if source.level == level
            ]
            for level in COURT_LEVELS
        }
        indexes = {level: names for level, names in indexes.items() if names}
        asked = [index for index, text in enumerate(cleaned) if text]
        if not asked or not indexes:
            return answers
        if not self._has_chunks(
            [n for names in indexes.values() for n in names]
        ):
            return answers
        vectors = self._vectors([cleaned[index] for index in asked])
        plan: list[tuple[tuple[int, str], dict[str, Any], dict[str, Any]]] = [
            (
                (index, level),
                {
                    "index": ",".join(names),
                    "ignore_unavailable": True,
                    "allow_no_indices": True,
                },
                knn_body(
                    vector, k=self._k, num_candidates=self._num_candidates
                ),
            )
            for index, vector in zip(asked, vectors, strict=True)
            for level, names in indexes.items()
        ]
        chunks = self._chunks(
            msearch_with_retries(self._client, plan, sleep=self._sleep),
            allowed={source.key for source in selected},
            size=size,
        )
        documents = self._documents(
            {key for found in chunks.values() for key in found}
        )
        wanted = normalize_languages(languages)
        groups: dict[int, dict[str, list[CaseLawHit]]] = {}
        for (index, _level), found in chunks.items():
            for (source, record_key), (score, passages) in found.items():
                document = documents.get((source, record_key))
                if document is None:
                    continue
                hit = hit_to_case_law(
                    {
                        "_index": source,
                        "_id": record_key,
                        "_score": score,
                        "_source": document,
                    }
                )
                if (
                    hit is None
                    or hit.level not in COURT_LEVELS
                    or _tagged_elsewhere(hit, wanted)
                ):
                    continue
                groups.setdefault(index, {}).setdefault(hit.level, []).append(
                    dataclasses.replace(hit, passages=tuple(passages))
                )
        for index, by_level in groups.items():
            for hits in by_level.values():
                hits.sort(key=lambda hit: -hit.score)
            answers[index] = interleave_levels(by_level, size)
        logger.info(
            "Similar-decision search: %d texts over %d court levels, %d "
            "decisions found.",
            len(asked),
            len(indexes),
            len(documents),
        )
        return answers

    def _has_chunks(self, indexes: list[str]) -> bool:
        """Whether any of ``indexes`` exists and holds chunks.

        Raises
        ------
        CaseLawUnavailable
            When Elasticsearch cannot be reached.
        """
        from elasticsearch import ApiError, TransportError

        try:
            response = self._client.count(
                index=",".join(indexes),
                ignore_unavailable=True,
                allow_no_indices=True,
            )
        except (ApiError, TransportError) as exc:
            raise CaseLawUnavailable(describe_error(exc)) from exc
        if int(response.get("count") or 0) > 0:
            return True
        logger.info(
            "No section index among the %d searched: no similar-decision "
            "search.",
            len(indexes),
        )
        return False

    def _vectors(self, texts: list[str]) -> list[list[float]]:
        """Embed ``texts`` in one request.

        Raises
        ------
        SimilarSearchUnavailable
            When the request fails or does not answer every text.
        """
        started = time.monotonic()
        try:
            vectors = self._embed(texts)
        except Exception as exc:
            logger.warning(
                "Embedding %d similar-decision texts failed (%s).",
                len(texts),
                type(exc).__name__,
            )
            raise SimilarSearchUnavailable(
                "The similar-decision texts could not be embedded."
            ) from exc
        if len(vectors) != len(texts) or not all(vectors):
            raise SimilarSearchUnavailable(
                "The embedding model did not answer every text."
            )
        logger.info(
            "Embedded %d similar-decision texts in %.2f s.",
            len(texts),
            time.monotonic() - started,
        )
        return vectors

    def _chunks(
        self,
        responses: dict[tuple[int, str], dict[str, Any]],
        *,
        allowed: set[str],
        size: int,
    ) -> dict[tuple[int, str], Chunks]:
        """The decisions of each sub-search; failures are logged per level.

        Raises
        ------
        CaseLawUnavailable
            When every sub-search failed.
        """
        found: dict[tuple[int, str], Chunks] = {}
        errors: dict[str, str] = {}
        partial: set[str] = set()
        for (index, level), item in responses.items():
            if item.get("error"):
                errors.setdefault(level, describe_error(item["error"]))
                continue
            shards = item.get("_shards") or {}
            if int(shards.get("failed") or 0) > 0:
                partial.add(level)
            hits = (item.get("hits") or {}).get("hits") or []
            found[(index, level)] = decision_chunks(
                hits, allowed=allowed, size=size
            )
        for level, error in errors.items():
            logger.warning(
                "Similar-decision search of the %s courts failed (%s).",
                level,
                error,
            )
        for level in sorted(partial):
            logger.warning(
                "Similar-decision search of the %s courts was partial "
                "(failed shards).",
                level,
            )
        if responses and not found:
            raise CaseLawUnavailable("Every similar-decision search failed.")
        return found

    def _documents(
        self, keys: set[tuple[str, str]]
    ) -> dict[tuple[str, str], dict[str, Any]]:
        """The case-law metadata of the decisions ``keys`` name.

        Importers index a decision under its ``record_key`` as ``_id``; a
        decision missing from its case-law index is left out (and counted
        in the log).

        Raises
        ------
        CaseLawUnavailable
            When Elasticsearch cannot be reached.
        """
        if not keys:
            return {}
        from elasticsearch import ApiError, TransportError

        ordered = sorted(keys)
        try:
            response = self._client.mget(
                docs=[
                    {
                        "_index": source,
                        "_id": key,
                        "_source": HIT_SOURCE_FIELDS,
                    }
                    for source, key in ordered
                ]
            )
        except (ApiError, TransportError) as exc:
            raise CaseLawUnavailable(describe_error(exc)) from exc
        documents: dict[tuple[str, str], dict[str, Any]] = {}
        for key, document in zip(ordered, response.get("docs") or []):
            source = document.get("_source")
            if document.get("found") and isinstance(source, dict):
                documents[key] = source
        missing = len(ordered) - len(documents)
        if missing:
            logger.info(
                "Similar-decision search: %d of %d decisions are not in "
                "their case-law index.",
                missing,
                len(ordered),
            )
        return documents


def build_similar_port(
    client: Any, *, enabled: bool | None = None
) -> ElasticsearchSimilarCaseLaw | None:
    """The dense leg's port for a research, or ``None`` when it is off.

    Parameters
    ----------
    client
        The Elasticsearch client of the case-law cluster.
    enabled
        Overrides ``RESEARCH_DENSE_ENABLED`` when not ``None`` (the replay
        script's ``--dense``).

    Returns
    -------
    ElasticsearchSimilarCaseLaw or None
        ``None`` when the dense leg is off, or when ``USE_HACTAR_LLM`` keeps
        the research on Hactar while ``HYBRID_EMBED_ENGINE`` would send the
        texts (the issues, the facts, the question) to OpenAI.
    """
    on = (
        bool(getattr(settings, "RESEARCH_DENSE_ENABLED", False))
        if enabled is None
        else enabled
    )
    if not on:
        return None
    engine = str(getattr(settings, "HYBRID_EMBED_ENGINE", "openai"))
    if getattr(settings, "USE_HACTAR_LLM", False) and engine != "hactar":
        logger.warning(
            "The research runs on Hactar and HYBRID_EMBED_ENGINE is %s: the "
            "similar-decision search is off, so the question stays off it.",
            engine,
        )
        return None
    return ElasticsearchSimilarCaseLaw(
        client,
        k=int(getattr(settings, "RESEARCH_DENSE_K", 50)),
        num_candidates=int(
            getattr(settings, "RESEARCH_DENSE_NUM_CANDIDATES", 200)
        ),
    )
