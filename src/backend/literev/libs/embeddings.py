"""Text embeddings for the Elasticsearch section indexes and their queries.

Two engines: OpenAI ``text-embedding-3-large`` (3072-dim) and Hactar's Ollama
gateway (``HACTAR_EMBED_MODEL``, ``mxbai-embed-large`` by default, ~1024-dim).
The two vector spaces differ, so an index and its queries must be embedded with
the same engine (``HYBRID_EMBED_ENGINE``).
"""

from __future__ import annotations

from typing import cast

import requests

from django.conf import settings

from literev.libs.openai_client import openai_client

EMBEDDING_MODEL = "text-embedding-3-large"

# Timeout for Hactar embedding requests (large batches can be slow).
HACTAR_EMBED_TIMEOUT_S = 120


def hactar_embed(
    texts: list[str], *, timeout: float = HACTAR_EMBED_TIMEOUT_S
) -> list[list[float]]:
    """Embed ``texts`` through Hactar's Ollama gateway.

    POSTs to ``{HACTAR_BASE_URL}/ollama/api/embed`` with the
    ``HACTAR_EMBED_MODEL``.

    Parameters
    ----------
    texts
        The texts, in order.
    timeout
        Longest wait for the request, in seconds.

    Returns
    -------
    list[list[float]]
        One vector per text, in order.

    Raises
    ------
    ValueError
        When the response holds no ``embeddings``.
    """
    base_url = str(settings.HACTAR_BASE_URL).rstrip("/")
    response = requests.post(
        f"{base_url}/ollama/api/embed",
        headers={
            "Authorization": f"Bearer {settings.HACTAR_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": settings.HACTAR_EMBED_MODEL,
            "input": texts,
        },
        verify=settings.HACTAR_VERIFY_SSL,  # nosec B501 - self-signed Hactar
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    embeddings = payload.get("embeddings")
    if embeddings is None:
        raise ValueError(f"Unexpected Hactar embed response: {payload!r}")
    return cast("list[list[float]]", embeddings)


def embed_texts(
    texts: list[str],
    engine: str,
    *,
    timeout: float | None = None,
    model: str = EMBEDDING_MODEL,
) -> list[list[float]]:
    """Embed ``texts`` with the requested engine.

    Parameters
    ----------
    texts
        The texts, in order.
    engine
        ``"hactar"``, or anything else for OpenAI.
    timeout
        Longest wait for each request, in seconds; ``None`` keeps the
        engine's default (``HACTAR_EMBED_TIMEOUT_S``, or the OpenAI
        client's own).
    model
        The OpenAI model; Hactar's is ``HACTAR_EMBED_MODEL``.

    Returns
    -------
    list[list[float]]
        One vector per text, in order; empty for no text.
    """
    if not texts:
        return []
    if engine == "hactar":
        if timeout is None:
            return hactar_embed(texts)
        return hactar_embed(texts, timeout=timeout)
    client = (
        openai_client
        if timeout is None
        else openai_client.with_options(timeout=timeout)
    )
    response = client.embeddings.create(model=model, input=texts)
    return [record.embedding for record in response.data]
