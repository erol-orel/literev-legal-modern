from __future__ import annotations

import datetime
import logging

from typing import Any, Iterator

from elasticsearch import Elasticsearch

from lr_contracts import (
    ElasticsearchConnectionConfig,
    SearchClientProtocol,
    SearchDocumentMetadata,
)
from lr_query import process_search_query_elasticsearch

MetaData = SearchDocumentMetadata


def _text(value: Any) -> str:
    """A field as text; one the decision lacks (``null``) is empty."""
    return "" if value is None else str(value)


class ElasticSearchCollector:
    es: SearchClientProtocol
    connection_config: ElasticsearchConnectionConfig
    index_name: str = ""

    def __init__(
        self,
        index_name: str,
        connection_config: ElasticsearchConnectionConfig,
        client: SearchClientProtocol | None = None,
    ) -> None:
        self.index_name = index_name
        self.connection_config = connection_config
        self.es = client or Elasticsearch(
            [self.connection_config.host_url],
            basic_auth=(
                self.connection_config.username,
                self.connection_config.password,
            ),
            verify_certs=self.connection_config.verify_certs,
        )

    def collect_documents(
        self,
        search: str,
        date_begin: datetime.date,
        date_end: datetime.date,
    ) -> list[MetaData]:
        return [
            document
            for page in self.iter_document_pages(search, date_begin, date_end)
            for document in page
        ]

    def iter_document_pages(
        self,
        search: str,
        date_begin: datetime.date,
        date_end: datetime.date,
        limit: int | None = None,
    ) -> Iterator[list[MetaData]]:
        """The decisions matching ``search`` between the dates, one scroll
        page at a time, so a caller saves each page before the next is
        read instead of holding every decision's text at once.

        Parameters
        ----------
        search
            The Boolean query.
        date_begin, date_end
            The decision date range.
        limit
            Stop once this many hits are read (``None``: all of them).

        Yields
        ------
        list[MetaData]
            The decisions of one page; a hit without text is skipped.
        """
        es_query: dict[str, Any] = process_search_query_elasticsearch(
            search_query=search,
            start_date=date_begin,
            end_date=date_end,
        )
        yield from self._metadata_pages(es_query, limit)

    def iter_all_document_pages(
        self, limit: int | None = None
    ) -> Iterator[list[MetaData]]:
        """Every decision of the index, one scroll page at a time (see
        :meth:`iter_document_pages`)."""
        yield from self._metadata_pages({"query": {"match_all": {}}}, limit)

    def _metadata_pages(
        self, es_query: dict[str, Any], limit: int | None
    ) -> Iterator[list[MetaData]]:
        for hits in self.iter_hit_pages(es_query, limit):
            page: list[MetaData] = []
            for doc in hits:
                metadata = self.extract_document_metadata(doc)
                if metadata:
                    page.append(metadata)
                else:
                    logging.warning(
                        "Document without document_text skipped: %s",
                        doc.get("id"),
                    )
            yield page

    def get_all_documents_from_es_response(
        self,
        es_query: dict[str, Any],
    ) -> list[dict[str, Any]]:
        return [
            document
            for page in self.iter_hit_pages(es_query)
            for document in page
        ]

    def iter_hit_pages(
        self,
        es_query: dict[str, Any],
        limit: int | None = None,
    ) -> Iterator[list[dict[str, Any]]]:
        """The ``_source`` of the hits of ``es_query``, one scroll page at a
        time, at most ``limit`` hits in all (``None``: every hit). The
        scroll is cleared when the pages end or the caller stops reading."""
        keepalive = "15m"
        page_size = int(es_query.get("size", self.connection_config.page_size))
        query = es_query.get("query", {"match_all": {}})
        source_fields = es_query.get(
            "_source",
            [
                "id",
                "collector_name",
                "document_text",
                "procedure_type",
                "decision_type",
                "decision_date",
                "descriptors",
                "summary",
                "standards",
                "result",
                "record_key",
                "document",
                "language",
                "citation",
            ],
        )
        base_body = {
            "query": query,
            "size": page_size,
            "sort": ["_doc"],
            "_source": source_fields,
            "track_scores": True,
        }
        remaining = limit
        num_slices = (
            self.connection_config.slices
            if self.connection_config.slices > 1
            else 1
        )
        for slice_id in range(num_slices):
            if remaining is not None and remaining <= 0:
                return
            body = dict(base_body)
            if num_slices > 1:
                body["slice"] = {"id": slice_id, "max": num_slices}
            response = self.es.search(
                index=self.index_name,
                body=body,
                scroll=keepalive,
                request_timeout=600,
            )
            scroll_id = response.get("_scroll_id")
            try:
                hits = response.get("hits", {}).get("hits", [])
                while hits:
                    page = self._process_documents_from_es_response_page(hits)
                    if remaining is not None:
                        page = page[:remaining]
                        remaining -= len(page)
                    yield page
                    if remaining is not None and remaining <= 0:
                        return
                    response = self.es.scroll(
                        scroll_id=scroll_id,
                        scroll=keepalive,
                        request_timeout=600,
                    )
                    scroll_id = response.get("_scroll_id", scroll_id)
                    hits = response.get("hits", {}).get("hits", [])
            finally:
                if scroll_id:
                    try:
                        self.es.clear_scroll(scroll_id=scroll_id)
                    except Exception:
                        pass

    def _process_documents_from_es_response_page(
        self,
        hits: list[dict[str, dict[str, Any]]],
    ) -> list[dict[str, Any]]:
        documents: list[dict[str, Any]] = []
        for es_hit in hits:
            es_score = es_hit.get("_score") or 0
            document = es_hit.get("_source", {}) or {}
            if document:
                document.setdefault("id", es_hit.get("_id"))
                document["es_score"] = es_score
                documents.append(document)
        return documents

    def extract_document_metadata(
        self,
        document: dict[str, Any],
    ) -> MetaData | None:
        document_text = document.get("document_text", "")
        if not document_text:
            return None
        return MetaData(
            doc_id=str(document.get("id", "")),
            chamber=_text(document.get("collector_name")),
            document_text=str(document_text),
            document_html_text=_text(document.get("document")),
            procedure_type=_text(document.get("procedure_type")),
            decision_type=_text(document.get("decision_type")),
            decision_date=document.get("decision_date"),
            descriptors=_text(document.get("descriptors")),
            summary=_text(document.get("summary")),
            standards=_text(document.get("standards")),
            result=_text(document.get("result")),
            es_score=float(document.get("es_score", 0) or 0),
            record_key=_text(document.get("record_key")) or "no record key",
            language=_text(document.get("language")),
            citation=_text(document.get("citation")),
        )

    def collect_by_record_keys(
        self, record_keys: list[str], batch: int = 500
    ) -> list[MetaData]:
        """The decisions of the index whose ``record_key`` is in
        ``record_keys`` (keyword or text-mapped field alike), in batches of
        ``batch`` keys; a key the index lacks is skipped."""
        result: list[MetaData] = []
        wanted = list(dict.fromkeys(key for key in record_keys if key))
        for start in range(0, len(wanted), batch):
            keys = wanted[start : start + batch]
            es_query: dict[str, Any] = {
                "size": len(keys),
                "query": {
                    "bool": {
                        "should": [
                            {"terms": {"record_key.keyword": keys}},
                            {"terms": {"record_key": keys}},
                        ],
                        "minimum_should_match": 1,
                    }
                },
            }
            for doc in self.get_all_documents_from_es_response(es_query):
                metadata = self.extract_document_metadata(doc)
                if metadata:
                    result.append(metadata)
        return result

    def get_max_documents(
        self,
        search: str,
        begin: datetime.date,
        end: datetime.date,
    ) -> int:
        es_query: dict[str, Any] = process_search_query_elasticsearch(
            search_query=search,
            start_date=begin,
            end_date=end,
        )
        response = self.es.count(index=self.index_name, body=es_query)
        return int(response["count"])

    def collect_all_documents(self) -> list[MetaData]:
        return [
            document
            for page in self.iter_all_document_pages()
            for document in page
        ]

    def count_all_documents(self) -> int:
        response = self.es.count(index=self.index_name)
        return int(response.get("count", 0))
