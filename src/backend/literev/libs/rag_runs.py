"""Starting, listing and stopping the RAG runs of a project.

A RAG run (``ProjectRAG``) asks one question to documents of one project.
This module keeps these rules in one place:

- a run only reads documents of its own project;
- a completed run that asked the same question (case, spacing and trailing
  punctuation aside) of the same documents is reused, not run again, unless
  a model call of it failed (:data:`INCOMPLETE_KEY`): it is then asked again;
- a project has at most one run in progress at a time; a run whose task
  could not be queued is marked failed at once;
- a deleted run stops: its queued Celery task is revoked and a task that
  is already running stops at its next database write (``rag_answers`` saves
  the run with ``force_update``, so a deleted run is never re-created).
"""

from __future__ import annotations

import json
import logging
import re

from collections.abc import Iterable
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from literev.libs.dossier_sharing import owner_ids
from literev.libs.utils import get_shared_projects_ids
from literev.models import (
    Document,
    Project,
    ProjectDocumentRAG,
    ProjectRAG,
    User,
)

logger = logging.getLogger(__name__)

FINISHED_RAG_STATUSES = ("completed", "failed")
# The answer a document gets when its model call failed (``rag_answers``).
ANSWER_ERROR = "Error generating response"
# Set in a run's ``summary_answer`` when one of its model calls failed (a
# document's answer or the summary): the run is shown, never reused.
INCOMPLETE_KEY = "incomplete"
_TASK_ID_PREFIX = "project-rag-"
_DIGITS = re.compile(r"[0-9]+")
_SPACES = re.compile(r"\s+")
_TRAILING_PUNCTUATION = re.compile(r"[\s?!.…;:]+$")


class RagRunConflict(Exception):
    """The project already has a run in progress."""

    def __init__(self, run: ProjectRAG) -> None:
        super().__init__(f"RAG run {run.id} is in progress.")
        self.run = run


def rag_task_id(rag_id: int) -> str:
    """Return the Celery task id of a run, so a deletion can revoke it.

    Parameters
    ----------
    rag_id : int
        The ``ProjectRAG`` id.

    Returns
    -------
    str
        The task id the run's Celery task is queued under.
    """
    return f"{_TASK_ID_PREFIX}{rag_id}"


def accessible_rag_runs(user: User) -> QuerySet[ProjectRAG]:
    """Return the runs of the user's own projects, of the projects of the
    users sharing their dossiers with them, and of shared projects.

    Parameters
    ----------
    user : User
        The signed-in user.

    Returns
    -------
    QuerySet[ProjectRAG]
        The runs the user may read.
    """
    return ProjectRAG.objects.filter(
        Q(project__user_id__in=owner_ids(user))
        | Q(project_id__in=get_shared_projects_ids())
    )


def accessible_rag_answers(user: User) -> QuerySet[ProjectDocumentRAG]:
    """Return the per-document answers of the runs the user may read.

    Parameters
    ----------
    user : User
        The signed-in user.

    Returns
    -------
    QuerySet[ProjectDocumentRAG]
        The answers the user may read.
    """
    return ProjectDocumentRAG.objects.select_related("document").filter(
        project_rag__in=accessible_rag_runs(user)
    )


def parse_document_ids(raw: object) -> list[int] | None:
    """Return the de-duplicated document ids of a request, in order.

    Parameters
    ----------
    raw : object
        The ``documents_ids`` value of the request body.

    Returns
    -------
    list[int] | None
        The ids, or ``None`` when the value is not a non-empty list of
        positive integers (digit strings are accepted).
    """
    if not isinstance(raw, list) or not raw:
        return None
    ids: list[int] = []
    for value in raw:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            number = value
        elif isinstance(value, str) and _DIGITS.fullmatch(value.strip()):
            number = int(value.strip())
        else:
            return None
        if number <= 0:
            return None
        ids.append(number)
    return list(dict.fromkeys(ids))


def documents_belong_to(project: Project, document_ids: Iterable[int]) -> bool:
    """Tell whether every document id is a document of the project.

    Parameters
    ----------
    project : Project
        The project the run is asked on.
    document_ids : Iterable[int]
        Distinct document ids.

    Returns
    -------
    bool
        ``True`` when all of them belong to the project.
    """
    ids = set(document_ids)
    found = Document.objects.filter(project=project, id__in=ids).count()
    return found == len(ids)


def normalize_rag_query(text: str) -> str:
    """Return the comparison key of a RAG question.

    Case, runs of whitespace (non-breaking spaces included) and trailing
    punctuation do not change the question: « Dans quel cas ? » and
    « dans quel cas » are the same.

    Parameters
    ----------
    text : str
        The question as typed.

    Returns
    -------
    str
        Lower-cased, whitespace-collapsed text without trailing punctuation.
    """
    collapsed = _SPACES.sub(" ", text).strip().lower()
    return _TRAILING_PUNCTUATION.sub("", collapsed)


