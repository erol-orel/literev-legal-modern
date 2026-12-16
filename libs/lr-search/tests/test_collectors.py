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
