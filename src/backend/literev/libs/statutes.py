"""Django adapters for the federal statute index (``lr_fedlex``).

The framework-free work (Fedlex download, parsing, documents, lookups) lives
in ``libs/lr-fedlex``; this module wires it to the app's Elasticsearch
settings for the statute API, the ``import_fedlex`` and ``fedlex_status``
commands and the legal research engine (``get_statute_store`` is the app's
``StatutePort``).

``settings.FEDLEX_INDEX`` is an alias. The documents live in versioned
indexes (``fedlex_articles-20261201153000``): an incremental import writes
into the index behind the alias, a full rebuild fills a new index and swaps
the alias atomically when every act imported, so readers never see a
half-built index. An index created before aliases were used (a concrete
index named like the alias) is replaced by the first full rebuild.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import functools

from typing import Any

from django.conf import settings
from elasticsearch.helpers import bulk

from lr_contracts import StatuteArticle
from lr_fedlex import (
    MAPPING_VERSION,
    ActImport,
    ElasticsearchStatuteStore,
    article_doc_id,
    index_mapping,
    iter_bulk_actions,
    mapping_version,
    stale_delete_refusal,
    stale_documents_query,
)

__all__ = [
    "IndexWrite",
    "StatuteIndexState",
    "create_versioned_index",
    "elasticsearch_client",
    "get_statute_store",
    "index_act_import",
    "index_state",
    "statute_payload",
    "swap_alias",
]


@functools.lru_cache(maxsize=4)
def _client(host: str, username: str, password: str, verify: bool) -> Any:
    from elasticsearch import Elasticsearch

    return Elasticsearch(
        [host], basic_auth=(username, password), verify_certs=verify
    )


def elasticsearch_client() -> Any:
    """Elasticsearch client for the app's cluster (``ES_*`` settings).

    One client (and connection pool) is kept per configuration.
    """
    return _client(
        str(getattr(settings, "ES_HOST_URL", "") or ""),
        str(getattr(settings, "ES_USERNAME", "") or ""),
        str(getattr(settings, "ES_PASSWORD", "") or ""),
        bool(getattr(settings, "ES_SSL_CERTS", False)),
    )


def get_statute_store(client: Any | None = None) -> ElasticsearchStatuteStore:
    """``StatutePort`` over the configured statute index (alias).

    ``client`` defaults to :func:`elasticsearch_client`; the research runner
    passes the client it shares with the case-law search.
    """
    return ElasticsearchStatuteStore(
        client if client is not None else elasticsearch_client(),
        index=settings.FEDLEX_INDEX,
    )


def statute_payload(article: StatuteArticle) -> dict[str, Any]:
    """JSON payload of a statute article (``StatuteArticle`` fields).

    ``paragraphs[].letters`` is a list of ``[label, text]`` pairs and
    ``section_path`` a list of titles, outermost first.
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
    payload["section_path"] = list(article.section_path)
    return payload


def _body(response: Any) -> dict[str, Any]:
    body = getattr(response, "body", response)
    return body if isinstance(body, dict) else {}


@dataclasses.dataclass(frozen=True)
class StatuteIndexState:
    """What ``alias`` currently is in the cluster.

    ``indices`` are the indexes behind the alias; ``legacy`` is set when
    ``alias`` is itself a concrete index (built before aliases were used).
    """

    alias: str
    indices: tuple[str, ...]
    legacy: bool

    @property
    def exists(self) -> bool:
        return bool(self.indices)


def index_state(client: Any, alias: str) -> StatuteIndexState:
    """Resolve ``alias`` to the index(es) holding the documents."""
    if client.indices.exists_alias(name=alias):
        names = tuple(sorted(_body(client.indices.get_alias(name=alias))))
        return StatuteIndexState(alias=alias, indices=names, legacy=False)
    if client.indices.exists(index=alias):
        return StatuteIndexState(alias=alias, indices=(alias,), legacy=True)
    return StatuteIndexState(alias=alias, indices=(), legacy=False)


def index_mapping_version(client: Any, index: str) -> int:
    """``lr_fedlex`` mapping version of ``index`` (0 for older indexes)."""
    mappings = _body(client.indices.get_mapping(index=index))
    entry = mappings.get(index, {})
    return mapping_version(entry.get("mappings", {}))