def reusable_rag_run(
    project: Project, query: str, document_ids: Iterable[int]
) -> ProjectRAG | None:
    """Return a completed run that asked the same question of the same documents.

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
    ProjectRAG | None
        The newest matching completed run, or ``None``.
    """
    wanted_query = normalize_rag_query(query)
    wanted_ids = set(document_ids)
    candidates = ProjectRAG.objects.filter(
        project=project, status="completed"
    ).order_by("-created_at", "-id")
    for run in candidates:
        if normalize_rag_query(run.query) != wanted_query:
            continue
        if run_is_incomplete(run):
            continue
        answered = set(run.documents.values_list("document_id", flat=True))
        if answered == wanted_ids:
            return run
    return None


def run_is_incomplete(run: ProjectRAG) -> bool:
    """Whether a model call of ``run`` failed, so its answers are not all
    there is to know.

    Parameters
    ----------
    run : ProjectRAG
        A finished run.

    Returns
    -------
    bool
        ``True`` when its summary is marked :data:`INCOMPLETE_KEY` or
        unreadable, or a document's answer is :data:`ANSWER_ERROR`.
    """
    try:
        summary = json.loads(run.summary_answer or "{}")
    except ValueError:
        return True
    if isinstance(summary, dict) and summary.get(INCOMPLETE_KEY):
        return True
    return run.documents.filter(answer__istartswith=ANSWER_ERROR).exists()


def fail_stale_rag_runs(project: Project) -> int:
    """Mark failed the project's runs in progress for too long.

    The limit is ``RAG_ACTIVE_RUN_MAX_AGE_S`` (default six hours).

    Parameters
    ----------
    project : Project
        The project whose runs are checked.

    Returns
    -------
    int
        The number of runs marked failed.
    """
    # A run still in progress this long after it was created is taken to
    # have lost its worker (container restart, killed task).
    cutoff = timezone.now() - timedelta(
        seconds=settings.RAG_ACTIVE_RUN_MAX_AGE_S
    )
    stale = (
        ProjectRAG.objects.filter(project=project, created_at__lt=cutoff)
        .exclude(status__in=FINISHED_RAG_STATUSES)
        .update(status="failed")
    )
    if stale:
        logger.warning(
            "Marked %s stale RAG run(s) of project %s failed.",
            stale,
            project.id,
        )
    return stale


def active_rag_run(project: Project) -> ProjectRAG | None:
    """Return the project's run in progress, if any.

    Parameters
    ----------
    project : Project
        The project.

    Returns
    -------
    ProjectRAG | None
        The newest run that is neither completed nor failed.
    """
    return (
        ProjectRAG.objects.filter(project=project)
        .exclude(status__in=FINISHED_RAG_STATUSES)
        .order_by("-created_at", "-id")
        .first()
    )


def start_rag_run(
    project: Project, query: str, document_ids: list[int], user: User
) -> ProjectRAG:
    """Create a run and queue its Celery task once the row is committed.

    Parameters
    ----------
    project : Project
        The project, already checked for access.
    query : str
        The question.
    document_ids : list[int]
        Documents of the project, already checked with
        :func:`documents_belong_to`.
    user : User
        Who asks: with the project's owner, the only one who may delete it.

    Returns
    -------
    ProjectRAG
        The new run.

    Raises
    ------
    RagRunConflict
        When the project already has a run in progress.
    """
    from literev.tasks import task_rag_result_table

    with transaction.atomic():
        # Lock the project row so two simultaneous requests cannot both see
        # "no run in progress".
        Project.objects.select_for_update().only("id").get(pk=project.pk)
        fail_stale_rag_runs(project)
        running = active_rag_run(project)
        if running is not None:
            raise RagRunConflict(running)
        run = ProjectRAG.objects.create(
            query=query.strip(),
            project=project,
            user=user,
            status="in-progress",
        )

        def queue() -> None:
            try:
                task_rag_result_table.apply_async(
                    args=(run.id, document_ids), task_id=rag_task_id(run.id)
                )
            except Exception as error:
                # No task will ever finish it: fail it now, or the project
                # would refuse every question until RAG_ACTIVE_RUN_MAX_AGE_S.
                logger.error(
                    "Could not queue RAG run %s (%s).",
                    run.id,
                    type(error).__name__,
                )
                ProjectRAG.objects.filter(pk=run.pk).update(status="failed")
                run.status = "failed"

        transaction.on_commit(queue)
    return run


def revoke_rag_task(rag_id: int) -> None:
    """Revoke a run's Celery task so a queued task never starts.

    A task that is already running is not interrupted here (the threads
    pool cannot terminate a task); it stops at its next database write.

    Parameters
    ----------
    rag_id : int
        The id of the deleted run.
    """
    from config.celery import app

    try:
        app.control.revoke(rag_task_id(rag_id))
    except Exception as error:  # the deletion stands even without a broker
        logger.warning(
            "Could not revoke the task of RAG run %s (%s).",
            rag_id,
            type(error).__name__,
        )
