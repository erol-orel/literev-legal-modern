from __future__ import annotations

import logging

from collections.abc import Iterable, Iterator, Sequence
from datetime import date
from typing import TypeAlias

import numpy as np

from django.core.cache import cache
from django.db import transaction
from django.db.models.query import QuerySet

from literev.libs.data_files import get_es_scores, load_hdbscan_prob
from literev.libs.reranking import rerank_documents
from literev.libs.scoring import (
    extract_keywords,
    get_topic_and_hdbscan_score,
    sort_by_es_score,
    sort_documents_by_es_score,
)
from literev.libs.themes import (
    UNCLASSIFIED_PAPERS_TOPIC,
    UNCLASSIFIED_TOPIC_LABEL,
    get_color_map,
)
from literev.models import (
    Cluster,
    ClusterElement,
    Document,
    Project,
    ProjectRefinement,
    RefinementIteration,
    TableChoice,
    User,
)
from lr_refinement import (
    divide_in_chunks as divide_in_chunks_contract,
)
from lr_refinement import (
    highlight_words as highlight_words_contract,
)
from lr_refinement import (
    highlight_words_topic as highlight_words_topic_contract,
)

TableChoiceRenderValue: TypeAlias = bool | date | float | int | str | None
TableChoiceRenderRow: TypeAlias = dict[str, TableChoiceRenderValue]


def _text_value(value: object | None) -> str:
    return "" if value is None else str(value)


def highlight_words(
    text: str, words_to_highlight: list[str], style_class: str
) -> str:
    """Highlight query keywords using the shared refinement helper."""
    return highlight_words_contract(text, words_to_highlight, style_class)


def highlight_words_topic(
    text: str, words_to_highlight: list[str], color_code: str
) -> str:
    """Highlight topic keywords using the shared refinement helper."""
    return highlight_words_topic_contract(text, words_to_highlight, color_code)


def render_table_choice(
    project: Project,
    tablechoice: Sequence[TableChoice] | QuerySet[TableChoice],
) -> tuple[list[TableChoiceRenderRow], bool, bool]:
    """
    Return a list of documents data and flags indicating available scores.
    """
    has_hdbscan_scores = False
    has_es_scores = False
    tablechoice_render: list[TableChoiceRenderRow] = []
    tablechoice_items = list(tablechoice)

    es_scores = get_es_scores(project)
    if es_scores:
        has_es_scores = True

    hdbscan_scores = load_hdbscan_prob(project)
    topic_scores: dict[int, dict[str, str | float]] = {}
    color_dict: dict[str, str] = {}
    label_dict: dict[str, str] = {}

    if hdbscan_scores and project.step != "clustering":
        has_hdbscan_scores = True
        topic_scores = get_topic_and_hdbscan_score(
            hdbscan_scores, project, tablechoice_items
        )

    query_keywords = extract_keywords(project.query)

    if has_hdbscan_scores:
        clusters = Cluster.objects.filter(project=project).order_by("order")
        topics_for_color = [cluster.topic for cluster in clusters]
        topics, palette = get_color_map(topics_for_color)
        color_dict = {
            topic_str: color for topic_str, color in zip(topics, palette)
        }
        label_dict = {
            cluster.topic: cluster.label
            for cluster in clusters
            if cluster.label
        }

    for tablechoice_e in tablechoice_items:
        rendered_sample = _text_value(
            tablechoice_e.document.raw_document_text
        )[:800]
        rendered_sample = highlight_words(
            rendered_sample,
            query_keywords,
            "query-keywords-highlight",
        )
        render_e: TableChoiceRenderRow = {
            "id": tablechoice_e.id,
            "is_check": tablechoice_e.is_check,
            "document_pk": tablechoice_e.document.pk,
            "procedure_type": _text_value(
                tablechoice_e.document.procedure_type
            ),
            "decision_type": _text_value(tablechoice_e.document.decision_type),
            "decision_date": tablechoice_e.document.decision_date,
            "result": _text_value(tablechoice_e.document.result),
            "standards": _text_value(tablechoice_e.document.standards),
            "sample_document": rendered_sample,
            "is_initial": tablechoice_e.is_initial,
        }

        if has_hdbscan_scores and topic_scores:
            topic_data = topic_scores.get(tablechoice_e.document.id)
            topic_value = topic_data.get("topic") if topic_data else None
            score_value = (
                topic_data.get("hdbscan_score") if topic_data else None
            )

            if isinstance(topic_value, str):
                if topic_value != UNCLASSIFIED_PAPERS_TOPIC:
                    if " : " not in topic_value:
                        continue
                    topic_key = topic_value.split(" : ", maxsplit=1)[1]
                else:
                    topic_key = UNCLASSIFIED_PAPERS_TOPIC

                # The badge shows the cluster's label when it has one, with
                # its keywords as secondary text; else the keywords alone.
                secondary_keywords = ""
                if topic_value != UNCLASSIFIED_PAPERS_TOPIC:
                    topic_number = topic_value.split(" : ", maxsplit=1)[0]
                    shown_keywords = ", ".join(topic_key.split(", ")[:10])
                    label = label_dict.get(topic_key, "")
                    if label:
                        secondary_keywords = shown_keywords
                    topic10 = f"{topic_number} : {label or shown_keywords}"
                else:
                    topic10 = UNCLASSIFIED_TOPIC_LABEL
                render_e.update(
                    {
                        "topic": topic10,
                        "topic_keywords": secondary_keywords,
                        "hdbscan_score": float(score_value)
                        if isinstance(score_value, (int, float))
                        else 0.0,
                        "color": color_dict.get(topic_key, ""),
                    }
                )
                if topic_value != UNCLASSIFIED_PAPERS_TOPIC:
                    topic_keywords = topic_value.split(" : ", maxsplit=1)[
                        1
                    ].split(", ")
                    color_code = color_dict.get(topic_key, "")
                    render_e["sample_document"] = highlight_words_topic(
                        rendered_sample,
                        topic_keywords[:10],
                        color_code,
                    )
        else:
            has_hdbscan_scores = False

        if has_es_scores:
            es_score = es_scores.get(tablechoice_e.document.id)
            if es_score is not None:
                render_e["es_score"] = es_score

        tablechoice_render.append(render_e)

    return tablechoice_render, has_hdbscan_scores, has_es_scores


