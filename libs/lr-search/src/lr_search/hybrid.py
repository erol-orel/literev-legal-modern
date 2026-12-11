"""Mapping of the Elasticsearch section indexes (BM25 text + dense vector).

Framework-free, side-effect-free builders: one section document carries the
BM25-searchable ``text`` and the quantized ``section_vector``, so lexical and
dense retrieval can query one store instead of a separate Chroma collection.
``lr_search.indexing`` builds the documents that go into these indexes;
``literev.libs.es_section_retrieval`` queries them with a plain ``knn`` search.

The vector is indexed but left out of the stored ``_source``: Lucene keeps
the raw float32 vectors (and their int8 copy and HNSW graph) for the ``knn``
search, so a second copy as JSON text in ``_source`` only costs disk (about
two thirds of an index built with it). The consequence is that such a
*compact* index cannot be copied with ``_reindex`` nor rewritten with
``_update_by_query`` or the ``_update`` API: those read ``_source`` and
would write documents without vectors. Rebuild it from its chunks
(``manage.py embed_sections_to_es --recreate``) instead, and move it between
clusters with a snapshot. :func:`vectors_in_source` tells the two kinds of
index apart. The disk is saved once the index is merged: Elasticsearch
keeps the whole source of each newly written chunk (``_recovery_source``)
until a merge after its retention lease drops it
(``manage.py reindex_sections`` merges a section index).

There is no fused (RRF) query builder: Elasticsearch's ``rrf`` retriever needs
a paid licence (it answers 403 on the basic licence the deployment runs), so a
hybrid BM25 + dense candidate generation would fuse the two ranked lists
client-side.
"""

from __future__ import annotations

from collections.abc import Mapping
from fnmatch import fnmatchcase
from typing import Any

from .case_law_mapping import AUTO_EXPAND_REPLICAS

__all__ = [
    "DEFAULT_VECTOR_FIELD",
    "SECTION_MAPPING_VERSION",
    "dense_vector_field",
    "section_copy_mapping",
    "section_index_mapping",
    "section_mapping_version",
    "vectors_in_source",
]

# The single section-vector field the dense signal lives on. Kept as a module
# constant so the mapping and the query cannot drift apart.
DEFAULT_VECTOR_FIELD = "section_vector"
# Bumped whenever the mapping changes, so a rebuild can tell stale indexes.
# 1: the vector is excluded from ``_source``.
SECTION_MAPPING_VERSION = 1
_META_KEY = "lr_section_mapping"


