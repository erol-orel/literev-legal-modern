from __future__ import annotations

import datetime
import logging

from typing import TypedDict, cast

from django.conf import settings
from django.db.models import Count, Q, QuerySet
from django.urls import reverse
from django.utils import timezone

from literev.libs.dossier_sharing import owner_ids, shared_by
from literev.libs.historical_functions import (
    filter_and_sort_projects,
    sort_all_projects,
)
from literev.libs.utils import get_shared_projects_ids
from literev.models import ClusterElement, Document, Project, User


class ProjectProgress(TypedDict, total=False):
    """Counts only: the interface words the step from ``Project.step``."""

    kind: str
    current: int
    max: int
    percentage: int


class ProjectListItem(TypedDict):
    can_delete: bool
    can_open_project: bool
    can_restart: bool
    creation_date: str
    id: int
    is_finish: bool
    is_shared: bool
    shared_by: str | None
    processed_documents: int
    project_url: str
    query: str
    range_begin_date: str
    range_end_date: str
    selected_indices: list[str]
    step: str
    progress: ProjectProgress
    name: str
    total_documents: int


ALLOWED_SORT_TYPES = {"more_documents_first", "less_documents_first"}

logger = logging.getLogger(__name__)


def expire_stalled_projects() -> int:
    """Mark failed the running pipelines without progress for
    ``PROJECT_STALE_AFTER_S`` (their worker died: a deploy, an
    out-of-memory kill), so they show as failed and can be restarted.

    One read, and no write, when nothing is stale. A project without a progress
    time (started before it was recorded) is left as it is. Returns the
    number of projects marked failed.
    """
    from literev.tasks import FAILED_STEP

    limit = timezone.now() - datetime.timedelta(
        seconds=int(settings.PROJECT_STALE_AFTER_S)
    )
    stale = list(
        Project.objects.filter(
            is_running=True, is_finish=False, progress_at__lt=limit
        ).values_list("pk", flat=True)
    )
    if not stale:
        return 0
    expired = Project.objects.filter(
        pk__in=stale, is_running=True, is_finish=False, progress_at__lt=limit
    ).update(is_running=False, step=FAILED_STEP, actual_task_code="")
    if expired:
        logger.warning(
            "Marked %d stalled project pipeline(s) failed.", expired
        )
    return expired


def get_accessible_projects(user: User) -> QuerySet[Project]:
    """Return projects visible to the current user: theirs, the ones of the
    users sharing their dossiers with them, and the shared corpus projects.
    Stalled pipelines are marked failed first (:func:`expire_stalled_projects`).
    """
    expire_stalled_projects()
    shared_ids = get_shared_projects_ids()
    return Project.objects.filter(
        Q(user_id__in=owner_ids(user)) | Q(id__in=shared_ids)
    )


def get_running_projects(user: User) -> QuerySet[Project]:
    """Return accessible running projects ordered from newest to oldest."""
    return (
        get_accessible_projects(user)
        .exclude(is_finish=True)
        .filter(research__isnull=True)
        .order_by("-id")
    )


def get_accessible_project(user: User, project_id: int) -> Project | None:
    """Return one accessible project or ``None`` if access is denied."""
    return get_accessible_projects(user).filter(id=project_id).first()


def is_shared_project(project: Project) -> bool:
    """Return whether the project belongs to the shared-project pool."""
    return project.id in get_shared_projects_ids()


class DocumentCounts(TypedDict):
    """A project's decisions: collected, and placed on its map."""

    collected: int
    mapped: int


def document_counts(projects: list[Project]) -> dict[int, DocumentCounts]:
    """The decision counts of ``projects`` by id, in two queries."""
    collected = dict(
        Document.objects.filter(project__in=projects)
        .values_list("project_id")
        .annotate(Count("pk"))
    )
    mapped = dict(
        ClusterElement.objects.filter(cluster__project__in=projects)
        .values_list("cluster__project_id")
        .annotate(Count("pk"))
    )
    return {
        project.pk: {
            "collected": collected.get(project.pk, 0),
            "mapped": mapped.get(project.pk, 0),
        }
        for project in projects
    }


def processed_documents(project: Project, counts: DocumentCounts) -> int:
    """Count processed documents using the same semantics as the legacy UI."""
    if counts["collected"] < project.total_documents or (
        {"chambre_penale", "chambre_civile", "chambre_administrative"}
        & set(project.selected_indices)
    ):
        return counts["collected"]
    return counts["mapped"]


def count_processed_documents(project: Project) -> int:
    """:func:`processed_documents` of one project."""
    return processed_documents(project, document_counts([project])[project.pk])


