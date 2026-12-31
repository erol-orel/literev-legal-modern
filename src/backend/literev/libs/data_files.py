from __future__ import annotations

from typing import cast

import joblib

from django.conf import settings

from literev.models import Project


def get_es_scores(project: Project) -> dict[int, float]:
    """
    Loads saved elasticsearch scores.
    Parameters
    ----------
    project : Project object
        A project related with the elasticsearch scores.

    Returns
    -------
    dict[int, float]
        Dictionary with document_id as key and elasticsearch
        score as value for the project.
    """
    path = settings.ARTICLE_DATA / f"es_scores_project_{project.id}.pkl"

    if not path.exists():
        return {}

    scores = joblib.load(path)

    return cast(dict[int, float], scores)


def load_hdbscan_prob(project: Project) -> list[float]:
    """
    Loads saved hdbscan scores.
    Parameters
    ----------
    project : Project object
        A project related with the hdbscan scores.

    Returns
    -------
    list[str]
        List of saved hdbscan scores for the project.
    """
    path = settings.ARTICLE_DATA / f"hdbscan_scores_project_{project.id}.pkl"

    if not path.exists():
        return []

    scores = joblib.load(path)

    return list(scores)
