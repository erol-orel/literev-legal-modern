from __future__ import annotations

import logging

from typing import Optional, TypeAlias, Union, cast

import hdbscan
import joblib
import numpy as np
import numpy.typing as npt
import optuna
import pacmap
import pandas as pd
import scipy

from joblib import Parallel, delayed
from scipy.sparse import csr_matrix
from sklearn import metrics  # Unused cluster
from sklearn.feature_extraction.text import TfidfVectorizer

from lr_contracts import ClusteringRunResult

set_seed = 5

logger = logging.getLogger(__name__)

# What the map is built from: the TF-IDF matrix, or one dense vector per
# document (language-independent embeddings, for a corpus in several
# languages, where TF-IDF would split the map by language).
Features: TypeAlias = Union[csr_matrix, npt.NDArray[np.float64]]


def dense(features: Features) -> npt.NDArray[np.float64]:
    """The features as a dense array, for PaCMAP."""
    if scipy.sparse.issparse(features):
        return cast(
            npt.NDArray[np.float64], cast(csr_matrix, features).toarray()
        )
    return np.asarray(features, dtype=np.float64)


class PacMapHDBScan:
    matrix: Features
    pacmap_n_components: int
    pacmap_n_neighbors: Optional[int]
    pacmap_MN_ratio: float
    pacmap_FP_ratio: float
    pacmap_init: str
    pacmap_distance: str
    hdbscan_min_cluster_size: int
    hdbscan_min_samples: Optional[int]
    hdbscan_cluster_selection_method: str
    hdbscan_metric: str
    embedding: hdbscan.HDBSCAN
    clusterer: hdbscan.HDBSCAN
    score: float
    coherence: float
    col_len: int
    n_noise: int
    perc_noise: float

    def __init__(
        self,
        tf_idf: Features,
        pacmap_n_components: int = 2,
        pacmap_n_neighbors: Optional[int] = None,
        pacmap_MN_ratio: float = 0.5,
        pacmap_FP_ratio: float = 2.0,
        pacmap_init: str = "random",
        pacmap_distance: str = "angular",
        hdbscan_min_cluster_size: int = 5,
        hdbscan_min_samples: Optional[int] = None,
        hdbscan_cluster_selection_method: str = "leaf",
        hdbscan_metric: str = "cosine",
    ) -> None:
        self.matrix = tf_idf

        self.pacmap_n_components = pacmap_n_components
        self.pacmap_n_neighbors = pacmap_n_neighbors
        self.pacmap_MN_ratio = pacmap_MN_ratio
        self.pacmap_FP_ratio = pacmap_FP_ratio
        self.pacmap_init = pacmap_init
        self.pacmap_distance = pacmap_distance

        self.hdbscan_min_cluster_size = hdbscan_min_cluster_size
        self.hdbscan_min_samples = hdbscan_min_samples
        self.hdbscan_cluster_selection_method = (
            hdbscan_cluster_selection_method
        )
        self.hdbscan_metric = hdbscan_metric

    def evaluate(self) -> float:
        self._project_with_pacmap_and_cluster()
        self._compute_coherence_value()
        self._print_results()
        return self.score  # , self.coherence

    def _project_with_pacmap_and_cluster(self) -> None:
        np.random.seed(set_seed)  # WORKAROUND check seed for randomness

        self.embedding = pacmap.PaCMAP(
            random_state=set_seed,  # WORKAROUND check seed for randomness
            n_components=self.pacmap_n_components,
            n_neighbors=self.pacmap_n_neighbors,
            MN_ratio=self.pacmap_MN_ratio,
            FP_ratio=self.pacmap_FP_ratio,
            distance=self.pacmap_distance,
            apply_pca=False,
        ).fit_transform(dense(self.matrix), init=self.pacmap_init)

        self.clusterer = hdbscan.HDBSCAN(
            min_cluster_size=self.hdbscan_min_cluster_size,
            min_samples=self.hdbscan_min_samples,
            metric=self.hdbscan_metric,
            gen_min_span_tree=True,
            algorithm="generic",
            cluster_selection_method=self.hdbscan_cluster_selection_method,
            approx_min_span_tree=False,
            allow_single_cluster=True,
            prediction_data=False,
        ).fit(csr_matrix(self.embedding, dtype=np.float64))

        self.col_len = len(set(self.clusterer.labels_)) - (
            1 if -1 in self.clusterer.labels_ else 0
        )
        self.n_noise = list(self.clusterer.labels_).count(-1)
        self.perc_noise = (self.n_noise / self.matrix.shape[0]) * 100

    def _compute_coherence_value(self) -> None:
        try:
            self.coherence = metrics.silhouette_score(
                self.embedding,
                self.clusterer.labels_,
                metric="cosine",
            )
        except ValueError as e:
            logging.warning(e)
            self.coherence = -1

        self.score = self.clusterer.relative_validity_

    def _print_results(self) -> None:
        logging.info("Number of clusters: %d" % self.col_len)
        logging.info("Number of noise points: %d" % self.n_noise)
        logging.info("Percentage of noise points: %0.1f" % self.perc_noise)
        logging.info("Silhouette Coefficient: %0.3f" % self.coherence)
        logging.info("DBCV Score: %0.3f" % self.score)


