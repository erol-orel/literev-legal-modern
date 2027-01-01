"""Elasticsearch bulk actions and batches, framework-free."""

from __future__ import annotations

from itertools import islice
from typing import Any, Iterable, Iterator, TypeVar

T = TypeVar("T")


def bulk_index_action(
    index: str, doc_id: str, document: dict[str, Any]
) -> dict[str, Any]:
    """A single Elasticsearch ``index`` bulk action (upsert-by-id)."""
    return {
        "_op_type": "index",
        "_index": index,
        "_id": doc_id,
        "_source": document,
    }


def iter_batches(iterable: Iterable[T], size: int) -> Iterator[list[T]]:
    """Batch a lazy ``iterable`` (e.g. a generator) into lists of ``size``.

    The input is never held whole in memory.
    """
    if size <= 0:
        raise ValueError("size must be a positive integer")
    iterator = iter(iterable)
    while True:
        chunk = list(islice(iterator, size))
        if not chunk:
            return
        yield chunk
