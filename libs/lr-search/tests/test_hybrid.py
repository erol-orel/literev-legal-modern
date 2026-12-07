"""Unit tests for the Elasticsearch section index mapping.

Pure dict transforms — no cluster, no client. They pin the exact mapping the
section indexes are created with, so a change to it is a visible diff.
"""

from __future__ import annotations

import pytest

from lr_search import dense_vector_field, section_index_mapping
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
