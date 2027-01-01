"""Unit tests for the bulk actions and the batching."""

from __future__ import annotations

import pytest

from lr_search.indexing import bulk_index_action, iter_batches


class TestBulkActions:
    def test_single_action_shape(self) -> None:
        action = bulk_index_action("idx", "id-1", {"text": "t"})
        assert action == {
            "_op_type": "index",
            "_index": "idx",
            "_id": "id-1",
            "_source": {"text": "t"},
        }


class TestIterBatches:
    def test_batches_a_generator_lazily(self) -> None:
        def gen() -> object:
            yield from range(5)

        assert list(iter_batches(gen(), 2)) == [[0, 1], [2, 3], [4]]

    def test_empty_iterable(self) -> None:
        assert list(iter_batches(iter([]), 3)) == []

    def test_rejects_non_positive_size(self) -> None:
        with pytest.raises(ValueError):
            list(iter_batches(iter([1]), 0))
