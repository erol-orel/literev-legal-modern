from __future__ import annotations

from django.db.models import Count, Q
from django.db.models.query import QuerySet

from literev.libs.dossier_sharing import owner_ids
from literev.libs.utils import get_shared_projects_ids
from literev.models import Project, User


def sort_all_projects(user: User, sort_type: str) -> QuerySet[Project]:
    """The finished projects the user sees, by number of decisions mapped.

    Parameters
    ----------
    user : User
        The signed-in user.
    sort_type : str
        ``more_documents_first`` or ``less_documents_first``.

    Returns
    -------
    QuerySet[Project]
        Theirs, those shared with them and the corpus projects; a
        research's analysis is left out. The newest first among equals.
    """
    count = "mapped" if sort_type == "less_documents_first" else "-mapped"
    return (
        Project.objects.filter(
            Q(user_id__in=owner_ids(user), is_finish=True)
            | Q(id__in=get_shared_projects_ids())
        )
        .filter(research__isnull=True)
        .annotate(mapped=Count("cluster__clusterelement"))
        .order_by(count, "-id")
    )


def filter_and_sort_projects(
    user: User, keywords: list[str], sort_type: str
) -> QuerySet[Project]:
    """:func:`sort_all_projects`, those whose query holds every keyword.

    Parameters
    ----------
    user : User
        The signed-in user.
    keywords : list[str]
        Texts to find in the query, case ignored.
    sort_type : str
        See :func:`sort_all_projects`.

    Returns
    -------
    QuerySet[Project]
        The projects kept.
    """
    projects = sort_all_projects(user, sort_type)
    for keyword in keywords:
        projects = projects.filter(query__icontains=keyword)
    return projects
