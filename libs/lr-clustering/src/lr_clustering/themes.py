"""Themes of a set of decisions from one vector per decision.

A dossier's decisions are grouped by meaning, not by words: one embedding
per decision, each language's mean vector subtracted (the embeddings of a
multilingual model still sit apart by language, so French, German and
Italian decisions on one question would otherwise form three groups), a
layout reduced by PaCMAP, and density clusters (HDBSCAN) with parameters
that depend only on the number of decisions (the leaves of its cluster tree
when its usual selection gives too few themes, :func:`wanted_themes`). No hyperparameter search: on
the corpora of a dossier (tens to a few thousand decisions) the
size-dependent minimum cluster size gave stable themes in seconds, where the
former Optuna study over TF-IDF took minutes and split the map by language.

Every decision belongs to a theme: the points HDBSCAN leaves out join the
theme whose centre is nearest in the clustering space, so the lawyer never
sees an « unclassified » heap.
"""

from __future__ import annotations

from dataclasses import dataclass

import hdbscan
import numpy as np
import numpy.typing as npt
import pacmap

# The smallest theme: a share of the decisions, at least THEME_MIN_SIZE and
# at most THEME_MAX_SIZE (a theme of a large corpus need not hold hundreds of
# decisions to be one).
THEME_SIZE_SHARE = 0.05
THEME_MIN_SIZE = 4
THEME_MAX_SIZE = 40
# Dimensions the decisions are clustered in (the map itself is 2-D).
CLUSTER_DIMENSIONS = 8
# HDBSCAN's « excess of mass » selection keeps the most persistent clusters:
# on a dossier's decisions, all on one question, often one huge theme and a
# small one. Below this many themes per decisions (one per
# DECISIONS_PER_THEME, at most MAX_WANTED_THEMES), the leaves of its cluster
# tree are taken instead: on the production dossiers (about 300 decisions)
# 7 to 9 themes of 16 to 85 decisions, languages mixed, where « eom » gave 2.
DECISIONS_PER_THEME = 50
MAX_WANTED_THEMES = 6
# Fewer decisions than this: one theme, no clustering.
MIN_DECISIONS = 8
SEED = 5

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class ThemeLayout:
    """Where each decision sits on the map and which theme it belongs to.

    ``coordinates`` is ``n x 2``; ``themes`` gives each decision's theme,
    ``0`` to ``count - 1``, the largest theme first; ``centrality`` how
    typical of its theme a decision is (``0`` to ``1``, the cosine
    similarity to its theme's mean vector, rescaled).
    """

    coordinates: FloatArray
    themes: npt.NDArray[np.int64]
    centrality: FloatArray

    @property
    def count(self) -> int:
        """The number of themes."""
        return int(self.themes.max()) + 1 if len(self.themes) else 0