# On dense vectors, the smallest cluster HDBSCAN may keep is at most this
# share of the corpus, and PaCMAP reduces to at most DENSE_MAX_COMPONENTS:
# with the TF-IDF search space (up to half the corpus) the DBCV score
# preferred two clusters for 287 decisions; capped at a tenth it found
# seven themes (a research's analysis, 2026-12-16).
DENSE_MIN_SIZE_SHARE = 0.1
DENSE_MAX_COMPONENTS = 50


class Objective:
    tf_idf: Features

    def __init__(self, tf_idf: Features) -> None:
        self.tf_idf = tf_idf

    def __call__(self, trial: optuna.trial.Trial) -> float:
        tf_idf = self.tf_idf
        rows = tf_idf.shape[0]
        is_dense = not scipy.sparse.issparse(tf_idf)
        pacmap_n_components = trial.suggest_int(
            "pacmap_n_components",
            2,
            min(
                min(rows, tf_idf.shape[1]),
                DENSE_MAX_COMPONENTS if is_dense else 400,
            ),
        )
        pacmap_FP_ratio = trial.suggest_float(
            "pacmap_FP_ratio", 2, max(min(round(rows / 20), 20), 3)
        )

        size_cap = (
            max(5, round(rows * DENSE_MIN_SIZE_SHARE))
            if is_dense
            else round(rows / 2) - 1
        )
        hdbscan_min_cluster_size = trial.suggest_int(
            "hdbscan_min_cluster_size", 2 if not is_dense else 3, size_cap
        )
        hdbscan_min_samples = trial.suggest_int(
            "hdbscan_min_samples", 2, size_cap
        )

        study = PacMapHDBScan(
            tf_idf,
            pacmap_n_components=pacmap_n_components,
            pacmap_FP_ratio=pacmap_FP_ratio,
            hdbscan_min_cluster_size=hdbscan_min_cluster_size,
            hdbscan_min_samples=hdbscan_min_samples,
        )

        return_data = study.evaluate()

        return return_data


def retrieve_best_study(
    tf_idf: Features, study: optuna.study.Study
) -> hdbscan.HDBSCAN:
    best_study = PacMapHDBScan(
        tf_idf,
        pacmap_n_components=study.best_trials[0].params["pacmap_n_components"],
        pacmap_FP_ratio=study.best_trials[0].params["pacmap_FP_ratio"],
        hdbscan_min_cluster_size=study.best_trials[0].params[
            "hdbscan_min_cluster_size"
        ],
        hdbscan_min_samples=study.best_trials[0].params["hdbscan_min_samples"],
    )

    best_study.evaluate()

    # note: type is None and I am afraid that it will be a problem. Hence the
    #       exact formulation with the log10
    #       research.number_neighbour = best_study.pacmap_n_neighbors

    if tf_idf.shape[0] <= 10000:
        number_neighbour = 10
    else:
        number_neighbour = round(10 + 15 * (np.log10(tf_idf.shape[0]) - 4))

    best_study_clusterer = best_study.clusterer

    return best_study_clusterer, best_study.score, number_neighbour


def pacmap_default(tf_idf: Features) -> npt.NDArray[np.float64]:
    np.random.seed(set_seed)

    # For random seed check if is needed to set for numpy as well
    # documentation https://pypi.org/project/pacmap/
    # Setting the random_state will affect the numpy random seed
    # in your local environment. However, you may still get
    # different results even if the random_state parameter
    # is set to be the same. This is because numba
    # parallelization makes some of the functions
    # undeterministic. That being said, fixing the
    # random state will always give you the same set
    # of pairs and initialization, which ensure the difference is minimal.

    # https://github.com/YingfanWang/PaCMAP/issues/7#issuecomment-838863998
    # if not tf_idf.shape[0] > 10:
    #     # note: not enough data, using PCA instead
    #     embedding_2d_pca = PCA(
    #         n_components=2, copy="FALSE", random_state=set_seed
    #     )
    #     return cast(
    #         npt.NDArray[np.float64],
    #         embedding_2d_pca.fit_transform(tf_idf.toarray()),
    #     )

    embedding_2d_pacmap = pacmap.PaCMAP(
        n_components=2,
        n_neighbors=None,
        MN_ratio=0.5,
        FP_ratio=2.0,
        random_state=set_seed,
        distance="angular",
        apply_pca=False,
        verbose=False,
    )

    return cast(
        npt.NDArray[np.float64],
        embedding_2d_pacmap.fit_transform(dense(tf_idf), init="random"),
    )


