from __future__ import annotations

import datetime
import json
import logging
import re

from typing import Any

import pandas as pd

from django.conf import settings
from django.db.models import Q, QuerySet
from django.http import HttpResponse

from literev.libs.text_cleaning import clean_text
from literev.models import (
    ClusterElement,
    Document,
    Project,
    ProjectRefinement,
    TableChoice,
    User,
)

UNCLASSIFIED_PAPERS_TOPIC = "unclassified papers"
CLUSTERING_MIN_DOCUMENTS = settings.CLUSTERING_MIN_DOCUMENTS

ProjectFilters = dict[str, dict[str, list[str]]]

# The groups of a refinement's criteria.
UNION = "filter-union"
EXCLUDE = "filter-exclude"
# The criteria, and the field of a decision each one reads.
CRITERIA: dict[str, str] = {
    "Topic": "clusterelement__cluster__topic",
    "Norm": "standards",
    "descriptors": "descriptors",
    "Keyword": "raw_document_text",
    "chamber": "chamber",
    "No_decis": "decision_type",
    "Result": "result",
    "year_range": "decision_date",
}
_YEARS = re.compile(r"([12][0-9]{3})(?:\s*[-\u2013\u2014]\s*([12][0-9]{3}))?")


def create_final_file(project: Project, user: User) -> str:
    """The CSV of the metadata of the decisions the user selected.

    Built in memory: two users exporting at once never read or delete each
    other's file.

    Parameters
    ----------
    project : Project
        The project whose decisions are exported.
    user : User
        The user whose selection (``TableChoice``, one per user) is
        exported; another user's ticks on a shared project are not.

    Returns
    -------
    str
        The CSV text.
    """
    documents_count = Document.objects.filter(project=project).count()
    exist_clusters = documents_count >= CLUSTERING_MIN_DOCUMENTS

    documents = [
        row.document
        for row in TableChoice.objects.filter(
            project=project, user=user, is_check=True
        )
        .select_related("document")
        .order_by("document_id")
    ]
    # Theme of each decision; one off the map (e.g. an English ECtHR text)
    # has empty cells.
    themes = {
        document_id: (order, ", ".join(topic.split(", ")[:10]), label)
        for document_id, order, topic, label in ClusterElement.objects.filter(
            cluster__project=project, document__in=documents
        ).values_list(
            "document_id", "cluster__order", "cluster__topic", "cluster__label"
        )
    }
    placed = [themes.get(d.pk, ("", "", "")) for d in documents]

    columns: dict[str, list[Any]] = {}
    if exist_clusters:
        columns["number_cluster"] = [order for order, _, _ in placed]
        columns["topic"] = [topic for _, topic, _ in placed]
    columns["decision_type"] = [d.decision_type for d in documents]
    columns["procedure_type"] = [d.procedure_type for d in documents]
    columns["decision_date"] = [d.decision_date for d in documents]
    columns["standards"] = [d.standards for d in documents]
    columns["result"] = [d.result for d in documents]
    columns["summary"] = [d.descriptors for d in documents]
    if exist_clusters:
        # Last, so readers of the older columns by position find them in
        # place.
        columns["topic_label"] = [label for _, _, label in placed]

    return str(pd.DataFrame(columns).to_csv())


def download_finalcsv(project: Project, user: User) -> HttpResponse:
    """Return the CSV of the user's selected decisions as an attachment.

    Parameters
    ----------
    project : Project
        The project whose decisions are exported.
    user : User
        The user whose selection is exported.

    Returns
    -------
    HttpResponse
        The CSV file as an attachment.
    """
    reader = create_final_file(project, user)
    # The byte order mark tells Excel the file is UTF-8 (« congé »).
    response = HttpResponse(
        "\ufeff" + reader, content_type="text/csv; charset=utf-8"
    )
    # Set the HTTP header for sending to browser
    response["Content-Disposition"] = (
        "attachment; filename={name_file}".format(
            name_file="selected_documents_literev.csv"
        )
    )

    return response


def get_filters(post_data: dict[str, str]) -> dict[str, dict[str, Any]]:
    """
    Return a filter dictionary from the post_data.

    Use the post_data (request.POST) as an argument to extract
    the key, values where key starts with "filter.." and convert its
    str value to json object and from there add the starting value to
    filter for the function get_filtered_documents.

    Parameters
    ----------
    post_data : dict[str, str]
        A dictionary obtained from the frontend that has the filters sent by
        the user.

    Returns
    -------
    dict[str, dict[str, Any]]
        A dictionary of filters that will be used in get_filtered_documents.
    """
    filters: dict[str, Any] = {}

    for key, value in post_data.items():
        if "filter" in key:
            try:
                if value and value != "{}":
                    filters[key] = json.loads(value)
            except json.JSONDecodeError:
                logging.error(
                    "Invalid JSON data in a filter (%d characters).",
                    len(value),
                )

    return filters


def validate_filters(raw: Any) -> ProjectFilters:
    """Check a refinement's criteria and return them cleaned.

    Parameters
    ----------
    raw : Any
        The criteria as sent: ``filter-union-<n>`` groups and
        ``filter-exclude``, each mapping a criterion (:data:`CRITERIA`) to
        its values.

    Returns
    -------
    ProjectFilters
        The same, without empty values, criteria or groups; years are
        written ``2020`` or ``2017-2022``.

    Raises
    ------
    ValueError
        When the criteria have another shape, or a year is not one.
    """
    if not isinstance(raw, dict):
        raise ValueError("Filters must be a JSON object.")
    filters: ProjectFilters = {}
    for key, criteria in raw.items():
        if not str(key).startswith((UNION, EXCLUDE)) or not isinstance(
            criteria, dict
        ):
            raise ValueError("Unknown group of filters.")
        group: dict[str, list[str]] = {}
        for name, values in criteria.items():
            if (
                name not in CRITERIA
                or not isinstance(values, list)
                or not all(isinstance(value, str) for value in values)
            ):
                raise ValueError("Unknown filter, or not a list of texts.")
            cleaned = [clean_text(value).strip() for value in values]
            kept = [value for value in cleaned if value]
            if name == "year_range":
                kept = [_normalize_years(value) for value in kept]
            if kept:
                group[name] = kept
        if group:
            filters[key] = group
    return filters


