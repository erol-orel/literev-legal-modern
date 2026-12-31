"""The passages of a decision closest in meaning to a question.

For the generic project RAG and the theme titles, which read decisions without
a section index: the decision's passages are embedded when asked, and the
vectors kept in files.
"""

from __future__ import annotations

from hashlib import sha256

import numpy as np

from django.conf import settings

from literev.libs.embeddings import EMBEDDING_MODEL, embed_texts
from literev.libs.file_cache import FileCache


def _vectors(texts: list[str], cache: FileCache, model: str) -> np.ndarray:
    """One row per text, from ``cache`` when it has them."""
    key = sha256("".join(texts).encode()).hexdigest()
    cached = cache.load(key)
    # The key does not say how the text was cut.
    if cached is not None and len(cached) == len(texts):
        return np.asarray(cached, dtype=np.float32)
    engine = "hactar" if settings.USE_HACTAR_LLM else "openai"
    vectors = np.array(
        embed_texts(texts, engine, model=model), dtype=np.float32
    )
    cache.save(key, vectors)
    return vectors


def closest_passages(
    query: str,
    passages: list[str],
    *,
    count: int,
    cache: FileCache,
    model: str = EMBEDDING_MODEL,
) -> list[str]:
    """Return the ``count`` passages closest to ``query``, the closest first.

    Parameters
    ----------
    query
        The question.
    passages
        The decision's passages.
    count
        How many to return at most.
    cache
        Where the vectors are kept: one cache per embedding model.
    model
        The OpenAI embedding model; Hactar has its own
        (``HACTAR_EMBED_MODEL``).

    Returns
    -------
    list[str]
        The passages, by growing distance to the question.
    """
    if not passages:
        return []
    distances = (
        (_vectors(passages, cache, model) - _vectors([query], cache, model))
        ** 2
    ).sum(axis=1)
    nearest = np.argsort(distances, kind="stable")[:count]
    return [passages[index] for index in nearest]
