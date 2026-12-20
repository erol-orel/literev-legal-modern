from __future__ import annotations

from itertools import chain
from typing import Optional, TypedDict, cast

from django.db.models import Count
from django.db.models.query import QuerySet
from django_stubs_ext import WithAnnotations

from literev.libs.dossier_sharing import owner_ids
from literev.libs.themes import get_color_map
from literev.libs.utils import get_shared_projects_ids
from literev.models import Cluster, Document, Project

__all__ = [
    "extract_refined_list",
    "get_color_map",
    "get_grouped_clusters",
    "validate_project_access",
]


class _Ann(TypedDict):
    total_documents: int


class TopicCountRow(TypedDict):
    topic: str
    label: str
    total_documents: int


def extract_refined_list(
    project: Project,
    filter_field: str = "standards",
) -> list[str]:
    """Return a sorted unique list of filter values for the project."""
    filtered_list_raw = (
        Document.objects.filter(project=project)
        .order_by("result")
        .values_list(f"{filter_field}", flat=True)
    )
    flattened_values = chain.from_iterable(
        filter_value.split(";")
        for filter_value in filtered_list_raw
        if filter_value
    )
    refined_set = {value.strip() for value in flattened_values}
    return sorted(refined_set)


def get_grouped_clusters(
    project: Project,
) -> QuerySet[WithAnnotations[Cluster, _Ann], TopicCountRow]:
    """Return project clusters grouped by topic with labels and counts."""
    queryset = (
        Cluster.objects.filter(project=project)
        .values("topic", "label")
        .annotate(total_documents=Count("clusterelement__document"))
        .order_by("order")
    )
    return cast(
        "QuerySet[WithAnnotations[Cluster, _Ann], TopicCountRow]",
        queryset,
    )


def validate_project_access(user, project_id: int) -> Optional[Project]:
    """Return the project when the current user can access it."""
    shared_projects = get_shared_projects_ids()
    if (
        project_id in shared_projects
        or Project.objects.filter(
            user_id__in=owner_ids(user), id=project_id
        ).exists()
    ):
        return Project.objects.filter(id=project_id).first()
    return None