def centre_languages(vectors: FloatArray, languages: list[str]) -> FloatArray:
    """Subtract each language's mean vector, then scale to unit length.

    Parameters
    ----------
    vectors
        One embedding per decision.
    languages
        Each decision's language code (``""`` when unknown: its own group).

    Returns
    -------
    FloatArray
        The centred vectors, unit length (a zero vector stays zero).
    """
    centred = np.asarray(vectors, dtype=np.float64).copy()
    codes = np.asarray(languages, dtype=object)
    for language in set(languages):
        rows = codes == language
        centred[rows] -= centred[rows].mean(axis=0)
    norms = np.linalg.norm(centred, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return centred / norms


def min_theme_size(count: int) -> int:
    """The smallest theme for ``count`` decisions."""
    size = round(count * THEME_SIZE_SHARE)
    return int(min(THEME_MAX_SIZE, max(THEME_MIN_SIZE, size)))


def wanted_themes(count: int) -> int:
    """The fewest themes a map of ``count`` decisions should have before
    the finer selection is tried."""
    return int(min(MAX_WANTED_THEMES, max(2, count // DECISIONS_PER_THEME)))


def _cluster(
    space: FloatArray, size: int, method: str
) -> npt.NDArray[np.int64]:
    """HDBSCAN labels with the minimum theme ``size`` and ``method``."""
    clusterer = hdbscan.HDBSCAN(
        min_cluster_size=size,
        min_samples=max(2, size // 2),
        cluster_selection_method=method,
    )
    return clusterer.fit_predict(space).astype(np.int64)


def _reduce(vectors: FloatArray, dimensions: int) -> FloatArray:
    """PaCMAP to ``dimensions``, seeded."""
    neighbours = int(min(10, max(2, len(vectors) - 2)))
    reducer = pacmap.PaCMAP(
        n_components=dimensions,
        n_neighbors=neighbours,
        random_state=SEED,
        apply_pca=vectors.shape[1] > 100,
    )
    return np.asarray(
        reducer.fit_transform(vectors, init="pca"), dtype=np.float64
    )


def _ordered(labels: npt.NDArray[np.int64]) -> npt.NDArray[np.int64]:
    """Relabel themes ``0..k-1``, the largest first (then the first seen)."""
    values, counts = np.unique(labels, return_counts=True)
    order = sorted(
        zip(values, counts),
        key=lambda item: (-item[1], int(np.argmax(labels == item[0]))),
    )
    mapping = {int(value): rank for rank, (value, _) in enumerate(order)}
    return np.asarray([mapping[int(label)] for label in labels])


def _attach_noise(
    space: FloatArray, labels: npt.NDArray[np.int64]
) -> npt.NDArray[np.int64]:
    """Give the decisions HDBSCAN left out (``-1``) the theme whose centre
    is nearest; all of them one theme when HDBSCAN found none."""
    labels = labels.copy()
    kept = sorted({int(label) for label in labels if label >= 0})
    if not kept:
        return np.zeros(len(labels), dtype=np.int64)
    centres = np.stack([space[labels == label].mean(axis=0) for label in kept])
    for row in np.flatnonzero(labels < 0):
        distances = np.linalg.norm(centres - space[row], axis=1)
        labels[row] = kept[int(np.argmin(distances))]
    return labels


def _centrality(
    vectors: FloatArray, themes: npt.NDArray[np.int64]
) -> FloatArray:
    """Cosine similarity of each decision to its theme's mean, mapped to
    ``0..1`` within the theme (the most typical decision is 1)."""
    result = np.zeros(len(themes))
    for theme in np.unique(themes):
        rows = themes == theme
        centre = vectors[rows].mean(axis=0)
        norm = np.linalg.norm(centre) or 1.0
        similarity = vectors[rows] @ (centre / norm)
        low, high = similarity.min(), similarity.max()
        result[rows] = (similarity - low) / (high - low) if high > low else 1.0
    return result


def semantic_themes(vectors: FloatArray, languages: list[str]) -> ThemeLayout:
    """Lay out and group decisions by meaning.

    Parameters
    ----------
    vectors
        One embedding per decision (any multilingual model).
    languages
        Each decision's language code, for :func:`centre_languages`.

    Returns
    -------
    ThemeLayout
        Map coordinates, themes and centrality, seeded: the same vectors
        give the same map.

    Raises
    ------
    ValueError
        When ``vectors`` and ``languages`` differ in length.
    """
    vectors = np.asarray(vectors, dtype=np.float64)
    if len(vectors) != len(languages):
        raise ValueError("One language per vector is needed.")
    count = len(vectors)
    if count == 0:
        empty = np.zeros((0, 2))
        return ThemeLayout(empty, np.zeros(0, dtype=np.int64), np.zeros(0))
    centred = centre_languages(vectors, languages)
    if count < MIN_DECISIONS:
        rng = np.random.default_rng(SEED)
        coordinates = rng.normal(size=(count, 2))
        themes = np.zeros(count, dtype=np.int64)
        return ThemeLayout(coordinates, themes, _centrality(centred, themes))
    coordinates = _reduce(centred, 2)
    space = _reduce(centred, min(CLUSTER_DIMENSIONS, count - 2))
    size = min_theme_size(count)
    labels = _cluster(space, size, "eom")
    if len(set(labels.tolist()) - {-1}) < wanted_themes(count):
        leaves = _cluster(space, size, "leaf")
        if len(set(leaves.tolist()) - {-1}) > len(set(labels.tolist()) - {-1}):
            labels = leaves
    themes = _ordered(_attach_noise(space, labels))
    return ThemeLayout(coordinates, themes, _centrality(centred, themes))