def sort_table_choice(
    project: Project, tablechoice: QuerySet[TableChoice], order_by: str
) -> list[TableChoice]:
    """
    Sort tablechoice object by order_by string.

    Parameters
    ----------
    project : Project object
        A project related with the keywords
    tablechoice: QuerySet[TableChoice]
        A set of tablechoice object, used to show table select page.
    order_by : str
        Used to sort the tablechoice objects

    Returns
    -------
    list[TableChoice]
        List of sorted tablechoice objects.
    """
    if order_by == "decision_date":
        return list(tablechoice.order_by("document__decision_date"))
    elif order_by == "-decision_date":
        return list(tablechoice.order_by("-document__decision_date"))
    elif order_by == "es_score":
        return sort_by_es_score(project, tablechoice)

    # Disable for sorting by similar keyword score
    # return sort_by_keyword_score(project, tablechoice, order_by)

    return list(tablechoice)


NEIGHBOURS_PER_DOCUMENT = 10


def neighbour_documents(
    project: Project, document_ids: Iterable[int]
) -> dict[int, list[int]]:
    """The decisions nearest each given decision on the project's map.

    The map's coordinates are read once (one query) and every distance is
    computed from them, whatever the number of decisions asked.

    Parameters
    ----------
    project : Project
        The project whose map (``ClusterElement``) is read.
    document_ids : Iterable[int]
        The decisions whose neighbours are wanted.

    Returns
    -------
    dict[int, list[int]]
        For each given decision on the map, the ids of its
        ``NEIGHBOURS_PER_DOCUMENT`` nearest decisions, nearest first, itself
        left out; a decision not on the map has no entry.
    """
    rows = list(
        ClusterElement.objects.filter(cluster__project=project)
        .order_by("id")
        .values_list("document_id", "pos_x", "pos_y")
    )
    if not rows:
        return {}
    ids = np.array([row[0] for row in rows])
    points = np.array([(row[1], row[2]) for row in rows], dtype=float)
    first_row: dict[int, int] = {}
    for index, document_id in enumerate(ids.tolist()):
        first_row.setdefault(document_id, index)

    neighbours: dict[int, list[int]] = {}
    for document_id in dict.fromkeys(document_ids):
        centre = first_row.get(document_id)
        if centre is None:
            continue
        distances = ((points - points[centre]) ** 2).sum(axis=1)
        nearest: list[int] = []
        for candidate in ids[np.argsort(distances, kind="stable")].tolist():
            if candidate != document_id and candidate not in nearest:
                nearest.append(candidate)
                if len(nearest) == NEIGHBOURS_PER_DOCUMENT:
                    break
        neighbours[document_id] = nearest
    return neighbours