def create_versioned_index(client: Any, alias: str) -> str:
    """Create an empty index for ``alias`` with the current mapping."""
    name = f"{alias}-{dt.datetime.now(dt.UTC):%Y%m%d%H%M%S%f}"
    mapping = index_mapping()
    client.indices.create(
        index=name,
        settings=mapping["settings"],
        mappings=mapping["mappings"],
    )
    return name


def swap_alias(client: Any, state: StatuteIndexState, new_index: str) -> None:
    """Point ``state.alias`` at ``new_index`` atomically, drop the old ones.

    A legacy concrete index named like the alias is removed in the same
    atomic step, so the name never stops resolving.
    """
    actions: list[dict[str, Any]] = []
    if state.legacy:
        actions.append({"remove_index": {"index": state.alias}})
    else:
        actions.extend(
            {"remove": {"index": old, "alias": state.alias}}
            for old in state.indices
        )
    actions.append({"add": {"index": new_index, "alias": state.alias}})
    client.indices.update_aliases(actions=actions)
    if not state.legacy:
        for old in state.indices:
            if old != new_index:
                client.indices.delete(index=old)


@dataclasses.dataclass(frozen=True)
class IndexWrite:
    """Outcome of writing one act/language import."""

    indexed: int = 0
    deleted: int = 0
    errors: tuple[Any, ...] = ()
    refused: str = ""


def _indexed(client: Any, index: str, sr: str, lang: str) -> tuple[int, str]:
    """Count and newest version of an act's documents in ``lang``."""
    response = _body(
        client.search(
            index=index,
            size=1,
            query=stale_documents_query(sr, lang, ()),
            sort=[{"version_date": {"order": "desc"}}],
            source=["version_date"],
            track_total_hits=True,
        )
    )
    hits = response.get("hits", {})
    total = hits.get("total", {})
    count = int(total.get("value", 0)) if isinstance(total, dict) else 0
    newest = ""
    for hit in hits.get("hits", []):
        newest = str(hit.get("_source", {}).get("version_date") or "")
    return count, newest


def index_act_import(
    client: Any, index: str, result: ActImport, *, fresh: bool = False
) -> IndexWrite:
    """Write one act/language import to ``index``.

    On an index that already holds the act (``fresh=False``) the import is
    refused when Fedlex returned an older version than the indexed one, and
    the stale articles are not deleted when they are more than a few
    percent of the act (see :func:`lr_fedlex.stale_delete_refusal`).
    Otherwise documents are upserted by their stable id and the act's
    documents in that language that are no longer part of the current
    version are deleted (only when every document was written, so a partial
    failure never removes the previous text).
    """
    keep = [
        article_doc_id(doc["sr"], doc["lang"], doc["article"])
        for doc in result.documents
    ]
    stale_query = stale_documents_query(result.act.sr, result.lang, keep)
    if not fresh:
        count, newest = _indexed(client, index, result.act.sr, result.lang)
        stale = int(
            _body(client.count(index=index, query=stale_query)).get("count", 0)
        )
        refusal = stale_delete_refusal(
            indexed=count,
            stale=stale,
            indexed_version=newest,
            new_version=result.version_date,
        )
        if refusal:
            return IndexWrite(refused=refusal)
    indexed, errors = bulk(
        client,
        iter_bulk_actions(index, result.documents),
        chunk_size=500,
        raise_on_error=False,
        max_retries=3,
        request_timeout=120,
    )
    error_list = tuple(errors) if isinstance(errors, list) else ()
    deleted = 0
    if not error_list and not fresh:
        response = client.delete_by_query(
            index=index,
            query=stale_query,
            conflicts="proceed",
            refresh=True,
        )
        deleted = int(_body(response).get("deleted", 0))
    return IndexWrite(indexed=int(indexed), deleted=deleted, errors=error_list)


def check_mapping(client: Any, index: str) -> str:
    """Why ``index`` cannot receive documents of the current mapping."""
    version = index_mapping_version(client, index)
    if version != MAPPING_VERSION:
        return (
            f"index '{index}' has mapping version {version}, the code "
            f"expects {MAPPING_VERSION}; rebuild it with "
            "`manage.py import_fedlex --recreate`"
        )
    return ""
