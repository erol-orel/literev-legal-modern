"""Themes of a set of decisions from one vector per decision.

A dossier's decisions are grouped by meaning, not by words: one embedding
per decision, each language's mean vector subtracted (the embeddings of a
multilingual model still sit apart by language, so French, German and
Italian decisions on one question would otherwise form three groups), a
layout reduced by UMAP, and k-means, the number of themes chosen by the
silhouette of the embeddings themselves.

Every decision belongs to a theme by construction, so the lawyer never sees
an « unclassified » heap. Measured on the production dossiers against PaCMAP
and HDBSCAN (ADR 0013).
"""

from __future__ import annotations

import math

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import umap

from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import silhouette_score

# Dimensions the decisions are clustered in (the map itself is 2-D).
CLUSTER_DIMENSIONS = 8
# Above LARGE decisions the vectors are cut to their main components first:
# twice as fast on 1,700 decisions. Not below: on dossiers of 300 it cost a
# little of the themes' quality.
LARGE = 1000
MAIN_COMPONENTS = 100
# Neighbours UMAP links each decision to.
NEIGHBOURS = 15
# Fewer decisions than this are clustered on their vectors: UMAP needs more
# neighbours than they have.
MIN_REDUCED = 30
# The most themes a map shows.
MAX_THEMES = 12
# A theme of fewer decisions says little: a number of themes giving one is
# taken only when every number does.
THEME_MIN_SIZE = 4
# Decisions the silhouette is measured on, at most (its cost is quadratic).
SILHOUETTE_SAMPLE = 2000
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


def theme_counts(count: int) -> range:
    """The numbers of themes tried for ``count`` decisions: 2 for a few
    dozen, 4 to 8 for three hundred, 6 to 12 for a thousand and more."""
    most = min(MAX_THEMES, max(2, int(math.sqrt(count) / 2)))
    return range(max(2, most // 2), most + 1)


def _reduce(vectors: FloatArray, dimensions: int) -> FloatArray:
    """UMAP to ``dimensions``, seeded; packed tight to cluster, looser for
    the map."""
    reducer = umap.UMAP(
        n_components=dimensions,
        n_neighbors=min(NEIGHBOURS, len(vectors) - 1),
        min_dist=0.1 if dimensions == 2 else 0.0,
        metric="cosine",
        # The spectral start needs more points than dimensions to spare.
        init="spectral" if len(vectors) >= MIN_REDUCED else "random",
        random_state=SEED,
        n_jobs=1,
    )
    return np.asarray(reducer.fit_transform(vectors), dtype=np.float64)


def _cluster(vectors: FloatArray, space: FloatArray) -> npt.NDArray[np.int64]:
    """k-means in ``space``, with the number of themes that sets the
    decisions apart best in their full ``vectors``; one theme when none
    does."""
    best = np.zeros(len(vectors), dtype=np.int64)
    best_score = (False, -math.inf)
    for number in theme_counts(len(vectors)):
        labels = KMeans(number, n_init=10, random_state=SEED).fit_predict(
            space
        )
        sizes = np.bincount(labels)
        if np.count_nonzero(sizes) < 2:  # the same decision over and over
            continue
        silhouette = float(
            silhouette_score(
                vectors,
                labels,
                metric="cosine",
                sample_size=min(SILHOUETTE_SAMPLE, len(vectors)),
                random_state=SEED,
            )
        )
        if silhouette <= 0:  # nothing sets these groups apart
            continue
        score = (bool(sizes[sizes > 0].min() >= THEME_MIN_SIZE), silhouette)
        if score > best_score:
            best, best_score = labels.astype(np.int64), score
    return best


def _ordered(labels: npt.NDArray[np.int64]) -> npt.NDArray[np.int64]:
    """Relabel themes ``0..k-1``, the largest first (then the first seen)."""
    values, counts = np.unique(labels, return_counts=True)
    order = sorted(
        zip(values, counts),
        key=lambda item: (-item[1], int(np.argmax(labels == item[0]))),
    )
    mapping = {int(value): rank for rank, (value, _) in enumerate(order)}
    return np.asarray([mapping[int(label)] for label in labels])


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
    main = centred
    if count > LARGE and centred.shape[1] > MAIN_COMPONENTS:
        main = PCA(MAIN_COMPONENTS, random_state=SEED).fit_transform(centred)
    coordinates = _reduce(main, 2)
    space = (
        _reduce(main, CLUSTER_DIMENSIONS) if count >= MIN_REDUCED else centred
    )
    themes = _ordered(_cluster(centred, space))
    return ThemeLayout(coordinates, themes, _centrality(centred, themes))
