from __future__ import annotations

from lr_clustering import create_tfidf_matrix


def test_create_tfidf_matrix_returns_expected_shape() -> None:
    matrix, columns = create_tfidf_matrix(
        [
            "contrat bail",
            "bail locataire",
        ]
    )

    assert matrix.shape == (2, 3)
    assert set(columns) == {"bail", "contrat", "locataire"}


def test_dense_accepts_sparse_and_dense_features() -> None:
    import numpy as np

    from lr_clustering.core import dense

    sparse, _ = create_tfidf_matrix(["un deux", "deux trois"])
    assert dense(sparse).shape == (2, sparse.shape[1])
    assert dense([[1, 2], [3, 4]]).dtype == np.float64


def test_the_map_follows_the_vectors_not_the_words() -> None:
    """Two themes written in two languages: TF-IDF sees four vocabularies,
    the vectors two themes; the clusters follow the vectors."""
    import numpy as np

    from lr_clustering.core import PacMapHDBScan

    rng = np.random.default_rng(5)
    themes = np.array([[1.0] * 8 + [0.0] * 8, [0.0] * 8 + [1.0] * 8])
    vectors = np.vstack(
        [themes[i % 2] + rng.normal(0, 0.05, 16) for i in range(40)]
    )
    study = PacMapHDBScan(
        vectors,
        pacmap_n_components=2,
        hdbscan_min_cluster_size=5,
        hdbscan_min_samples=2,
    )
    study.evaluate()
    labels = study.clusterer.labels_
    even = {labels[i] for i in range(0, 40, 2)} - {-1}
    odd = {labels[i] for i in range(1, 40, 2)} - {-1}
    # Every cluster holds one theme: none mixes the two.
    assert even and odd and not even & odd


def test_cluster_corpuses_needs_one_vector_per_corpus() -> None:
    import numpy as np
    import pytest

    from lr_clustering import cluster_corpuses

    with pytest.raises(ValueError):
        cluster_corpuses(
            ["a b", "b c", "c d"],
            "s",
            "sqlite:///:memory:",
            number_trials=1,
            number_jobs=1,
            vectors=np.zeros((2, 4)),
        )
