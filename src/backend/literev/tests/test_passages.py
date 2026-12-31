"""The passages closest to a question, and the files that keep vectors."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import joblib
import numpy as np
import pytest

from literev.libs import passages
from literev.libs.file_cache import FileCache
from literev.libs.passages import closest_passages


def embed(texts: list[str], engine: str, *, model: str) -> list[list[float]]:
    """A text is the point its number names."""
    return [[float(text.split()[-1]), 0.0] for text in texts]


@pytest.fixture
def cache(tmp_path: Path) -> FileCache:
    return FileCache(tmp_path / "vectors")


def test_the_closest_come_first(cache: FileCache) -> None:
    texts = ["p 9", "p 4", "p 1", "p 6"]
    with patch.object(passages, "embed_texts", side_effect=embed) as embedded:
        found = closest_passages("q 5", texts, count=3, cache=cache)
        assert found == ["p 4", "p 6", "p 9"]
        assert closest_passages("q 5", texts, count=9, cache=cache)[0] == "p 4"
        assert closest_passages("q 5", [], count=3, cache=cache) == []
    # The passages and the question, once each.
    assert embedded.call_count == 2


def test_another_cutting_of_the_same_text_is_not_mixed_up(
    cache: FileCache,
) -> None:
    with patch.object(passages, "embed_texts", side_effect=embed):
        closest_passages("q 1", ["a 1", "2"], count=1, cache=cache)
        assert closest_passages("q 1", ["a 12"], count=2, cache=cache) == [
            "a 12"
        ]


def test_parallel_searches_do_not_mix(cache: FileCache) -> None:
    def search(start: int) -> list[str]:
        texts = [f"d{start} {start * 100 + i}" for i in range(20)]
        return closest_passages(
            f"q {start * 100 + 7}", texts, count=1, cache=cache
        )

    with (
        patch.object(passages, "embed_texts", side_effect=embed),
        ThreadPoolExecutor(8) as pool,
    ):
        found = list(pool.map(search, range(100)))
    assert found == [[f"d{i} {i * 100 + 7}"] for i in range(100)]


def test_files_written_before_are_still_read(tmp_path: Path) -> None:
    """The caches of a deployment keep their value: a file is named by the
    SHA-256 of its key."""
    name = sha256(b"key").hexdigest()
    joblib.dump(np.ones((1, 2)), tmp_path / f"{name}.pkl")
    cache = FileCache(tmp_path)
    assert cache.load("key").shape == (1, 2)
    assert cache.load("other") is None
    cache.save("other", {"score": 1.0})
    assert cache.load("other") == {"score": 1.0}
    assert not list(tmp_path.glob("*.tmp"))
