"""Search ranks the kinds of acts (``ACT_KIND_WEIGHTS``) on a real cluster.

Skipped unless ``TEST_ES_URL`` names a disposable Elasticsearch cluster:
the test creates its own index with the statute mapping and deletes it.
Never ``ES_HOST_URL``: tests must not write into a shared cluster.
"""

from __future__ import annotations

import os
import uuid

from typing import Any, Iterator

import pytest

from lr_fedlex import ElasticsearchStatuteStore, index_mapping

TEXT = (
    "L'employeur verse le salaire convenu et rembourse les frais de "
    "déplacement du travailleur."
)


@pytest.fixture
def es_index() -> Iterator[tuple[Any, str]]:
    url = os.environ.get("TEST_ES_URL", "")
    if not url:
        pytest.skip("TEST_ES_URL is not set")
    from elasticsearch import Elasticsearch

    es = Elasticsearch(url, request_timeout=10)
    if not es.ping():
        pytest.skip(f"No Elasticsearch at {url}")
    name = f"test-fedlex-{uuid.uuid4().hex[:8]}"
    mapping = index_mapping()
    es.indices.create(
        index=name, settings=mapping["settings"], mappings=mapping["mappings"]
    )
    try:
        yield es, name
    finally:
        es.indices.delete(index=name, ignore_unavailable=True)


def _document(sr: str, kind: str | None, text: str) -> dict[str, Any]:
    document: dict[str, Any] = {
        "sr": sr,
        "act_abbr": f"A{sr}",
        "act_abbrs": [f"A{sr}"],
        "act_title": "Acte",
        "lang": "fr",
        "article": "1",
        "article_sort": 1,
        "heading": "Salaire",
        "heading_full": "Salaire",
        "text": text,
        "paragraphs": [],
        "section_path": [],
        "url": "",
        "version_date": "2025-01-01",
        "valid_until": "",
        "version_articles": 1,
    }
    if kind is not None:
        document["act_kind"] = kind
    return document


def test_kinds_of_acts_order_equal_matches(es_index: tuple[Any, str]) -> None:
    es, index = es_index
    documents = [
        _document("4", "departmental", TEXT),
        _document("3", "ordinance", TEXT),
        _document("2", "act", TEXT),
        _document("1", "core", TEXT),
        # Indexed before act_kind existed: ranked like a core act.
        _document("5", None, TEXT),
    ]
    for document in documents:
        es.index(index=index, id=f"{document['sr']}:fr:1", document=document)
    es.indices.refresh(index=index)
    store = ElasticsearchStatuteStore(es, index=index)
    results = store.search("salaire frais de déplacement", lang="fr", size=5)
    order = [result.sr for result in results]
    assert set(order[:2]) == {"1", "5"}
    assert order[2:] == ["2", "3", "4"]


def test_a_much_better_match_outranks_a_core_act(
    es_index: tuple[Any, str],
) -> None:
    es, index = es_index
    weak = _document(
        "1", "core", "Le contrat règle aussi le remboursement d'autres frais."
    )
    strong = _document(
        "4",
        "departmental",
        "Les frais de déplacement professionnels sont remboursés: frais de "
        "déplacement en train, frais de déplacement en voiture.",
    )
    strong["heading_full"] = "Frais de déplacement"
    for document in (weak, strong):
        es.index(index=index, id=f"{document['sr']}:fr:1", document=document)
    es.indices.refresh(index=index)
    store = ElasticsearchStatuteStore(es, index=index)
    results = store.search("frais de déplacement", lang="fr", size=5)
    assert [result.sr for result in results] == ["4", "1"]
