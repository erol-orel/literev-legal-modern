"""Unit tests for the Elasticsearch section index mapping.

Pure dict transforms — no cluster, no client. They pin the exact mapping the
section indexes are created with, so a change to it is a visible diff. The
tests at the end run against a disposable cluster (``TEST_ES_URL``) when one
is given.
"""

from __future__ import annotations

import os
import uuid

from typing import Any

import pytest

from lr_search import (
    SECTION_MAPPING_VERSION,
    dense_vector_field,
    section_copy_mapping,
    section_index_mapping,
    section_mapping_version,
    vectors_in_source,
)
from lr_search.hybrid import DEFAULT_VECTOR_FIELD


class TestDenseVectorField:
    def test_quantized_by_default(self) -> None:
        field = dense_vector_field(1024)
        assert field["type"] == "dense_vector"
        assert field["dims"] == 1024
        assert field["index"] is True
        assert field["similarity"] == "cosine"
        assert field["index_options"] == {"type": "int8_hnsw"}

    def test_index_type_is_overridable(self) -> None:
        assert dense_vector_field(1024, index_type="bbq_hnsw")[
            "index_options"
        ] == {"type": "bbq_hnsw"}

    def test_rejects_non_positive_dims(self) -> None:
        with pytest.raises(ValueError):
            dense_vector_field(0)


class TestSectionIndexMapping:
    def test_carries_text_and_vector_on_one_document(self) -> None:
        props = section_index_mapping(1024)["mappings"]["properties"]
        # BM25 text and the dense vector live on the same document — one store.
        assert props["text"] == {"type": "text"}
        assert props[DEFAULT_VECTOR_FIELD]["type"] == "dense_vector"
        assert props["record_key"] == {"type": "keyword"}
        assert props["source"] == {"type": "keyword"}
        assert props["section"] == {"type": "keyword"}
        assert props["decision_date"] == {"type": "date"}

    def test_vector_dims_flow_through(self) -> None:
        props = section_index_mapping(768)["mappings"]["properties"]
        assert props[DEFAULT_VECTOR_FIELD]["dims"] == 768

    def test_vector_is_indexed_but_not_stored_in_source(self) -> None:
        mappings = section_index_mapping(3072)["mappings"]
        assert mappings["_source"] == {"excludes": [DEFAULT_VECTOR_FIELD]}
        assert mappings["properties"][DEFAULT_VECTOR_FIELD]["index"] is True
        assert not vectors_in_source(mappings)

    def test_replicas_follow_the_cluster_nodes(self) -> None:
        assert section_index_mapping(8)["settings"] == {
            "auto_expand_replicas": "0-1"
        }

    def test_records_its_version(self) -> None:
        mappings = section_index_mapping(3072)["mappings"]
        assert mappings["_meta"] == {
            "lr_section_mapping": SECTION_MAPPING_VERSION
        }
        assert section_mapping_version(mappings) == SECTION_MAPPING_VERSION


# The mapping of an index built before the vector left ``_source``, as
# ``indices.get_mapping`` returns it (with the HNSW defaults spelled out).
OLD_MAPPINGS: dict[str, Any] = {
    "properties": {
        "decision_date": {"type": "date"},
        "record_key": {"type": "keyword"},
        "section": {"type": "keyword"},
        DEFAULT_VECTOR_FIELD: {
            "type": "dense_vector",
            "dims": 3072,
            "index": True,
            "similarity": "cosine",
            "index_options": {
                "type": "int8_hnsw",
                "m": 16,
                "ef_construction": 100,
            },
        },
        "source": {"type": "keyword"},
        "text": {"type": "text"},
    }
}


def test_version_of_an_index_without_one_is_zero() -> None:
    assert section_mapping_version(OLD_MAPPINGS) == 0
    assert section_mapping_version({"_meta": {"lr_section_mapping": "1"}}) == 0


@pytest.mark.parametrize(
    ("source", "kept"),
    [
        (None, True),
        ({"enabled": True}, True),
        ({"enabled": False}, False),
        ({"excludes": [DEFAULT_VECTOR_FIELD]}, False),
        ({"excludes": ["section_*"]}, False),
        ({"excludes": ["text"]}, True),
        ({"includes": ["text", "section"]}, False),
        ({"includes": ["*"]}, True),
    ],
)
def test_vectors_in_source(source: dict[str, Any] | None, kept: bool) -> None:
    mappings = dict(OLD_MAPPINGS)
    if source is not None:
        mappings["_source"] = source
    assert vectors_in_source(mappings) is kept


def test_copy_keeps_every_field_and_drops_the_vector_from_source() -> None:
    body = section_copy_mapping(OLD_MAPPINGS)
    assert body == {
        "mappings": {
            "_meta": {"lr_section_mapping": SECTION_MAPPING_VERSION},
            "_source": {"excludes": [DEFAULT_VECTOR_FIELD]},
            "properties": OLD_MAPPINGS["properties"],
        }
    }


