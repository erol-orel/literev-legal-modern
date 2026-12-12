"""The commentary index: mapping, bulk actions and the reading store."""

from __future__ import annotations

from typing import Any

from lr_commentary.content import parse_content
from lr_commentary.index import (
    MAPPING_VERSION,
    index_mapping,
    iter_bulk_actions,
    mapping_version,
)
from lr_commentary.mapping import paragraph_documents
from lr_commentary.store import (
    PRELIMINARY_WEIGHT,
    ElasticsearchCommentaryStore,
)
from lr_commentary.works import Listed
from lr_contracts import DoctrinePort


class FakeElasticsearch:
    """Answers ``search`` from a list of responses and ``mget`` from a
    document table; records the requests."""

    def __init__(
        self,
        searches: list[dict[str, Any]],
        documents: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.searches = list(searches)
        self.documents = documents or {}
        self.search_calls: list[dict[str, Any]] = []
        self.mget_calls: list[list[str]] = []

    def search(self, *, index: str, **body: Any) -> dict[str, Any]:
        self.search_calls.append({"index": index, **body})
        return self.searches.pop(0)

    def mget(self, *, index: str, ids: list[str]) -> dict[str, Any]:
        self.mget_calls.append(ids)
        return {
            "docs": [
                {"_id": key, "found": True, "_source": self.documents[key]}
                if key in self.documents
                else {"_id": key, "found": False}
                for key in ids
            ]
        }


def _hits(*sources: dict[str, Any]) -> dict[str, Any]:
    return {
        "hits": {
            "hits": [
                {"_source": source, "_score": 10.0 - i}
                for i, source in enumerate(sources)
            ]
        }
    }


def _documents(
    listing: dict[str, list[dict[str, Any]]],
    detail: dict[str, Any],
    original_id: str,
) -> list[dict[str, Any]]:
    listed = Listed.from_item(
        next(i for i in listing[detail["language"]] if i["id"] == detail["id"])
    )
    return paragraph_documents(
        listed,
        detail,
        parse_content(detail["content"]),
        work_key=listed.work_key,
        original_id=original_id,
        original_language="de",
        sr="642.11",
        act_abbrs=["DBG", "LIFD"],
    )


def test_store_is_the_doctrine_port() -> None:
    store = ElasticsearchCommentaryStore(FakeElasticsearch([]))

    assert isinstance(store, DoctrinePort)
    assert store.index == "commentary_paragraphs"


def test_mapping_version_and_bulk_actions() -> None:
    mapping = index_mapping()

    assert mapping["mappings"]["dynamic"] == "strict"
    assert mapping_version(mapping["mappings"]) == MAPPING_VERSION
    assert mapping_version({}) == 0
    (action,) = iter_bulk_actions(
        [{"_id": "a:1", "text": "x", "date": ""}], "commentary_paragraphs-1"
    )
    assert action == {
        "_op_type": "index",
        "_index": "commentary_paragraphs-1",
        "_id": "a:1",
        "_source": {"text": "x"},
    }


def test_passages_search_the_reader_language_and_cite_the_original(
    listing: dict[str, list[dict[str, Any]]],
    detail_de: dict[str, Any],
    detail_fr: dict[str, Any],
) -> None:
    german = _documents(listing, detail_de, detail_de["id"])
    french = _documents(listing, detail_fr, detail_de["id"])
    originals = {d["_id"]: d for d in german}
    client = FakeElasticsearch([_hits(french[6], french[5])], originals)
    store = ElasticsearchCommentaryStore(client, "commentary_paragraphs")

    passages = store.passages(
        "642.11", "14", "nationalité suisse", lang="fr", size=2
    )

    (call,) = client.search_calls
    query = call["query"]["function_score"]
    filters = query["query"]["bool"]["filter"]
    assert {"term": {"sr": "642.11"}} in filters
    assert {"term": {"articles": "14"}} in filters
    assert {"term": {"language": "fr"}} in filters
    assert query["query"]["bool"]["must"][0]["multi_match"]["fields"] == [
        "text.fr",
        "headings.fr^0.5",
    ]
    assert query["functions"][0]["weight"] == PRELIMINARY_WEIGHT
    assert call["size"] == 2
    assert client.mget_calls == [
        [f"{detail_de['id']}:10", f"{detail_de['id']}:9"]
    ]
    # The German original's paragraphs, same numbers, with their citation.
    assert [p.number for p in passages] == ["10", "9"]
    assert passages[0].language == "de"
    assert passages[0].translated is False
    assert passages[0].citation == "OK-Bentele/Hongler, Art. 14 DBG N. 10"
    assert passages[0].text.startswith("Nach Art. 14 Abs. 1 lit. a DBG")
    assert passages[0].url.endswith("/de/kommentare/dbg14#p10")
    assert passages[0].licence == "CC BY 4.0"
    assert passages[0].authors == ("Jeremias Bentele", "Peter Hongler")
    assert passages[0].article == "14"
    assert passages[0].sr == "642.11"
    assert passages[0].score == 10.0


def test_passages_fall_back_to_the_originals(
    listing: dict[str, list[dict[str, Any]]],
    detail_de: dict[str, Any],
) -> None:
    german = _documents(listing, detail_de, detail_de["id"])
    client = FakeElasticsearch([_hits(), _hits(german[0])])
    store = ElasticsearchCommentaryStore(client)

    passages = store.passages("642.11", "14", "", lang="it")

    second = client.search_calls[1]["query"]["function_score"]["query"]["bool"]
    assert {"term": {"original": True}} in second["filter"]
    assert second["must"] == [{"match_all": {}}]
    assert client.mget_calls == []
    assert [p.number for p in passages] == ["1"]
    assert store.passages("", "14", "x", lang="de") == []


def test_commentaries_pick_the_reader_language(
    listing: dict[str, list[dict[str, Any]]],
    detail_de: dict[str, Any],
    detail_fr: dict[str, Any],
) -> None:
    german = _documents(listing, detail_de, detail_de["id"])[0]
    french = _documents(listing, detail_fr, detail_de["id"])[0]
    preliminary = {
        **german,
        "work_key": "other",
        "commentary_id": "prelim",
        "kind": "preliminary",
        "title": "Vorb. zu Art. 14-15 DBG",
    }
    client = FakeElasticsearch([_hits(preliminary, german, french)])
    store = ElasticsearchCommentaryStore(client)

    entries = store.commentaries("642.11", "14", lang="fr")

    assert client.search_calls[0]["collapse"] == {"field": "commentary_id"}
    assert [entry["title"] for entry in entries] == [
        "Art. 14 LIFD",
        "Vorb. zu Art. 14-15 DBG",
    ]
    first = entries[0]
    assert first["language"] == "fr"
    assert first["translated"] is True
    assert first["original_language"] == "de"
    assert first["citation"] == "OK-Bentele/Hongler, Art. 14 LIFD"
    assert first["url"] == "https://onlinekommentar.ch/fr/kommentare/dbg14"
    assert first["paragraphs"] == 8
    assert (
        first["licence_url"] == "https://creativecommons.org/licenses/by/4.0/"
    )
    # A work without a version in the reader's language shows its original.
    assert entries[1]["language"] == "de"


def test_coverage_reads_the_aggregations() -> None:
    client = FakeElasticsearch(
        [
            {
                "aggregations": {
                    "works": {"value": 403},
                    "originals": {"doc_count": 12000},
                    "mapped": {
                        "doc_count": 40000,
                        "works": {"value": 350},
                        "acts": {"value": 20},
                    },
                    "latest": {
                        "value": 1.8e12,
                        "value_as_string": "2026-12-08",
                    },
                }
            }
        ]
    )

    assert ElasticsearchCommentaryStore(client).coverage() == {
        "commentaries": 403,
        "mapped": 350,
        "acts": 20,
        "paragraphs": 12000,
        "latest_date": "2026-12-08",
    }
