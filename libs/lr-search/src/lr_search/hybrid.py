"""Mapping of the Elasticsearch section indexes (BM25 text + dense vector).

Framework-free, side-effect-free builders: one section document carries the
BM25-searchable ``text`` and the quantized ``section_vector``, so lexical and
dense retrieval can query one store instead of a separate Chroma collection.
``lr_search.indexing`` builds the documents that go into these indexes;
``literev.libs.es_section_retrieval`` queries them with a plain ``knn`` search.

There is no fused (RRF) query builder: Elasticsearch's ``rrf`` retriever needs
a paid licence (it answers 403 on the basic licence the deployment runs), so a
hybrid BM25 + dense candidate generation would fuse the two ranked lists
client-side.
"""

from __future__ import annotations

from typing import Any

# The single section-vector field the dense signal lives on. Kept as a module
# constant so the mapping and the query cannot drift apart.
DEFAULT_VECTOR_FIELD = "section_vector"


def dense_vector_field(
    dims: int,
    *,
    similarity: str = "cosine",
    index_type: str = "int8_hnsw",
) -> dict[str, Any]:
    """Mapping fragment for the section-vector field.

    ``int8_hnsw`` quantizes each dimension to a byte, cutting the on-disk vector
    footprint ~4x for a negligible recall cost — the reason vectors can live in
    Elasticsearch instead of a dedicated store. Pass ``index_type="bbq_hnsw"``
    on ES >= 8.16 for even denser storage, or ``"hnsw"`` for full precision.
    """
    if dims <= 0:
        raise ValueError("dims must be a positive integer")
    return {
        "type": "dense_vector",
        "dims": dims,
        "index": True,
        "similarity": similarity,
        "index_options": {"type": index_type},
    }


def section_index_mapping(
    dims: int,
    *,
    vector_field: str = DEFAULT_VECTOR_FIELD,
    index_type: str = "int8_hnsw",
) -> dict[str, Any]:
    """Full ``mappings`` for a section index that carries BM25 text *and* the
    dense vector on the same document — one store for both retrieval signals.

    The fields mirror what the section RAG pipeline needs: the decision it came
    from (``record_key``), the ``source`` index it belongs to, the ``section``
    label (Majeure / Mineure-Faits / Mineure-Subsomption / Conclusion), the
    ``text`` that is BM25-searchable, the ``decision_date`` for range filters,
    and the quantized ``section_vector``.
    """
    return {
        "mappings": {
            "properties": {
                "record_key": {"type": "keyword"},
                "source": {"type": "keyword"},
                "section": {"type": "keyword"},
                "text": {"type": "text"},
                "decision_date": {"type": "date"},
                vector_field: dense_vector_field(dims, index_type=index_type),
            }
        }
    }