def create_iteration(
    user: User,
    project: Project,
    refinement_id: int,
    parent_iteration: RefinementIteration | None = None,
) -> None:
    """Save the actual state of all TableChoices objects in a iteration
    object model database.

    Parameters
    ----------
    user : User
        project owner.
    project : project object Model database
        The project object model where is used to store
        search query, status and related data.
    refinement_id : int
        Refinement object id used to generate a relationship between
        the new iteration and the refinement.
    parent_iteration : RefinementIteration
        Iteration object used to create a new iteration
    """

    table_choice = TableChoice.objects.filter(user=user, project=project)

    if not table_choice:
        logging.info("There no table choice for project {project.id}")
        return

    def ids(choices: QuerySet[TableChoice]) -> list[int]:
        return list(choices.values_list("document_id", flat=True))

    result_documents_ids = ids(table_choice)
    # It could be valid to use `is_check=False` as well.
    no_display = ids(table_choice.filter(to_display=False))
    new_neighbors_ids = ids(table_choice.filter(is_initial=False))
    checked_documents_ids = ids(table_choice.filter(is_check=True))

    number_documents = table_choice.filter(to_display=True).count()

    RefinementIteration.objects.create(
        refinement_id=refinement_id,
        parent_iteration=parent_iteration,
        number_documents=number_documents,
        checked_documents_ids=checked_documents_ids,
        excluded_documents_ids=no_display,
        new_neighbors_ids=new_neighbors_ids,
        result_documents_ids=result_documents_ids,
    )


def get_iterations_render(
    refinement_id: int,
    active_iteration_id: int,
) -> list[dict[str, int | bool | str]]:
    """Returns a list object created with the full iteration_dict
    this new dict will used to render iterations in frontend.

    Parameters
    ----------
    refinement_id : int
        Refinement object id which is related with the iterations.
    active_iteration_id : int
        It is the iteration id from the current iteration showed in front end.

    Returns
    -------
    iteration_render_list : list[dict[str, Any]]
        a list of dictionaries, each dict has id, step (1, 2, …), documents
        (its number of documents), is_parent, is_root and is_active fields; the
        frontend words the step's name in the interface language.
    """
    iteration_render_list: list[dict[str, int | bool | str]] = []
    refinement = ProjectRefinement.objects.filter(id=refinement_id).first()

    iterations = RefinementIteration.objects.filter(refinement=refinement)

    if not refinement:
        return iteration_render_list

    owner_id = refinement.owner.id
    last_iteration = iterations.last()

    if last_iteration is None:
        return iteration_render_list

    if active_iteration_id == -1:
        active_iteration_id = last_iteration.id

    parents_id_set = {
        iter_id
        for iter_id in iterations.values_list("parent_iteration", flat=True)
    }
    c = 0

    for iteration in iterations.order_by("id"):
        iteration_render_list.append(
            {
                "id": iteration.id,
                "owner_id": owner_id,
                "is_root": True
                if iteration.parent_iteration is None
                else False,
                "step": c + 1,
                "documents": iteration.number_documents,
                "is_active": True
                if iteration.id == active_iteration_id
                else False,
                "is_parent": True if iteration.id in parents_id_set else False,
            }
        )
        c += 1

    return iteration_render_list


def divide_in_chunks(
    id_list: list[int], batch_size: int
) -> Iterator[list[int]]:
    """Split document identifiers into deterministic chunks."""
    return divide_in_chunks_contract(id_list, batch_size)


def create_tablechoice_rag_iteration(user: User, project: Project) -> None:
    # remove old tablechoices
    TableChoice.objects.filter(user=user, project=project).delete()
    all_documents = list(Document.objects.filter(project=project))

    max_documents_number = min(10, len(all_documents))

    ranked_documents = rerank_documents(
        project, sort_documents_by_es_score(project, all_documents)
    )
    all_documents_ids = [
        doc.id for doc in ranked_documents[:max_documents_number]
    ]

    batch_size = 1000

    for document_id_list in divide_in_chunks(all_documents_ids, batch_size):
        table_choice_objs = []

        for document_id in document_id_list:
            table_choice_objs.append(
                TableChoice(
                    user=user,
                    project=project,
                    document_id=document_id,
                    is_check=True,
                )
            )

        TableChoice.objects.bulk_create(table_choice_objs)


