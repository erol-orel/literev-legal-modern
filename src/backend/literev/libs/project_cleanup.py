"""What goes with a deleted project or question besides its rows.

A project's queued pipeline step is revoked and its files are removed, a
question's queued task is revoked, whatever deletes them: the dossier list,
the research they belong to, the admin, or the deletion of their user's
account. Done once the deletion is committed, so nothing is lost to a
deletion that is rolled back.
"""

from __future__ import annotations

import logging

from pathlib import Path
from typing import Any

from celery.result import AsyncResult
from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from literev.libs.rag_runs import revoke_rag_task
from literev.models import Project, ProjectRAG

logger = logging.getLogger(__name__)

_DATA_FILES = (
    "hdbscan_scores_project_{id}.pkl",
    "id_list_project_{id}.pkl",
    "tf_idf_project_{id}.pkl",
    "column_name_project_{id}.pkl",
    "es_scores_project_{id}.pkl",
    "tfidf_keywords_project_{id}.pkl",
)
_PLOT_FILES = ("{id}_plot.html", "{id}_div.html", "{id}_script.html")


def project_files(project_id: int) -> list[Path]:
    """The files a project may have written."""
    return [
        *(
            settings.ARTICLE_DATA / n.format(id=project_id)
            for n in _DATA_FILES
        ),
        *(settings.PLOT_DATA / n.format(id=project_id) for n in _PLOT_FILES),
    ]


def clean_up_project(project_id: int, task_id: str) -> None:
    """Revoke a deleted project's queued step and remove its files.

    A failure is logged and the rest goes on: the deletion stands without a
    broker, and one file that resists does not keep the others.
    """
    if task_id:
        try:
            AsyncResult(task_id).revoke()
        except Exception as error:
            logger.warning(
                "Could not revoke the task of project %s (%s).",
                project_id,
                type(error).__name__,
            )
    for path in project_files(project_id):
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            logger.warning(
                "Could not remove a file of project %s (%s).",
                project_id,
                type(error).__name__,
            )


@receiver(
    post_delete, sender=Project, dispatch_uid="literev.project_cleanup.project"
)
def _project_deleted(
    sender: type[Project], instance: Project, **kwargs: Any
) -> None:
    project_id, task_id = instance.pk, instance.actual_task_code
    transaction.on_commit(lambda: clean_up_project(project_id, task_id))


@receiver(
    post_delete, sender=ProjectRAG, dispatch_uid="literev.project_cleanup.rag"
)
def _question_deleted(
    sender: type[ProjectRAG], instance: ProjectRAG, **kwargs: Any
) -> None:
    rag_id = instance.pk
    if instance.status in ("completed", "failed"):
        return
    transaction.on_commit(lambda: revoke_rag_task(rag_id))
