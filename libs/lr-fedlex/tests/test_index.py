from __future__ import annotations

import dataclasses

from typing import Any

import pytest

from lr_fedlex import (
    INDEX_NAME,
    MAPPING_VERSION,
    SYNONYMS,
    act_entry,
    article_doc_id,
    find_act,
    index_mapping,
    iter_bulk_actions,
    mapping_version,
    stale_delete_refusal,
    stale_documents_query,
    statute_from_source,
)

CONTRACT_FIELDS = {
    "sr": "keyword",
    "act_abbr": "keyword",
    "act_abbrs": "keyword",
    "act_title": "text",
    "act_kind": "keyword",
    "lang": "keyword",
    "article": "keyword",
    "article_sort": "integer",
    "heading": "text",
    "heading_full": "text",
    "text": "text",
    "paragraphs": "object",
    "section_path": "text",
    "url": "keyword",
    "version_date": "keyword",
    "valid_until": "keyword",
    "version_articles": "integer",
    "act_entry": "keyword",
}


def test_mapping_matches_the_contract() -> None:
    mapping = index_mapping()
    properties = mapping["mappings"]["properties"]
    assert {name: spec["type"] for name, spec in properties.items()} == (
        CONTRACT_FIELDS
    )
    assert mapping["mappings"]["dynamic"] == "strict"
    assert mapping_version(mapping["mappings"]) == MAPPING_VERSION
    assert mapping_version({}) == 0
    text_fr = properties["text"]["fields"]["fr"]
    assert (text_fr["analyzer"], text_fr["search_analyzer"]) == (
        "fr_text",
        "fr_search",
    )
    analysis = mapping["settings"]["analysis"]
    # Synonyms only at search time, before stop words and stemming.
    assert "fr_synonyms" not in analysis["analyzer"]["fr_text"]["filter"]
    search_filters = analysis["analyzer"]["de_search"]["filter"]
    assert search_filters.index("de_synonyms") < search_filters.index(
        "de_stemmer"
    )
    assert analysis["filter"]["it_synonyms"]["synonyms"] == list(
        SYNONYMS["it"]
    )
    assert properties["act_abbrs"]["normalizer"] == "abbreviation"
    assert "abbreviation" in mapping["settings"]["analysis"]["normalizer"]
    # One replica only when a second node can hold it.
    assert mapping["settings"]["auto_expand_replicas"] == "0-1"
    assert INDEX_NAME == "fedlex_articles"


def test_documents_have_exactly_the_mapped_fields(
    statute_documents: list[dict[str, Any]],
) -> None:
    properties = index_mapping()["mappings"]["properties"]
    for document in statute_documents:
        assert set(document) == set(properties)
        for paragraph in document["paragraphs"]:
            assert set(paragraph) == {"number", "text", "letters"}


def test_act_entry_follows_the_catalogue_entry(
    statute_documents: list[dict[str, Any]],
) -> None:
    cpp = find_act("CPP")
    assert cpp is not None
    entry = act_entry(cpp)
    assert len(entry) == 16
    assert act_entry(cpp) == entry
    cpp_documents = [doc for doc in statute_documents if doc["sr"] == "312.0"]
    assert cpp_documents
    assert {doc["act_entry"] for doc in cpp_documents} == {entry}
    # A renamed act, a new title or kind: its documents must be rewritten.
    renamed = dataclasses.replace(cpp, abbreviations=(("fr", "nCPP"),))
    assert act_entry(renamed) != entry
    assert act_entry(dataclasses.replace(cpp, kind="act")) != entry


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
        "https://www.fedlex.admin.ch/eli/cc/2010/267/de"
        "?version=20250401#art_429"
    )
    assert document["version_date"] == "2025-04-01"
    assert document["valid_until"] == ""
    assert document["heading_full"] == "Ansprüche"
    assert document["paragraphs"][0]["letters"][2][0] == "c"
    lettered = next(
        doc for doc in statute_documents if doc["article"] == "55a"
    )
    assert lettered["url"].endswith("/fr?version=20250401#art_55_a")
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


@pytest.mark.parametrize(
    ("indexed", "stale", "indexed_version", "new_version", "refused"),
    [
        (478, 0, "2025-04-01", "2025-04-01", ""),
        (478, 2, "2025-04-01", "2027-01-01", ""),
        (40, 2, "2025-01-01", "2025-01-01", ""),
        (478, 23, "2025-04-01", "2027-01-01", ""),
        # A revision may remove many articles, a re-import of one version not.
        (211, 92, "2025-07-01", "2027-01-01", ""),
        (478, 24, "2025-04-01", "2025-04-01", "would remove 24 of 478"),
        (40, 21, "2025-01-01", "2027-01-01", "would remove 21 of 40"),
        (40, 30, "2025-01-01", "2025-01-01", "would remove 30 of 40"),
        (478, 0, "2025-04-01", "2024-07-01", "older than the indexed"),
        (0, 0, "", "2025-04-01", ""),
    ],
)
def test_stale_delete_refusal(
    indexed: int,
    stale: int,
    indexed_version: str,
    new_version: str,
    refused: str,
) -> None:
    reason = stale_delete_refusal(
        indexed=indexed,
        stale=stale,
        indexed_version=indexed_version,
        new_version=new_version,
    )
    if refused:
        assert refused in reason
    else:
        assert reason == ""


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
    assert article.section_path == ("Titre I Droits et libertés",)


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
