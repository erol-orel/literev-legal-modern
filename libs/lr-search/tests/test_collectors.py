from __future__ import annotations

from lr_contracts import ElasticsearchConnectionConfig
from lr_search import ElasticSearchCollector


class FakeClient:
    def __init__(self) -> None:
        self.bodies: list[dict] = []

    def search(self, **kwargs):
        self.bodies.append(kwargs.get("body") or {})
        return {
            "_scroll_id": "scroll-1",
            "hits": {
                "hits": [
                    {
                        "_id": "doc-1",
                        "_score": 1.5,
                        "_source": {
                            "document_text": "Texte de decision",
                            "collector_name": "civil",
                            "citation": "ATAS/1030/2014",
                        },
                    }
                ]
            },
        }

    def scroll(self, **_kwargs):
        return {"_scroll_id": "scroll-1", "hits": {"hits": []}}

    def clear_scroll(self, **_kwargs):
        return None

    def count(self, **_kwargs):
        return {"count": 7}


def test_collect_all_documents_uses_plain_contracts() -> None:
    collector = ElasticSearchCollector(
        index_name="legal",
        connection_config=ElasticsearchConnectionConfig(
            host_url="http://example.test"
        ),
        client=FakeClient(),
    )
    documents = collector.collect_all_documents()
    assert documents[0].doc_id == "doc-1"
    assert documents[0].chamber == "civil"
    assert documents[0].es_score == 1.5


def test_the_citation_is_read_for_the_duplicate_check() -> None:
    client = FakeClient()
    collector = ElasticSearchCollector(
        index_name="ge_cj_014",
        connection_config=ElasticsearchConnectionConfig(
            host_url="http://example.test"
        ),
        client=client,
    )
    [document] = collector.collect_all_documents()
    assert "citation" in client.bodies[0]["_source"]
    assert document.citation == "ATAS/1030/2014"


def test_collect_by_record_keys_queries_the_keys_in_batches() -> None:
    client = FakeClient()
    collector = ElasticSearchCollector(
        index_name="legal",
        connection_config=ElasticsearchConnectionConfig(
            host_url="http://example.test"
        ),
        client=client,
    )
    documents = collector.collect_by_record_keys(
        ["k1", "k2", "k1", "", "k3"], batch=2
    )
    assert len(documents) == 2
    assert len(client.bodies) == 2
    should = client.bodies[0]["query"]["bool"]["should"]
    assert should[0] == {"terms": {"record_key.keyword": ["k1", "k2"]}}
    assert should[1] == {"terms": {"record_key": ["k1", "k2"]}}
    assert client.bodies[0]["size"] == 2
    assert client.bodies[1]["query"]["bool"]["should"][0] == {
        "terms": {"record_key.keyword": ["k3"]}
    }


def test_collect_by_record_keys_with_no_key_queries_nothing() -> None:
    client = FakeClient()
    collector = ElasticSearchCollector(
        index_name="legal",
        connection_config=ElasticsearchConnectionConfig(
            host_url="http://example.test"
        ),
        client=client,
    )
    assert collector.collect_by_record_keys([]) == []
    assert client.bodies == []


class PagedClient:
    """Three scroll pages of two hits each."""

    def __init__(self) -> None:
        self.pages = [
            [self._hit(f"doc-{page}-{row}") for row in range(2)]
            for page in range(3)
        ]
        self.scrolls = 0
        self.cleared: list[str] = []

    @staticmethod
    def _hit(doc_id: str) -> dict:
        return {
            "_id": doc_id,
            "_score": 1.0,
            "_source": {"document_text": "Texte", "collector_name": "civil"},
        }

    def search(self, **_kwargs):
        return {"_scroll_id": "s", "hits": {"hits": self.pages[0]}}

    def scroll(self, **_kwargs):
        self.scrolls += 1
        hits = (
            self.pages[self.scrolls] if self.scrolls < len(self.pages) else []
        )
        return {"_scroll_id": "s", "hits": {"hits": hits}}

    def clear_scroll(self, scroll_id: str, **_kwargs):
        self.cleared.append(scroll_id)


def _paged_collector(client: PagedClient) -> ElasticSearchCollector:
    return ElasticSearchCollector(
        index_name="legal",
        connection_config=ElasticsearchConnectionConfig(
            host_url="http://example.test"
        ),
        client=client,
    )


def test_the_decisions_are_read_one_page_at_a_time() -> None:
    client = PagedClient()
    pages = _paged_collector(client).iter_all_document_pages()
    first = next(pages)
    assert [document.doc_id for document in first] == ["doc-0-0", "doc-0-1"]
    # The next page is not read before the caller asks for it.
    assert client.scrolls == 0
    assert sum(len(page) for page in pages) == 4
    assert client.cleared == ["s"]


def test_the_collection_stops_at_the_limit_and_clears_the_scroll() -> None:
    client = PagedClient()
    pages = list(_paged_collector(client).iter_all_document_pages(limit=3))
    assert [len(page) for page in pages] == [2, 1]
    assert client.scrolls == 1
    assert client.cleared == ["s"]


def test_a_field_the_decision_lacks_is_empty_text() -> None:
    collector = ElasticSearchCollector(
        index_name="chambre_civile",
        connection_config=ElasticsearchConnectionConfig(
            host_url="http://example.test"
        ),
        client=FakeClient(),
    )
    # The Geneva export writes ``null`` for what the court left out.
    fields = (
        "procedure_type",
        "decision_type",
        "descriptors",
        "summary",
        "standards",
        "result",
        "language",
        "citation",
        "document",
        "collector_name",
    )
    metadata = collector.extract_document_metadata(
        {"document_text": "Texte", **dict.fromkeys(fields)}
    )
    assert metadata is not None
    assert {
        metadata.procedure_type,
        metadata.decision_type,
        metadata.descriptors,
        metadata.summary,
        metadata.standards,
        metadata.result,
        metadata.language,
        metadata.citation,
        metadata.document_html_text,
        metadata.chamber,
    } == {""}
