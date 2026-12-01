"""Elasticsearch client shared by the research adapters."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from django.conf import settings

# Research queries are interactive-sized (a few dozen hits, one document), so
# a short timeout with a couple of retries beats the client's defaults.
REQUEST_TIMEOUT_S = 30
MAX_RETRIES = 2


@lru_cache(maxsize=1)
def elasticsearch_client() -> Any:
    """Return the process-wide Elasticsearch client for the case-law cluster.

    Configured from ``ES_HOST_URL`` / ``ES_USERNAME`` / ``ES_PASSWORD`` /
    ``ES_SSL_CERTS`` like the collectors. The client is thread-safe and keeps
    a connection pool, so it is created once per process.

    Returns
    -------
    elasticsearch.Elasticsearch
        The shared client.
    """
    from elasticsearch import Elasticsearch

    return Elasticsearch(
        [str(getattr(settings, "ES_HOST_URL", "") or "")],
        basic_auth=(
            str(getattr(settings, "ES_USERNAME", "") or ""),
            str(getattr(settings, "ES_PASSWORD", "") or ""),
        ),
        verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
        request_timeout=REQUEST_TIMEOUT_S,
        max_retries=MAX_RETRIES,
        retry_on_timeout=True,
    )
