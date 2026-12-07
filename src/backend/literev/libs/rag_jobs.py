"""Admission rules for project RAG runs ("Ask the documents").

A run is started by ``POST /api/project-rags-by-project/<project_id>/``. These
helpers keep that view thin and enforce four rules:

- every document id must belong to the project (a client cannot pull another
  project's documents into its run);
- one active run per project (nested Celery fan-out was the cause of the
  thread storms reported on the old app);
- a completed run with the same question (case, spacing and trailing
  punctuation ignored) over the same documents is reused instead of re-run;
- the Celery task id is derived from the run id, so deleting a run can revoke
  its task.
"""

from __future__ import annotations

import logging
import re

from collections.abc import Iterable
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from literev.models import Document, Project, ProjectRAG

logger = logging.getLogger(__name__)

ACTIVE_RAG_STATUSES = (
    "in-progress",
    "questioning_documents",
    "generating_scores",
    "generating_summary",
    "generating_statistics",
    "tagging_considerations",
)

RAG_TASK_ID_PREFIX = "project-rag"

_SPACES = re.compile(r"\s+")
_TRAILING_PUNCTUATION = re.compile(r"[\s?!.…;:]+$")


class InvalidDocumentIds(ValueError):
    """The request's document ids are malformed or outside the project."""


def rag_task_id(project_rag_id: int) -> str:
    """
    Return the deterministic Celery task id of a RAG run.

    Parameters
    ----------
    project_rag_id : int
        The ``ProjectRAG`` primary key.

    Returns
    -------
    str
        ``project-rag-<id>``.
    """
    return f"{RAG_TASK_ID_PREFIX}-{project_rag_id}"


def normalize_rag_query(text: str) -> str:
    """
    Return the comparison key of a RAG question.

    Case, runs of whitespace (including non-breaking spaces) and trailing
    punctuation do not change the question: « Dans quel cas ? » and
    « dans quel cas » are the same run.

    Parameters
    ----------
    text : str
        The question as typed.

    Returns
    -------
    str
        Lower-cased, whitespace-collapsed text without trailing punctuation.
    """
    # \s also matches non-breaking and other Unicode spaces.
    collapsed = _SPACES.sub(" ", text).strip().lower()
    return _TRAILING_PUNCTUATION.sub("", collapsed)


def validate_document_ids(project: Project, document_ids: object) -> list[int]:
    """
    Return the request's document ids, de-duplicated, if all are the project's.

    Parameters
    ----------
    project : Project
        The project the run belongs to.
    document_ids : object
        The ``documents_ids`` value of the request body.

    Returns
    -------
    list[int]
        The ids in request order, without duplicates.

    Raises
    ------
    InvalidDocumentIds
        If the value is not a non-empty list of integers, or any id is not a
        document of ``project``.
    """
    if not isinstance(document_ids, list) or not document_ids:
        raise InvalidDocumentIds(
            "A non-empty list of document ids is required."
        )
    try:
        ids = list(
            dict.fromkeys(_as_int(document_id) for document_id in document_ids)
        )
    except (TypeError, ValueError) as exc:
        raise InvalidDocumentIds("Document ids must be integers.") from exc

    owned = set(
        Document.objects.filter(project=project, id__in=ids).values_list(
            "id", flat=True
        )
    )
    if len(owned) != len(ids):
        raise InvalidDocumentIds(
            "Every document must belong to the requested project."
        )
    return ids


def _as_int(value: object) -> int:
    """Return ``value`` as an int, refusing booleans and floats with decimals."""
    if isinstance(value, bool):
        raise TypeError("booleans are not document ids")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    raise ValueError(f"not a document id: {value!r}")


def active_run(project: Project) -> ProjectRAG | None:
    """
    Return the project's run still in progress, if any.

    A run older than ``RAG_ACTIVE_RUN_MAX_AGE_S`` no longer counts: its worker
    most likely died, and it must not block the project forever.

    Parameters
    ----------
    project : Project
        The project to look at.

    Returns
    -------
    ProjectRAG or None
        The newest active run, or ``None``.
    """
    max_age = timedelta(seconds=settings.RAG_ACTIVE_RUN_MAX_AGE_S)
    return (
        ProjectRAG.objects.filter(
            project=project,
            status__in=ACTIVE_RAG_STATUSES,
            created_at__gte=timezone.now() - max_age,
        )
        .order_by("-created_at")
        .first()
    )


def reusable_run(
    project: Project, query: str, document_ids: Iterable[int]
) -> ProjectRAG | None:
    """
    Return a completed run asking the same question of the same documents.

    Parameters
    ----------
    project : Project
        The project to look in.
    query : str
        The new question.
    document_ids : Iterable[int]
        The documents of the new run.

    Returns
    -------
    ProjectRAG or None
        The newest matching completed run, or ``None``.
    """
    wanted_query = normalize_rag_query(query)
    wanted_ids = set(document_ids)
    candidates = ProjectRAG.objects.filter(
        project=project, status="completed"
    ).order_by("-created_at")
    for run in candidates:
        if normalize_rag_query(run.query) != wanted_query:
            continue
        run_ids = set(run.documents.values_list("document_id", flat=True))
        if run_ids == wanted_ids:
            return run
    return None


def revoke_rag_task(project_rag_id: int) -> None:
    """
    Revoke the Celery task of a RAG run, best effort.

    A queued task never starts. The production worker uses the threads pool,
    which cannot kill a running task: that one stops at its next write, because
    its run no longer exists.

    Parameters
    ----------
    project_rag_id : int
        The ``ProjectRAG`` primary key.
    """
    from celery.result import AsyncResult

    try:
        AsyncResult(rag_task_id(project_rag_id)).revoke(terminate=True)
    except Exception as exc:  # broker down: deleting the run still succeeds
        logger.warning(
            "Could not revoke the task of RAG run #%s (%s).",
            project_rag_id,
            type(exc).__name__,
        )
