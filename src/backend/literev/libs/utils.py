import datetime
import logging
import os

from typing import Any

import joblib

from django.conf import settings
from elasticsearch import ApiError, TransportError

from literev.libs.collectors import ElasticSearchCollector
from literev.libs.sources import source_info
from literev.models import Project
from lr_query import process_search_query_elasticsearch


class SearchUnavailable(Exception):
    """The decisions of a source could not be counted (HTTP 503)."""

    def __init__(self, index_name: str) -> None:
        info = source_info(index_name)
        super().__init__(
            "The case-law search could not count the decisions of "
            f"« {info.label if info else index_name} ». Try again in a "
            "moment, or leave this source out."
        )


def is_corpus_project(project: Project) -> bool:
    """Whether ``project`` processes whole sources, shared with every user.

    Only a staff member can start one: the search API refuses the corpus
    query from anyone else, and a project another user created with that
    query (before the check existed) stays private.
    """
    return (
        project.query == settings.PROCESS_ALL_CORPUS_QUERY
        and project.user is not None
        and project.user.is_staff
    )


def get_shared_projects_ids() -> list[int]:
    """Ids of the corpus projects, which every user may read."""
    return list(
        Project.objects.filter(
            query=settings.PROCESS_ALL_CORPUS_QUERY, user__is_staff=True
        ).values_list("id", flat=True)
    )


def update_task_code(project: Project, task_code: str | None) -> None:
    """Record the Celery task running ``project``'s pipeline step (none
    when the step runs outside Celery).

    A filtered ``UPDATE``: a project deleted while its pipeline runs is
    never inserted again (``save()`` would).
    """
    project.actual_task_code = task_code or ""
    Project.objects.filter(pk=project.pk).update(
        actual_task_code=project.actual_task_code
    )


def get_number_documents(
    index_name: str,
    query: str,
    range_begin_date: datetime.date,
    range_end_date: datetime.date,
    client: Any | None = None,
) -> int:
    """Count the documents of ``index_name`` matching ``query``.

    ``client`` lets a caller that counts several indexes reuse one
    Elasticsearch client.

    Raises
    ------
    SearchUnavailable
        When Elasticsearch cannot count them.
    """
    es_collector = ElasticSearchCollector(index_name=index_name, client=client)
    try:
        return es_collector.get_max_documents(
            query, range_begin_date, range_end_date
        )
    except (ApiError, TransportError) as error:
        raise _count_failed(index_name, error) from error


def _count_failed(index_name: str, error: Exception) -> SearchUnavailable:
    # The type only: the message of an API error can hold the query.
    logging.warning(
        "Counting the decisions of %s failed (%s).",
        index_name,
        type(error).__name__,
    )
    return SearchUnavailable(index_name)


# Languages the project pipeline discards: preprocessing handles French,
# German and Italian only (see ``lr_preprocessing.utils``), so the ECHR's
# English texts are neither clustered nor analysed.
UNSUPPORTED_PIPELINE_LANGUAGES = ("en",)


def get_number_unsupported_language_documents(
    index_name: str,
    query: str,
    range_begin_date: datetime.date,
    range_end_date: datetime.date,
    client: Any | None = None,
) -> int:
    """Count the matching documents the project pipeline cannot process.

    Parameters
    ----------
    index_name : str
        Elasticsearch index (source key).
    query : str
        Boolean search query.
    range_begin_date, range_end_date : datetime.date
        Decision date range.
    client : elasticsearch.Elasticsearch, optional
        Client to reuse across several counts.

    Returns
    -------
    int
        Matching documents whose ``language`` is one of
        :data:`UNSUPPORTED_PIPELINE_LANGUAGES`.

    Raises
    ------
    SearchUnavailable
        When Elasticsearch cannot count them.
    """
    es_collector = ElasticSearchCollector(index_name=index_name, client=client)
    es_query = process_search_query_elasticsearch(
        search_query=query,
        start_date=range_begin_date,
        end_date=range_end_date,
    )
    es_query["query"]["bool"]["filter"].append(
        {"terms": {"language": list(UNSUPPORTED_PIPELINE_LANGUAGES)}}
    )
    try:
        response = es_collector.es.count(index=index_name, body=es_query)
    except (ApiError, TransportError) as error:
        raise _count_failed(index_name, error) from error
    return int(response["count"])


def get_es_scores_id(project_id: int) -> dict[int, str]:
    """
    Loads saved elasticsearch scores.
    Parameters
    ----------
    project_id : int
        A project id related with the elasticsearch scores.

    Returns
    -------
    dict[int, str]
        Dictionary with document_id as key and elasticsearch
        score as value for the project.
    """
    path = settings.ARTICLE_DATA / f"es_scores_project_{project_id}.pkl"

    if not path.exists():
        return {}

    scores = joblib.load(path)

    return scores


def update_es_scores_file(
    old_project_id: int,
    new_project_id: int,
    pair_document_id: list[tuple[int, int]],
) -> None:
    """
    Updates the elastic search scores for the new project taking scores from the old project
    which are being updated in the new project.

    Parameters
    ----------
    old_project_id : int
        The ID of the project for which documents are being updated.
    new_project_id : int
        The ID of the project which will be the updated version for old project
        and will fetch new documents.
    pair_document_id : list[tuple[int, int]]
        list of tuples containing the old document ids and new document ids

    """

    old_scores_dict = get_es_scores_id(old_project_id)
    new_scores_dict = get_es_scores_id(new_project_id)

    if old_scores_dict and new_scores_dict:
        copy_scores_dict = {}

        for pair in pair_document_id:
            copy_scores_dict[pair[1]] = old_scores_dict[pair[0]]

        new_scores_dict.update(copy_scores_dict)

        joblib.dump(
            new_scores_dict,
            settings.ARTICLE_DATA / f"es_scores_project_{new_project_id}.pkl",
        )

    else:
        path = (
            settings.ARTICLE_DATA / f"es_scores_project_{new_project_id}.pkl"
        )

        if os.path.isfile(path):
            os.remove(path)