def dense_vector_field(
    dims: int,
    *,
    similarity: str = "cosine",
    index_type: str = "int8_hnsw",
) -> dict[str, Any]:
    """Mapping fragment for the section-vector field.

    ``int8_hnsw`` searches the HNSW graph over a byte-per-dimension copy of
    each vector, so the memory the search wants is a quarter of the float32
    vectors', for a negligible recall cost; the raw float32 vectors stay on
    disk beside it. Pass ``index_type="bbq_hnsw"`` on ES >= 8.16 for even
    denser storage, or ``"hnsw"`` for full precision.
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


def _section_mappings(
    properties: Mapping[str, Any], vector_field: str
) -> dict[str, Any]:
    return {
        "mappings": {
            "_meta": {_META_KEY: SECTION_MAPPING_VERSION},
            "_source": {"excludes": [vector_field]},
            "properties": dict(properties),
        }
    }


def section_index_mapping(
    dims: int,
    *,
    vector_field: str = DEFAULT_VECTOR_FIELD,
    index_type: str = "int8_hnsw",
) -> dict[str, Any]:
    """``settings`` and full ``mappings`` for a section index that carries
    BM25 text *and* the dense vector on the same document — one store for
    both retrieval signals.

    The fields mirror what the section RAG pipeline needs: the decision it came
    from (``record_key``), the ``source`` index it belongs to, the ``section``
    label (Majeure / Mineure-Faits / Mineure-Subsomption / Conclusion), the
    ``text`` that is BM25-searchable, the ``decision_date`` for range filters,
    and the quantized ``section_vector``, which is indexed but not stored in
    ``_source`` (see the module docstring). ``_meta`` records
    :data:`SECTION_MAPPING_VERSION`. The index has one replica only when the
    cluster has a second node to hold it (:data:`AUTO_EXPAND_REPLICAS`).
    """
    return {
        "settings": {"auto_expand_replicas": AUTO_EXPAND_REPLICAS},
        **_section_mappings(
            {
                "record_key": {"type": "keyword"},
                "source": {"type": "keyword"},
                "section": {"type": "keyword"},
                "text": {"type": "text"},
                "decision_date": {"type": "date"},
                vector_field: dense_vector_field(dims, index_type=index_type),
            },
            vector_field,
        ),
    }


def section_mapping_version(mappings: Mapping[str, Any]) -> int:
    """The section mapping version of an index (0 before versions existed).

    Parameters
    ----------
    mappings
        The index's ``mappings`` (as ``indices.get_mapping`` returns them).

    Returns
    -------
    int
        ``_meta.lr_section_mapping``, or 0 when absent.
    """
    meta = mappings.get("_meta") if isinstance(mappings, Mapping) else None
    version = meta.get(_META_KEY) if isinstance(meta, Mapping) else 0
    return version if isinstance(version, int) else 0


def vectors_in_source(
    mappings: Mapping[str, Any], vector_field: str = DEFAULT_VECTOR_FIELD
) -> bool:
    """Whether documents of an index keep ``vector_field`` in ``_source``.

    Only then can the index be copied with ``_reindex`` without losing its
    vectors.

    Parameters
    ----------
    mappings
        The index's ``mappings`` (as ``indices.get_mapping`` returns them).
    vector_field
        The dense-vector field.

    Returns
    -------
    bool
        ``False`` when ``_source`` is disabled, excludes the field (patterns
        included) or lists ``includes`` without it.
    """
    source = mappings.get("_source") if isinstance(mappings, Mapping) else None
    if not isinstance(source, Mapping):
        return True
    if source.get("enabled") is False:
        return False
    if any(
        fnmatchcase(vector_field, str(pattern))
        for pattern in source.get("excludes") or ()
    ):
        return False
    includes = source.get("includes") or ()
    return not includes or any(
        fnmatchcase(vector_field, str(pattern)) for pattern in includes
    )


def section_copy_mapping(
    mappings: Mapping[str, Any], *, vector_field: str = DEFAULT_VECTOR_FIELD
) -> dict[str, Any]:
    """``mappings`` for a compact copy of an existing section index.

    The copy keeps the index's fields exactly as they are, the vector
    field's ``dims``, ``similarity`` and ``index_options`` included, so the
    vectors are searched as before; only ``_source`` (without the vector)
    and ``_meta`` change. The copy is made with ``_reindex``, which reads
    the vectors from the old index's ``_source``.

    Parameters
    ----------
    mappings
        The ``mappings`` of the index to copy.
    vector_field
        The dense-vector field.

    Returns
    -------
    dict[str, Any]
        Keyword arguments for ``client.indices.create``.

    Raises
    ------
    ValueError
        When the index has no dense-vector field ``vector_field``, or its
        ``_source`` does not hold the vectors (a copy would lose them).
    """
    properties = mappings.get("properties") or {}
    field = properties.get(vector_field)
    if not isinstance(field, Mapping) or field.get("type") != "dense_vector":
        raise ValueError(f"no dense_vector field '{vector_field}' to copy")
    if not vectors_in_source(mappings, vector_field):
        raise ValueError(
            f"'{vector_field}' is not in _source: a copy would lose the "
            "vectors; rebuild the index from its chunks instead"
        )
    return _section_mappings(properties, vector_field)
