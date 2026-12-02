from __future__ import annotations

from typing import Any

from django.conf import settings

from lr_contracts import (
    ElasticsearchConnectionConfig,
    SearchDocumentMetadata,
)
from lr_search import ElasticSearchCollector as BaseElasticSearchCollector

MetaData = SearchDocumentMetadata


def _get_setting_str(name: str) -> str:
    value = getattr(settings, name, "")
    return str(value or "")


def connection_config() -> ElasticsearchConnectionConfig:
    """The app's Elasticsearch connection settings (``ES_*``)."""
    return ElasticsearchConnectionConfig(
        host_url=_get_setting_str("ES_HOST_URL"),
        username=_get_setting_str("ES_USERNAME"),
        password=_get_setting_str("ES_PASSWORD"),
        verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
        slices=int(getattr(settings, "ES_SLICES", 1)),
        page_size=int(getattr(settings, "ES_PAGE_SIZE", 1000)),
    )


def search_client() -> Any:
    """A new Elasticsearch client for the app's cluster.

    Create one per batch of requests (for example all the counts of a search
    preview) and pass it to each :class:`ElasticSearchCollector`, instead of
    letting every collector open its own connection pool.
    """
    from elasticsearch import Elasticsearch

    config = connection_config()
    return Elasticsearch(
        [config.host_url],
        basic_auth=(config.username, config.password),
        verify_certs=config.verify_certs,
    )


class ElasticSearchCollector(BaseElasticSearchCollector):
    def __init__(self, index_name: str, client: Any | None = None) -> None:
        super().__init__(
            index_name=index_name,
            connection_config=connection_config(),
            client=client,
        )