def get_iteration(
    user: User,
    project: Project,
    refinement_id: int,
    iteration_id: int,
) -> None:
    """Recreates tablechoices objects using iter_id.
    Removes old TableChoices object and recreates it again
    using iteration_id and data from database.

    Parameters
    ----------
    user : User
        project owner.
    project : project object Model database
        The project object model where is used to store
        search query, status and related data.
    refinement_id : int
        Refinement object id which is related with the iterations.
    iter_id : int
        iteration id which will be used to create TablChoice objs.
    """
    refinement = ProjectRefinement.objects.filter(
        project=project, id=refinement_id
    )
    if not refinement:
        return
    iteration = RefinementIteration.objects.filter(
        refinement_id=refinement_id, id=iteration_id
    ).first()

    if not iteration:
        return

    no_display_ids = set(iteration.excluded_documents_ids)
    no_initial_ids = set(iteration.new_neighbors_ids)
    checked_ids = set(iteration.checked_documents_ids)

    # Only the caller's rows: on a shared project every user keeps their own
    # selection (ADR 0011), so the iteration's flags are set on the rows built
    # here, never by an update over the project's documents.
    TableChoice.objects.filter(user=user, project=project).delete()
    TableChoice.objects.bulk_create(
        (
            TableChoice(
                user=user,
                project=project,
                document_id=document_id,
                to_display=document_id not in no_display_ids,
                is_initial=document_id not in no_initial_ids,
                # Unchecked documents keep the default "maybe" (None).
                is_check=True if document_id in checked_ids else None,
            )
            for document_id in iteration.result_documents_ids
        ),
        batch_size=1000,
    )


def remove_iteration_get_parent(
    user: User, project: Project, refinement_id: int, iteration_id: int
) -> int | None:
    """Removes iteration from database.

    Parameters
    ----------
    user : User
        project owner.
    project : project object Model database
               The project object model where is used to store
               search query, status and related data.
    refinement_id : int
        Refinement object id which is related with the iterations.
    iter_id : int
        iteration id which will be removed
    """
    iteration = RefinementIteration.objects.filter(
        refinement__owner=user, refinement_id=refinement_id, id=iteration_id
    ).first()

    if iteration is None:
        return None

    parent_iteration = iteration.parent_iteration

    if parent_iteration is None:
        return None

    iteration.delete()

    return parent_iteration.id


def update_new_table_choice(
    user: User, project: Project, document_ids_list: list[int]
) -> None:
    """Removes old TableChoice objects related with project and user
    and create a new TableChoices objects.

    Parameters
    ----------
    user : User
        TableChoice owner.
    project : project object Model database
        The project object model where is used to store
        search query, status and related data.
    document_id_list : list[int]
        New list of documents ids to create new TableChoice objects.
    """
    # remove all row with this user
    TableChoice.objects.filter(user=user, project=project).delete()
    # add new rows

    batch_size = 1000

    for document_id_list in divide_in_chunks(document_ids_list, batch_size):
        table_choice_objs = []

        for document_id in document_id_list:
            table_choice_objs.append(
                TableChoice(
                    user=user,
                    project=project,
                    document_id=document_id,
                )
            )

        TableChoice.objects.bulk_create(table_choice_objs)


def update_neighbour_table_choice(
    user: User, project: Project, excluded_set: set[int]
) -> None:
    """Add the map neighbours of the user's checked decisions to the table.

    Parameters
    ----------
    user : User
        The user whose selection (``TableChoice``) grows.
    project : Project
        The project.
    excluded_set : set[int]
        Decisions never added (excluded before or unticked now).
    """
    table_choice = TableChoice.objects.filter(user=user, project=project)
    present = set(table_choice.values_list("document_id", flat=True))
    checked = table_choice.filter(is_check=True).values_list(
        "document_id", flat=True
    )
    new_ids: list[int] = []
    for nearest in neighbour_documents(project, checked).values():
        for document_id in nearest:
            if document_id in excluded_set or document_id in present:
                continue
            present.add(document_id)
            new_ids.append(document_id)
    TableChoice.objects.bulk_create(
        [
            TableChoice(
                user=user,
                project=project,
                document_id=document_id,
                is_initial=False,
            )
            for document_id in new_ids
        ],
        batch_size=1000,
    )


