from __future__ import annotations

from typing import Any

from lr_fedlex import (
    INDEX_NAME,
    article_doc_id,
    index_mapping,
    iter_bulk_actions,
    stale_documents_query,
    statute_from_source,
)

CONTRACT_FIELDS = {
    "sr": "keyword",
    "act_abbr": "keyword",
    "act_abbrs": "keyword",
    "act_title": "text",
    "lang": "keyword",
    "article": "keyword",
    "article_sort": "integer",
    "heading": "text",
    "text": "text",
    "paragraphs": "object",
    "section_path": "text",
    "url": "keyword",
    "version_date": "keyword",
}


def test_mapping_matches_the_contract() -> None:
    mapping = index_mapping()
    properties = mapping["mappings"]["properties"]
    assert {name: spec["type"] for name, spec in properties.items()} == (
        CONTRACT_FIELDS
    )
    assert mapping["mappings"]["dynamic"] == "strict"
    assert properties["text"]["fields"]["fr"]["analyzer"] == "french"
    assert properties["heading"]["fields"]["de"]["analyzer"] == "german"
    assert properties["act_abbrs"]["normalizer"] == "abbreviation"
    assert "abbreviation" in mapping["settings"]["analysis"]["normalizer"]
    assert INDEX_NAME == "fedlex_articles"


def test_documents_have_exactly_the_mapped_fields(
    statute_documents: list[dict[str, Any]],
) -> None:
    properties = index_mapping()["mappings"]["properties"]
    for document in statute_documents:
        assert set(document) == set(properties)
        for paragraph in document["paragraphs"]:
            assert set(paragraph) == {"number", "text", "letters"}


def test_document_content(statute_documents: list[dict[str, Any]]) -> None:
    document = next(
        doc
        for doc in statute_documents
        if doc["lang"] == "de" and doc["article"] == "429"
    )
    assert document["sr"] == "312.0"
    assert document["act_abbr"] == "StPO"
    # Official abbreviations of every language, without duplicates.
    assert document["act_abbrs"] == ["CPP", "StPO"]
    assert document["act_title"] == "Schweizerische Strafprozessordnung"
    assert document["article_sort"] == 429
    assert document["url"] == (
        "https://www.fedlex.admin.ch/eli/cc/2010/267/de#art_429"
    )
    assert document["version_date"] == "2025-04-01"
    assert document["paragraphs"][0]["letters"][2][0] == "c"
    lettered = next(
        doc for doc in statute_documents if doc["article"] == "55a"
    )
    assert lettered["url"].endswith("/fr#art_55_a")
    assert lettered["article_sort"] == 55


def test_bulk_actions_use_stable_ids(
    statute_documents: list[dict[str, Any]],
) -> None:
    actions = list(iter_bulk_actions("fedlex_articles", statute_documents))
    assert len(actions) == len(statute_documents)
    first = actions[0]
    assert first["_op_type"] == "index"
    assert first["_index"] == "fedlex_articles"
    ids = [action["_id"] for action in actions]
    assert "312.0:fr:429" in ids
    assert "312.0:de:429" in ids
    assert "0.101:fr:5" in ids
    assert len(set(ids)) == len(ids)
    assert article_doc_id("210", "de", "1 Tit. fin.") == "210:de:1 Tit. fin."


def test_stale_documents_query() -> None:
    query = stale_documents_query("312.0", "fr", ["312.0:fr:1"])
    assert query == {
        "bool": {
            "filter": [{"term": {"sr": "312.0"}}, {"term": {"lang": "fr"}}],
            "must_not": [{"ids": {"values": ["312.0:fr:1"]}}],
        }
    }
    assert "must_not" not in stale_documents_query("312.0", "fr", [])["bool"]


def test_statute_from_source_round_trip(
    statute_documents: list[dict[str, Any]],
) -> None:
    source = next(
        doc
        for doc in statute_documents
        if doc["lang"] == "fr" and doc["article"] == "5"
    )
    article = statute_from_source(source)
    assert (article.sr, article.act_abbr, article.article) == (
        "0.101",
        "CEDH",
        "5",
    )
    assert [p.number for p in article.paragraphs] == ["1", "2", "3", "4", "5"]
    assert article.paragraphs[0].letters[0][0] == "a"
    assert isinstance(article.paragraphs[0].letters, tuple)


def test_statute_from_source_tolerates_partial_documents() -> None:
    article = statute_from_source(
        {
            "sr": "312.0",
            "article": "1",
            "paragraphs": [
                {
                    "number": None,
                    "text": "x",
                    "letters": [["a", "y"], ["bad"]],
                },
                "junk",
            ],
        }
    )
    assert article.lang == "fr"
    assert article.heading == ""
    assert article.paragraphs[0].number == ""
    assert article.paragraphs[0].letters == (("a", "y"),)
    assert statute_from_source({"paragraphs": "junk"}).paragraphs == ()