def _normalize_years(value: str) -> str:
    """``2020`` or ``2017-2022`` from a year or a range as typed."""
    match = _YEARS.fullmatch(value)
    if match is None:
        raise ValueError(
            "Enter a year as YYYY or a range as YYYY-YYYY "
            "(e.g., 2020 or 2017-2022)."
        )
    first, last = match.group(1), match.group(2)
    if last is None:
        return first
    if last < first:
        raise ValueError("The first year of a range must not be the later.")
    return f"{first}-{last}"


def filterable_documents(project: Project) -> QuerySet[Document]:
    """The decisions a refinement chooses from.

    Those on the map once the project has one (a former clustering left the
    decisions it could not read off it), else all of them: a project whose
    themes failed keeps its decisions.

    Parameters
    ----------
    project : Project
        The project.

    Returns
    -------
    QuerySet[Document]
        Its decisions.
    """
    documents = Document.objects.filter(project=project)
    mapped = ClusterElement.objects.filter(cluster__project=project)
    if project.is_finish and mapped.exists():
        return documents.filter(pk__in=mapped.values("document_id"))
    return documents


def get_filtered_document(
    project: Project, filters: ProjectFilters
) -> list[int]:
    """The decisions a refinement's criteria keep.

    Parameters
    ----------
    project : Project
        The project.
    filters : ProjectFilters
        The criteria (:func:`validate_filters`). A decision is kept when it
        meets every criterion of one ``filter-union`` group (any decision is,
        without such a group) and none of the ``filter-exclude`` ones; one
        value of a criterion is enough to meet it.

    Returns
    -------
    list[int]
        The ids of the decisions kept.
    """
    groups = [g for key, g in filters.items() if key.startswith(UNION)]
    excluded = [g for key, g in filters.items() if key.startswith(EXCLUDE)]
    if groups:
        kept: set[int] = set()
        for group in groups:
            # A criterion no decision meets keeps none: it is never dropped.
            kept |= set.intersection(
                *(
                    documents_matching(project, name, values)
                    for name, values in group.items()
                )
            )
    else:
        kept = set(filterable_documents(project).values_list("pk", flat=True))
    for group in excluded:
        for name, values in group.items():
            kept -= documents_matching(
                project, name, values, include_undated=False
            )
    logging.info("Filtered documents: %d", len(kept))
    return list(kept)


def documents_matching(
    project: Project,
    criterion: str,
    values: list[str],
    *,
    include_undated: bool = True,
) -> set[int]:
    """The decisions meeting one criterion of a refinement.

    Parameters
    ----------
    project : Project
        The project.
    criterion : str
        One of :data:`CRITERIA`.
    values : list[str]
        Its values: a decision meeting one of them is returned.
    include_undated : bool
        Whether a decision without a date meets every year. Like the
        search's date filter (``lr_query.date_range_filter``), a year
        refinement keeps the undated decisions the search brought in;
        excluding years must not drop them either.

    Returns
    -------
    set[int]
        The ids of the decisions.
    """
    condition = Q()
    for value in values:
        condition |= _condition(criterion, value, include_undated)
    return set(
        filterable_documents(project)
        .filter(condition)
        .values_list("pk", flat=True)
    )


def _condition(criterion: str, value: str, include_undated: bool) -> Q:
    """What a decision meeting ``value`` looks like."""
    if criterion == "Topic":
        if value == UNCLASSIFIED_PAPERS_TOPIC:
            return Q(**{CRITERIA[criterion]: value})
        # ``"<number>: <its first keywords>"``, as the page offers it.
        value = value.split(": ")[-1]
    if criterion == "year_range":
        first, _, last = value.partition("-")
        dated = Q(
            decision_date__range=(
                datetime.date(int(first), 1, 1),
                datetime.date(int(last or first), 12, 31),
            )
        )
        return (
            dated | Q(decision_date__isnull=True) if include_undated else dated
        )
    if criterion == "Result":
        return Q(result="" if value == "NO RESULT" else value)
    if criterion in ("No_decis", "chamber"):
        return Q(**{CRITERIA[criterion]: value})
    return Q(**{f"{CRITERIA[criterion]}__icontains": value})


def remove_refinement(
    user: User, project: Project, refinement_id: int
) -> None:
    ProjectRefinement.objects.filter(
        owner=user, project=project, id=refinement_id
    ).delete()


def create_refinement(
    user: User,
    project: Project,
    refinement_name: str,
    number_documents: int,
    filters: str | dict[str, Any],
    origin: ProjectRefinement | None = None,
) -> int:
    """Save the actual state of all TableChoices objects.
    Give a name to this actual states and saves it into refinement json file.

    Parameters
    ----------
    user : User
        Refinement owner.
    research : Research object Model database
        The research object model where is used to store
        search query, status and related data.
    refinement_name : str
        name of the refinment.
    number_documents : int
        documents in the new created refinement.
    origin : ResearchRefinement object model database
        Parent of the refinement.
    """

    refinement = ProjectRefinement.objects.create(
        project=project,
        owner=user,
        name=f"{refinement_name} ({number_documents} documents)",
        origin=origin,
        filters=filters,
    )

    return refinement.id