def reset_table_choice(
    user: User, project: Project, refinement_id: int
) -> None:
    """Restart to iteration root.

    Parameters
    ----------
    user : User
        TableChoice owner.
    project : project object Model database
        The project object model where is used to store
        search query, status and related data.
    refinement_id : int
        Refinement object id which is related with the iterations.
    """
    last_iteration = RefinementIteration.objects.filter(
        refinement__owner=user, refinement_id=refinement_id
    ).last()

    if last_iteration is None:
        return

    next_iteration = last_iteration.parent_iteration

    while last_iteration.parent_iteration is not None:
        next_iteration = last_iteration.parent_iteration
        last_iteration.delete()
        last_iteration = next_iteration

    get_iteration(user, project, refinement_id, last_iteration.id)


def update_document_to_display_table_choice(
    user: User,
    project: Project,
) -> None:
    """
    Sets `to_display=False` to all no checked (no selected) documents.
    """

    table_choice = TableChoice.objects.filter(user=user, project=project)

    if not table_choice.count():
        return

    table_choice.filter(is_check=False).update(to_display=False)


def check_all2_yes_tablechoice(user: User, project: Project) -> None:
    """
    Check all tablechoice elements to yes except tablechoice elements with False display.
    """
    tablechoice = TableChoice.objects.filter(
        user=user, project=project
    ).exclude(to_display=False)
    tablechoice.update(is_check=True)


def check_all2_maybe_tablechoice(user: User, project: Project) -> None:
    """
    Check all tablechoice elements to yes except tablechoice elements with False display.
    """
    tablechoice = TableChoice.objects.filter(
        user=user, project=project
    ).exclude(to_display=False)
    tablechoice.update(is_check=None)


def update_checked_document_page(
    user: User,
    project: Project,
    check_list_yes: list[int],
    check_list_no: list[int],
    check_list_maybe: list[int],
) -> None:
    """
    Updates tablechoice according to checked lists
    """
    all_table_ids = check_list_yes + check_list_no + check_list_maybe

    table_choice = TableChoice.objects.filter(
        user=user, project=project, id__in=all_table_ids
    )

    if not table_choice.count():
        return

    table_choice.filter(id__in=check_list_yes).update(is_check=True)
    table_choice.filter(id__in=check_list_no).update(is_check=False)
    table_choice.filter(id__in=check_list_maybe).update(is_check=None)


def update_document_is_check_table_choice(
    user: User, project: Project, list_id: list[int]
) -> None:
    """
    The function take a list of id object of TableChoice row and user.
    All row who is in list_id,
    the boolean 'is_check' will be put to True. The function take user
    id by security. We check if all id
    in 'list_id' is owned by user because, the list of id come
    from the front-end by the user
    """

    # update the boolean 'to_display' and the boolean "is_checked"
    table_choice = TableChoice.objects.filter(user=user, project=project)

    if not table_choice.count():
        return

    table_choice.filter(id__in=list_id).update(is_check=True)
    table_choice.exclude(id__in=list_id).update(is_check=False)


def all_display_table_choice(project: Project) -> None:
    """Reset all document so can display all document"""
    tablechoice = TableChoice.objects.filter(project=project)
    for row in tablechoice:
        row.to_display = True


# ``Project.step_number`` while a selection iteration is being prepared.
ITERATE_STEP_NUMBER = 50
# How long the "being prepared" state may last without its task: past it, a
# task lost with its worker no longer holds the selection page.
ITERATE_MARKER_TTL_S = 1800


def _iterate_marker(project_id: int) -> str:
    return f"selection-iterate:{project_id}"


def _set_step_number(project: Project, step_number: int) -> None:
    # An update of the one column: the clustering task may save the project
    # meanwhile, and a full save from here would undo its progress.
    Project.objects.filter(pk=project.pk).update(step_number=step_number)
    project.step_number = step_number


def clear_stale_iteration(project: Project) -> None:
    """End a "being prepared" state whose task is gone.

    A worker killed while preparing an iteration (redeploy, crash) never
    resets ``step_number``; once the marker set at the start has expired,
    the selection page is given back.

    Parameters
    ----------
    project : Project
        The project shown; its ``step_number`` is reset in place too.
    """
    if project.step_number != ITERATE_STEP_NUMBER:
        return
    if cache.get(_iterate_marker(project.pk)) is None:
        logging.warning(
            "Selection iteration of project %s lost its task; reset.",
            project.pk,
        )
        _set_step_number(project, 0)


