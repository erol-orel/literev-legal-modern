"""Themes from vectors: grouped by meaning across languages, seeded."""

import numpy as np
import pytest

from lr_clustering.themes import (
    MAX_THEMES,
    THEME_MIN_SIZE,
    centre_languages,
    semantic_themes,
    theme_counts,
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


def test_errors_and_no_decision() -> None:
    with pytest.raises(ValueError):
        semantic_themes(np.eye(3), ["fr"])
    assert semantic_themes(np.zeros((0, 4)), []).count == 0


def test_the_number_of_themes_follows_the_number_of_decisions() -> None:
    assert list(theme_counts(20)) == [2]
    assert list(theme_counts(100)) == [2, 3, 4, 5]
    assert list(theme_counts(300)) == [4, 5, 6, 7, 8]
    assert theme_counts(10_000) == range(6, MAX_THEMES + 1)


@pytest.mark.parametrize("count", [8, 9, 12, 20, 29, 30, 31, 45])
def test_small_dossiers_have_a_map(count: int) -> None:
    rng = np.random.default_rng(count)
    layout = semantic_themes(rng.normal(size=(count, 32)), ["fr"] * count)
    assert layout.coordinates.shape == (count, 2)
    assert np.isfinite(layout.coordinates).all()
    assert 1 <= layout.count <= 3


def test_the_same_decision_many_times_is_one_theme() -> None:
    """Centring leaves nothing of identical vectors."""
    layout = semantic_themes(np.ones((40, 16)), ["fr"] * 40)
    assert np.isfinite(layout.coordinates).all()
    assert layout.count == 1


def test_a_tiny_theme_is_avoided() -> None:
    """Two decisions far from the rest do not make a theme of their own."""
    rng = np.random.default_rng(2)
    groups = np.repeat(np.eye(16)[:3], 40, axis=0)
    vectors = np.vstack([groups, np.eye(16)[[9, 9]]])
    vectors = vectors + rng.normal(size=vectors.shape) * 0.05
    layout = semantic_themes(vectors, ["fr"] * len(vectors))
    assert np.bincount(layout.themes).min() >= THEME_MIN_SIZE