def test_copy_of_a_compact_index_is_refused() -> None:
    compact = section_index_mapping(3072)["mappings"]
    with pytest.raises(ValueError, match="would lose the vectors"):
        section_copy_mapping(compact)


def test_copy_needs_the_vector_field() -> None:
    with pytest.raises(ValueError, match="no dense_vector field"):
        section_copy_mapping({"properties": {"text": {"type": "text"}}})


# -- against a disposable cluster ---------------------------------------------


@pytest.fixture
def es() -> Any:
    """A client of ``TEST_ES_URL``, or skip; indexes are deleted after.

    Never ``ES_HOST_URL``: tests must not write into a shared cluster.
    """
    url = os.environ.get("TEST_ES_URL", "")
    if not url:
        pytest.skip("TEST_ES_URL is not set")
    from elasticsearch import Elasticsearch

    client = Elasticsearch(url, request_timeout=30)
    if not client.ping():
        pytest.skip(f"No Elasticsearch at {url}")
    created: list[str] = []
    client.test_indexes = created  # type: ignore[attr-defined]
    try:
        yield client
    finally:
        for name in created:
            client.indices.delete(index=name, ignore_unavailable=True)


def _vector(seed: int, dims: int = 8) -> list[float]:
    return [((seed * 7 + i * 3) % 11 - 5) / 5 for i in range(dims)]


def test_compact_copy_keeps_the_vectors_searchable(es: Any) -> None:
    tag = uuid.uuid4().hex[:8]
    old, new = f"test-sections-old-{tag}", f"test-sections-new-{tag}"
    es.test_indexes.extend([old, new])
    # An index as embed_sections_to_es created it before: vector in _source.
    es.indices.create(
        index=old,
        mappings={
            "properties": section_index_mapping(8)["mappings"]["properties"]
        },
    )
    for n in range(3):
        es.index(
            index=old,
            id=str(n),
            document={
                "record_key": "ATF-1",
                "source": "atf",
                "section": "Majeure",
                "text": f"chunk {n}",
                DEFAULT_VECTOR_FIELD: _vector(n),
            },
        )
    es.indices.refresh(index=old)
    old_mappings = es.indices.get_mapping(index=old)[old]["mappings"]
    assert vectors_in_source(old_mappings)

    es.indices.create(index=new, **section_copy_mapping(old_mappings))
    es.reindex(
        source={"index": old}, dest={"index": new}, wait_for_completion=True
    )
    es.indices.refresh(index=new)

    new_mappings = es.indices.get_mapping(index=new)[new]["mappings"]
    assert section_mapping_version(new_mappings) == SECTION_MAPPING_VERSION
    assert not vectors_in_source(new_mappings)
    assert (
        new_mappings["properties"][DEFAULT_VECTOR_FIELD]
        == old_mappings["properties"][DEFAULT_VECTOR_FIELD]
    )
    assert es.get(index=new, id="1")["_source"] == {
        "record_key": "ATF-1",
        "source": "atf",
        "section": "Majeure",
        "text": "chunk 1",
    }
    assert (
        es.count(index=new, query={"exists": {"field": DEFAULT_VECTOR_FIELD}})[
            "count"
        ]
        == 3
    )
    hits = es.search(
        index=new,
        knn={
            "field": DEFAULT_VECTOR_FIELD,
            "query_vector": _vector(1),
            "k": 3,
            "num_candidates": 10,
            "filter": [{"term": {"record_key": "ATF-1"}}],
        },
        source=["section", "text"],
    )["hits"]["hits"]
    assert hits[0]["_id"] == "1"
    assert hits[0]["_score"] == pytest.approx(1.0)
    assert hits[0]["_source"] == {"section": "Majeure", "text": "chunk 1"}


def test_reindexing_a_compact_index_loses_its_vectors(es: Any) -> None:
    """Why a compact index is never copied: the copy has no vector."""
    tag = uuid.uuid4().hex[:8]
    compact, copy = f"test-sections-compact-{tag}", f"test-sections-copy-{tag}"
    es.test_indexes.extend([compact, copy])
    es.indices.create(index=compact, **section_index_mapping(8))
    es.index(
        index=compact,
        id="1",
        document={
            "record_key": "ATF-1",
            "text": "x",
            DEFAULT_VECTOR_FIELD: _vector(1),
        },
        refresh=True,
    )
    es.indices.create(index=copy, **section_index_mapping(8))
    es.reindex(
        source={"index": compact},
        dest={"index": copy},
        wait_for_completion=True,
    )
    es.indices.refresh(index=copy)
    assert es.count(index=copy)["count"] == 1
    assert (
        es.count(
            index=copy, query={"exists": {"field": DEFAULT_VECTOR_FIELD}}
        )["count"]
        == 0
    )