def back_process_iterate(
    user: User,
    project: Project,
    refinement_id: int,
    parent_iteration_id: int,
) -> None:
    """Prepare the next iteration of the user's selection.

    Unticked decisions are excluded, the map neighbours of the ticked ones
    added, and the new iteration saved under its parent (the iterations
    after the parent are dropped first). ``step_number`` is
    ``ITERATE_STEP_NUMBER`` meanwhile and always reset at the end, even on
    an error; the iterations change in one transaction, so an error never
    leaves the parent's children deleted without their replacement.

    Parameters
    ----------
    user : User
        The user whose selection is iterated.
    project : Project
        The project.
    refinement_id : int
        The user's refinement the iterations belong to.
    parent_iteration_id : int
        The iteration to continue, ``-1`` for the refinement's last one.
    """
    _set_step_number(project, ITERATE_STEP_NUMBER)
    try:
        with transaction.atomic():
            _iterate(user, project, refinement_id, parent_iteration_id)
    finally:
        _set_step_number(project, 0)
        cache.delete(_iterate_marker(project.pk))


def _iterate(
    user: User,
    project: Project,
    refinement_id: int,
    parent_iteration_id: int,
) -> None:
    update_document_to_display_table_choice(
        user=user,
        project=project,
    )

    if parent_iteration_id == -1:
        last_iteration = RefinementIteration.objects.filter(
            refinement_id=refinement_id
        ).last()

        if last_iteration:
            parent_iteration_id = last_iteration.id

    # The id comes from the request: the parent must be an iteration of the
    # user's refinement in this project.
    parent_iteration = RefinementIteration.objects.filter(
        id=parent_iteration_id,
        refinement_id=refinement_id,
        refinement__project=project,
        refinement__owner=user,
    ).first()
    if parent_iteration is None:
        return

    # remove child iterations
    last_iteration = RefinementIteration.objects.filter(
        refinement_id=refinement_id
    ).last()

    if last_iteration is None:
        return

    while last_iteration != parent_iteration:
        next_iteration = last_iteration.parent_iteration
        if next_iteration is None:
            break
        last_iteration.delete()
        last_iteration = next_iteration

    # The decisions excluded before, and the ones unticked now.
    excluded_document_ids_set = set(parent_iteration.excluded_documents_ids)
    excluded_document_ids_set.update(
        TableChoice.objects.filter(
            user=user, project=project, is_check=False
        ).values_list("document_id", flat=True)
    )

    update_neighbour_table_choice(
        user=user, project=project, excluded_set=excluded_document_ids_set
    )

    create_iteration(
        user=user,
        project=project,
        refinement_id=refinement_id,
        parent_iteration=parent_iteration,
    )


def update_check_list_iteration(
    user: User, project: Project, iteration_id: int
) -> None:
    """Update all checked articles in iteration object.

    Parameters
    ----------
    user : User
        research owner.
    project : Project object Model database
        The project object model where is used to store
        search query, status and related data.
    iteration_id : int
        It is the iteration id from the current iteration showed in front end.

    """
    # The id comes from the request: only an iteration of the user's own
    # refinement of this project may be updated.
    iteration = RefinementIteration.objects.filter(
        id=iteration_id,
        refinement__project=project,
        refinement__owner=user,
    ).first()
    if iteration is None:
        return

    tablechoice = TableChoice.objects.filter(
        user=user,
        project=project,
        is_check=True,
    )

    # update check list in iteration
    iteration.checked_documents_ids = list(
        set(tablechoice.values_list("document_id", flat=True))
    )
    iteration.save()


def iterate_check_list(
    user: User,
    project: Project,
    refinement_id: int,
    active_iteration_id: int,
) -> None:
    """Queue the preparation of the next iteration (a Celery task).

    The project shows "being prepared" at once; the task
    (:func:`back_process_iterate`) resets it when it ends, and
    :func:`clear_stale_iteration` when the task was lost.

    Parameters
    ----------
    user : User
        The user whose selection is iterated.
    project : Project
        The project.
    refinement_id : int
        The user's refinement.
    active_iteration_id : int
        The iteration to continue, ``-1`` for the refinement's last one.
    """
    from literev.tasks import task_iterate_selection

    # TODO:  Check if the project has another step in progress,
    # if there is any this do nothing
    if project.step not in ["", "clustering", "plotting"]:
        return

    cache.set(_iterate_marker(project.pk), 1, ITERATE_MARKER_TTL_S)
    _set_step_number(project, ITERATE_STEP_NUMBER)
    transaction.on_commit(
        lambda: task_iterate_selection.delay(
            user.pk, project.pk, refinement_id, active_iteration_id
        )
    )