def create_tfidf_matrix(
    corpuses: list[str],
) -> tuple[scipy.sparse.csr_matrix, pd.DataFrame]:
    """
    Creates a tfidf matrix and tf_idf sorted dataframe,
    given a list of corpuses.

    Parameters
    ----------
    corpuses : list[str]
        A list of corpuses.

    Return
    ------
    tf_idf : scipy.sparse.csr_matrix
        A tf-idf matrix
    tf_idf_sorted : Dataframe
        A sroted tf-idf matrix.
    """

    try:
        tfidfVectorizer = TfidfVectorizer()
    except Exception as e:
        logging.warning("error tfidfvectorizer")
        logging.warning(e)
    try:
        tf_idf = tfidfVectorizer.fit_transform(corpuses)
    except Exception as e:
        logging.warning("error tfidfvectorizer fitting")
        logging.warning(e)

    columns_name = tfidfVectorizer.get_feature_names_out()

    return tf_idf, columns_name


def optimize(
    objective: Objective, n_trials: int, storage: str, name: str
) -> None:
    """
    Execute the optimization process for a given study.

    Parameters
    ----------
    objective : Objective
        The objective function to optimize.
    n_trials : int
        The number of trials to perform.
    storage : str
        The storage URL for Optuna.
    name : str
        The name of the Optuna study.
    """
    try:
        study = optuna.load_study(study_name=name, storage=storage)
        study.optimize(
            objective,
            gc_after_trial=True,
            catch=(AttributeError, ValueError),
            n_trials=n_trials,
            callbacks=[optuna_logging_callback],  # Adding a logging callback
        )
    except Exception as e:
        logger.error(f"Optimization failed for {name}: {e}")
        raise


def optuna_logging_callback(
    study: optuna.study.Study, trial: optuna.trial.FrozenTrial
) -> None:
    """
    Logging callback for Optuna study optimization.

    Parameters
    ----------
    study : optuna.study.Study
        The study to which the trial belongs.
    trial : optuna.trial.FrozenTrial
        The trial that just completed or failed.
    """
    if trial.state == optuna.trial.TrialState.COMPLETE:
        logger.info(f"Trial completed: {trial.number}")
    else:
        logger.warning(f"Trial {trial.number} failed: {trial.state}")


def cluster_corpuses(
    corpuses: list[str],
    study_name: str,
    storage: str,
    number_trials: int = 30,
    number_jobs: int = 2,
    vectors: npt.NDArray[np.float64] | None = None,
) -> ClusteringRunResult:
    """
    Cluster corpuses and and optimize them. return parameters
    to create a 2D plot.

    Parameters
    ----------
    study_name : str
        A name of a study this name will be used to identfy the study in db.
    storage : str
        Credential to write in DB for letting optuna optimize using db.
    n_trials : int
        The number of trials to perform.
    number_jobs : int
        The number of cores to use for optuna optimization.
    vectors : numpy.ndarray, optional
        One dense vector per corpus, in order: the map and the clusters are
        built from them instead of the TF-IDF matrix (which still gives the
        clusters' keywords). Language-independent embeddings keep a corpus
        in several languages from being split by language.
    """

    tf_idf, columns_name = create_tfidf_matrix(corpuses)
    features: Features = tf_idf
    if vectors is not None:
        features = np.asarray(vectors, dtype=np.float64)
        if features.shape[0] != tf_idf.shape[0]:
            raise ValueError("One vector per corpus is needed.")

    objective = Objective(features)

    study = optuna.create_study(
        study_name=study_name,
        storage=storage,
        direction="maximize",
        load_if_exists=True,
    )

    try:
        # Since we are n_jobs = 1 we are using one core this
        # piece of code is running all trials at once
        n_trials = number_trials
        n_jobs = number_jobs
        n_trials_per_job = int(n_trials / n_jobs)

        with joblib.parallel_backend("threading", n_jobs=n_jobs):
            Parallel()(
                [
                    delayed(optimize)(
                        objective, n_trials_per_job, storage, study_name
                    )
                    for _ in range(n_jobs)
                ]
            )
    except Exception as e:
        logger.error(f"Failed during optimization: {e}")
        raise

    if study.trials_dataframe().empty:
        logger.error("No trials were completed successfully.")
        raise ValueError("Optimization failed: No trials completed.")

    best_study_clusterer, best_score, number_neighbour = retrieve_best_study(
        features, study
    )

    embedding_2d_array = pacmap_default(features)

    return ClusteringRunResult(
        embedding_2d_array=embedding_2d_array,
        clusterer=best_study_clusterer,
        tf_idf=tf_idf,
        columns_name=columns_name,
        best_score=best_score,
        number_neighbour=number_neighbour,
    )
