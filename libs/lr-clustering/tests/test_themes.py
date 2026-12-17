"""Themes from vectors: grouped by meaning across languages, seeded."""

import numpy as np
import pytest

from lr_clustering.themes import (
    centre_languages,
    min_theme_size,
    semantic_themes,
)


def _corpus(per_group: int = 20) -> tuple[np.ndarray, list[str], list[int]]:
    """Three topics, each written in three languages: a language offset
    larger than the topic offset, as multilingual embeddings have."""
    rng = np.random.default_rng(0)
    dim = 64
    topics = rng.normal(size=(3, dim)) * 2.0
    language_shift = {
        code: rng.normal(size=dim) * 6.0 for code in ("fr", "de", "it")
    }
    vectors, languages, truth = [], [], []
    for topic in range(3):
        for code in ("fr", "de", "it"):
            for _ in range(per_group // 3 + 1):
                vectors.append(
                    topics[topic]
                    + language_shift[code]
                    + rng.normal(size=dim) * 0.4
                )
                languages.append(code)
                truth.append(topic)
    return np.asarray(vectors), languages, truth


def test_themes_follow_meaning_not_language() -> None:
    vectors, languages, truth = _corpus()
    layout = semantic_themes(vectors, languages)
    assert layout.coordinates.shape == (len(vectors), 2)
    assert layout.count == 3
    for theme in range(layout.count):
        members = [t for t, th in zip(truth, layout.themes) if th == theme]
        assert len(set(members)) == 1
        codes = {c for c, th in zip(languages, layout.themes) if th == theme}
        assert codes == {"fr", "de", "it"}


def test_every_decision_has_a_theme_and_the_map_is_seeded() -> None:
    vectors, languages, _ = _corpus()
    first = semantic_themes(vectors, languages)
    second = semantic_themes(vectors, languages)
    assert (first.themes >= 0).all()
    assert np.array_equal(first.themes, second.themes)
    assert np.allclose(first.coordinates, second.coordinates)
    assert ((first.centrality >= 0) & (first.centrality <= 1)).all()


def test_the_largest_theme_comes_first() -> None:
    vectors, languages, _ = _corpus()
    layout = semantic_themes(vectors, languages)
    sizes = np.bincount(layout.themes)
    assert list(sizes) == sorted(sizes, reverse=True)


def test_few_decisions_make_one_theme() -> None:
    vectors = np.eye(5)
    layout = semantic_themes(vectors, ["fr"] * 5)
    assert layout.count == 1
    assert layout.coordinates.shape == (5, 2)


def test_centring_removes_the_language_offset() -> None:
    vectors = np.asarray(
        [[10.0, 1.0], [10.0, -1.0], [-10.0, 1.0], [-10.0, -1.0]]
    )
    centred = centre_languages(vectors, ["fr", "fr", "de", "de"])
    assert np.allclose(centred, [[0, 1], [0, -1], [0, 1], [0, -1]])


def test_sizes_and_errors() -> None:
    assert min_theme_size(20) == 4
    assert min_theme_size(300) == 15
    assert min_theme_size(5000) == 40
    with pytest.raises(ValueError):
        semantic_themes(np.eye(3), ["fr"])
    assert semantic_themes(np.zeros((0, 4)), []).count == 0