def _percentage(current: int, total: int) -> int:
    if total <= 0:
        return 0
    return int(current / total * 100)


def build_project_progress(
    project: Project, counts: DocumentCounts | None = None
) -> ProjectProgress:
    """Build a project's progress: counts, no words.

    Parameters
    ----------
    project : Project
        The project, running or not.
    counts : DocumentCounts | None
        Its decision counts, when known already.

    Returns
    -------
    ProjectProgress
        ``{"kind": "progress", current, max, percentage}`` while its
        decisions are collected, ``{"kind": "status"}`` otherwise. The text
        is the interface's, in the user's language, from ``project.step``.
    """
    if project.step == "getting_documents":
        counts = counts or document_counts([project])[project.pk]
        current = counts["collected"]
        return {
            "kind": "progress",
            "current": current,
            "max": project.total_documents,
            "percentage": _percentage(current, project.total_documents),
        }
    return {"kind": "status"}


def serialize_projects(
    projects: QuerySet[Project], user: User
) -> list[ProjectListItem]:
    """The items of the running or finished project list, whose number of
    queries does not grow with the projects."""
    listed = list(projects.select_related("user"))
    counts = document_counts(listed)
    shared_ids = set(get_shared_projects_ids())
    return [
        _serialize_project(
            project, user, counts[project.pk], project.pk in shared_ids
        )
        for project in listed
    ]


def _serialize_project(
    project: Project, user: User, counts: DocumentCounts, shared: bool
) -> ProjectListItem:
    owned = project.user_id == user.pk
    progress = build_project_progress(project, counts)
    return {
        "can_delete": owned and not shared,
        "can_open_project": project.step != "getting_documents",
        "can_restart": owned and not shared and not project.is_finish,
        "creation_date": project.creation_date.isoformat(),
        "id": project.id,
        "is_finish": bool(project.is_finish),
        "is_shared": shared,
        "shared_by": None if shared else shared_by(user, project.user),
        "name": project.name,
        "processed_documents": processed_documents(project, counts),
        "progress": progress,
        "project_url": reverse("corpus-dossier-page", args=[project.id]),
        "query": project.query,
        "range_begin_date": project.range_begin_date.isoformat(),
        "range_end_date": project.range_end_date.isoformat(),
        "selected_indices": cast(list[str], project.selected_indices),
        "step": project.step,
        "total_documents": project.total_documents,
    }


def list_running_projects(user: User) -> list[ProjectListItem]:
    """Serialize running projects for the current user."""
    return serialize_projects(get_running_projects(user), user)


def normalize_sort_type(sort_type: str) -> str:
    """Normalize a historical sort type to the supported values."""
    if sort_type in ALLOWED_SORT_TYPES:
        return sort_type
    return "more_documents_first"


def list_historical_projects(
    user: User,
    search: str = "",
    sort_type: str = "more_documents_first",
) -> list[ProjectListItem]:
    """Serialize historical projects with optional search and sorting."""
    normalized_sort_type = normalize_sort_type(sort_type)
    normalized_search = search.strip()
    keywords = normalized_search.split()

    if keywords:
        queryset = filter_and_sort_projects(
            user, keywords, normalized_sort_type
        )
    else:
        queryset = sort_all_projects(user, normalized_sort_type)

    return serialize_projects(queryset, user)


def delete_project(user: User, project_id: int) -> bool:
    """Delete an owned project and return whether deletion was allowed."""
    project = get_accessible_project(user, project_id)
    if not project or is_shared_project(project) or project.user != user:
        return False

    from literev.tasks import running_delete

    running_delete(project.id)
    return True


def restart_project(user: User, project_id: int) -> Project | None:
    """Start an owned unfinished project again, from the start.

    Returns
    -------
    Project | None
        The project that replaces it
        (:func:`literev.tasks.restart_pipeline`), ``None`` when it may not
        be restarted.
    """
    project = get_accessible_project(user, project_id)
    if (
        not project
        or is_shared_project(project)
        or project.user != user
        or project.is_finish
    ):
        return None

    from literev.tasks import restart_pipeline

    return restart_pipeline(project.id)


def delete_all_finished_projects_for_user(user: User) -> int:
    """Delete all finished owned projects and return the number targeted."""
    project_ids = list(
        Project.objects.filter(user=user, is_finish=True).values_list(
            "id", flat=True
        )
    )
    from literev.tasks import remove_all_finished_projects

    remove_all_finished_projects(user)
    return len(project_ids)
