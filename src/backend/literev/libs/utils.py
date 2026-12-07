import datetime
import logging
import os

from typing import Any, cast

import joblib
import psycopg2

from django.conf import settings

from literev.libs.collectors import ElasticSearchCollector, MetaData
from literev.libs.pipeline import create_document_db
from literev.models import Project
from lr_query import process_search_query_elasticsearch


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


def update_task_code(project: Project, task_code) -> None:
    project.actual_task_code = task_code
    project.save()


def get_study_name(project: Project) -> str:
    """
    Constructs the project study name.

    It is used for optuna optimization.

    Returns
    -------
    str
        A string which is study name related with the project.
    """

    return f"study_{project.id}"


def get_database_uri() -> str:
    """
    Constructs the database URI from environment variables.
    the database is expected to be used by optuna library in optimization.

    Returns
    -------
    str
        A string representing the PostgreSQL database URI.
    """

    db = settings.DATABASES["default"]
    return f"postgresql://{db['USER']}:{db['PASSWORD']}@{db['HOST']}:{db['PORT']}/{db['NAME']}"


def get_optuna_storage_uri() -> str:
    """
    Builds the Optuna (SQLAlchemy) storage URL of the project database.

    The psycopg2 driver is named explicitly: from SQLAlchemy 2.1 a bare
    ``postgresql://`` URL selects psycopg 3, which is not installed.

    Returns
    -------
    str
        A ``postgresql+psycopg2://`` URL for the default database.
    """
    return get_database_uri().replace(
        "postgresql://", "postgresql+psycopg2://", 1
    )


def count_trials(project: Project) -> int:
    """
    Counts the trials for project from optuna database.

    Returns
    -------
    counter : int
        A number of trials made for project.
    """
    try:
        database_uri = get_database_uri()
        conn = psycopg2.connect(database_uri)
        cursor = conn.cursor()
        study_name_research = get_study_name(project)

        cursor.execute(
            f"SELECT study_id FROM studies WHERE study_name='{study_name_research}';"
        )

        study_id = cursor.fetchone()[0]

        cursor.execute(
            f"SELECT count(*) FROM trials WHERE study_id={study_id} AND state='COMPLETE';"
        )

        counter = cast(int, cursor.fetchone()[0])

        conn.close()

    except TypeError:
        counter = 0
    except psycopg2.Error:
        # No Optuna tables yet (nothing clustered on this database) or the
        # database is unreachable: report no trials rather than failing the
        # running-projects list.
        logging.exception("Could not count Optuna trials for %s", project.pk)
        counter = 0

    return counter


def get_number_documents(
    index_name: str,
    query: str,
    range_begin_date: datetime.date,
    range_end_date: datetime.date,
    client: Any | None = None,
) -> int:
    """Count the documents of ``index_name`` matching ``query``.

    ``client`` lets a caller that counts several indexes reuse one
    Elasticsearch client; 0 when the count fails.
    """
    es_collector = ElasticSearchCollector(index_name=index_name, client=client)
    result = 0
    try:
        result += es_collector.get_max_documents(
            query, range_begin_date, range_end_date
        )
    except Exception as e:
        logging.warning(e)

    return result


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
        :data:`UNSUPPORTED_PIPELINE_LANGUAGES`; 0 when the count fails.
    """
    es_collector = ElasticSearchCollector(index_name=index_name, client=client)
    try:
        es_query = process_search_query_elasticsearch(
            search_query=query,
            start_date=range_begin_date,
            end_date=range_end_date,
        )
        es_query["query"]["bool"]["filter"].append(
            {"terms": {"language": list(UNSUPPORTED_PIPELINE_LANGUAGES)}}
        )
        response = es_collector.es.count(index=index_name, body=es_query)
        return int(response["count"])
    except Exception as e:
        logging.warning(e)
        return 0


def save_documents_to_db(project: Project, documents: list[MetaData]) -> None:
    """
    Saves a list of documents into the database for a specific project.

    Parameters
    ----------
    project : Project
        The project for which documents are saved.
    documents : list[MetaData]
        A list of metadata objects representing the documents to be saved.
    """
    es_scores_dict = {}
    for document in documents:
        try:
            new_project_id = create_document_db(project, document)
            es_scores_dict[new_project_id] = document.es_score
        except Exception as e:
            logging.error(
                f"Failed to save document ID: {document.doc_id} - {e}"
            )
    # Saving elastic search scores
    joblib.dump(
        es_scores_dict,
        settings.ARTICLE_DATA / f"es_scores_project_{project.id}.pkl",
    )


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
