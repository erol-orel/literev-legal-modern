"""The case-law index body: elision analyzer on the searched text fields."""

from __future__ import annotations

import os
import uuid

from typing import Any

import pytest

from lr_search import (
    AUTO_EXPAND_REPLICAS,
    CASE_LAW_ANALYZER,
    CASE_LAW_MAPPING_VERSION,
    CASE_LAW_TEXT_FIELDS,
    ELISION_ARTICLES,
    case_law_index_body,
    case_law_mapping_version,
)


def test_text_fields_use_the_elision_analyzer_with_a_keyword() -> None:
    properties = case_law_index_body()["mappings"]["properties"]
    assert set(properties) == set(CASE_LAW_TEXT_FIELDS)
    for name in ("title", "descriptors", "summary", "document_text"):
        assert properties[name] == {
            "type": "text",
            "analyzer": CASE_LAW_ANALYZER,
            "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
        }


def test_analyzer_is_elision_then_lowercase_without_stemming() -> None:
    analysis = case_law_index_body()["settings"]["analysis"]
    analyzer = analysis["analyzer"][CASE_LAW_ANALYZER]
    assert analyzer["tokenizer"] == "standard"
    assert analyzer["filter"] == ["case_law_elision", "lowercase"]
    elision = analysis["filter"]["case_law_elision"]
    assert elision["type"] == "elision"
    assert elision["articles_case"] is True
    assert set(elision["articles"]) == set(ELISION_ARTICLES)


def test_replicas_follow_the_cluster_nodes() -> None:
    """One replica needs a second node: on a single node, the default of one
    would leave the cluster yellow for good."""
    settings = case_law_index_body()["settings"]
    assert settings["auto_expand_replicas"] == AUTO_EXPAND_REPLICAS == "0-1"
    assert "number_of_replicas" not in settings


def test_articles_are_lucenes_french_and_italian_defaults() -> None:
    french = {"l", "m", "t", "qu", "n", "s", "j", "d", "c"}
    french |= {"jusqu", "quoiqu", "lorsqu", "puisqu"}
    italian = {"c", "l", "all", "dall", "dell", "nell", "sull", "coll"}
    italian |= {"pell", "gl", "agl", "dagl", "degl", "negl", "sugl", "un"}
    italian |= {"m", "t", "s", "v", "d"}
    assert set(ELISION_ARTICLES) == french | italian
    assert len(ELISION_ARTICLES) == len(set(ELISION_ARTICLES))


def test_keeps_other_fields_and_replaces_the_text_fields() -> None:
    existing: dict[str, Any] = {
        "decision_date": {"type": "date"},
        "document_text": {"type": "text"},
    }
    properties = case_law_index_body(existing)["mappings"]["properties"]
    assert properties["decision_date"] == {"type": "date"}
    assert properties["document_text"]["analyzer"] == CASE_LAW_ANALYZER
    assert existing == {
        "decision_date": {"type": "date"},
        "document_text": {"type": "text"},
    }


def test_mapping_version() -> None:
    mappings = case_law_index_body()["mappings"]
    assert case_law_mapping_version(mappings) == CASE_LAW_MAPPING_VERSION
    assert case_law_mapping_version({"properties": {}}) == 0
    assert (
        case_law_mapping_version({"_meta": {"lr_case_law_mapping": "1"}}) == 0
    )


# -- against a disposable cluster ---------------------------------------------


@pytest.fixture
def es_index() -> Any:
    """A temporary index with the body on ``TEST_ES_URL``, or skip.

    Never ``ES_HOST_URL``: tests must not write into a shared cluster.
    """
    url = os.environ.get("TEST_ES_URL", "")
    if not url:
        pytest.skip("TEST_ES_URL is not set")
    from elasticsearch import Elasticsearch

    es = Elasticsearch(url, request_timeout=10)
    if not es.ping():
        pytest.skip(f"No Elasticsearch at {url}")
    name = f"test-case-law-{uuid.uuid4().hex[:8]}"
    es.indices.create(index=name, **case_law_index_body())
    try:
        yield es, name
    finally:
        es.indices.delete(index=name, ignore_unavailable=True)


def _tokens(es: Any, index: str, text: str) -> list[str]:
    response = es.indices.analyze(
        index=index, field="document_text", text=text
    )
    return [token["token"] for token in response["tokens"]]


def test_elided_articles_are_stripped(es_index: Any) -> None:
    es, index = es_index
    assert _tokens(es, index, "L'autorité d\u2019indemnisation qu'il") == [
        "autorité",
        "indemnisation",
        "il",
    ]
    assert _tokens(es, index, "dell'autorità all'art. 429 un'altra") == [
        "autorità",
        "art",
        "429",
        "altra",
    ]


def test_other_words_and_numbers_are_unchanged(es_index: Any) -> None:
    es, index = es_index
    assert _tokens(
        es, index, "Fr. 10'000.- aujourd'hui Untersuchungshaft"
    ) == [
        "fr",
        "10'000",
        "aujourd'hui",
        "untersuchungshaft",
    ]


def test_bare_term_phrase_and_highlight_match(es_index: Any) -> None:
    es, index = es_index
    es.index(
        index=index,
        id="1",
        document={
            "document_text": "Le recours contre l'ordonnance de l'autorité."
        },
        refresh=True,
    )
    for query in (
        {"match": {"document_text": "autorité"}},
        {"match_phrase": {"document_text": "contre l'ordonnance"}},
        {"match_phrase": {"document_text": "contre ordonnance"}},
    ):
        assert es.count(index=index, query=query)["count"] == 1, query
    response = es.search(
        index=index,
        query={"match": {"document_text": "autorité"}},
        highlight={"fields": {"document_text": {}}},
    )
    (fragment,) = response["hits"]["hits"][0]["highlight"]["document_text"]
    assert "<em>l'autorité</em>" in fragment
