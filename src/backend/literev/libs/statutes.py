"""Django adapters for the federal statute index (``lr_fedlex``).

The framework-free work (Fedlex download, parsing, documents, lookups) lives
in ``libs/lr-fedlex``; this module wires it to the app's Elasticsearch
settings for the statute API, the ``import_fedlex`` command and the legal
research engine (``get_statute_store`` is the app's ``StatutePort``).
"""

from __future__ import annotations

import dataclasses

from typing import Any

from django.conf import settings
from elasticsearch.helpers import bulk

from lr_contracts import StatuteArticle
from lr_fedlex import (
    ActImport,
    ElasticsearchStatuteStore,
    index_mapping,
    iter_bulk_actions,
    stale_documents_query,
)

__all__ = [
    "elasticsearch_client",
    "ensure_statute_index",
    "get_statute_store",
    "index_act_import",
    "statute_payload",
]


def elasticsearch_client() -> Any:
    """Elasticsearch client for the app's cluster (``ES_*`` settings)."""
    from elasticsearch import Elasticsearch

    return Elasticsearch(
        [getattr(settings, "ES_HOST_URL", "")],
        basic_auth=(
            getattr(settings, "ES_USERNAME", ""),
            getattr(settings, "ES_PASSWORD", ""),
        ),
        verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
    )


def get_statute_store() -> ElasticsearchStatuteStore:
    """``StatutePort`` over the configured statute index."""
    return ElasticsearchStatuteStore(
        elasticsearch_client(), index=settings.FEDLEX_INDEX
    )


def statute_payload(article: StatuteArticle) -> dict[str, Any]:
    """JSON payload of a statute article (``StatuteArticle`` fields).

    ``paragraphs[].letters`` is a list of ``[label, text]`` pairs.
    """
    payload = dataclasses.asdict(article)
    payload["paragraphs"] = [
        {
            "number": paragraph.number,
            "text": paragraph.text,
            "letters": [list(letter) for letter in paragraph.letters],
        }
        for paragraph in article.paragraphs
    ]
    return payload


def ensure_statute_index(client: Any, index: str, *, recreate: bool) -> bool:
    """Create ``index`` with the statute mapping if needed.

    Returns ``True`` when the index was (re)created. ``recreate`` drops an
    existing index first.
    """
    exists = bool(client.indices.exists(index=index))
    if exists and recreate:
        client.indices.delete(index=index)
        exists = False
    if exists:
        return False
    mapping = index_mapping()
    client.indices.create(
        index=index,
        settings=mapping["settings"],
        mappings=mapping["mappings"],
    )
    return True


def index_act_import(
    client: Any, index: str, result: ActImport
) -> tuple[int, int, list[Any]]:
    """Write one act/language import to ``index``.

    Documents are upserted by their stable id; then the act's documents in
    that language that are no longer part of the current version are
    deleted (only when every document was written, so a partial failure
    never removes the previous text). Returns ``(indexed, deleted, errors)``.
    """
    indexed, errors = bulk(
        client,
        iter_bulk_actions(index, result.documents),
        chunk_size=500,
        raise_on_error=False,
        max_retries=3,
        request_timeout=120,
    )
    error_list = list(errors) if isinstance(errors, list) else []
    deleted = 0
    if not error_list:
        response = client.delete_by_query(
            index=index,
            query=stale_documents_query(
                result.act.sr, result.lang, result.doc_ids
            ),
            conflicts="proceed",
            refresh=True,
        )
        body = getattr(response, "body", response)
        deleted = int(body.get("deleted", 0)) if isinstance(body, dict) else 0
    return int(indexed), deleted, error_list
