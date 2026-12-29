from __future__ import annotations

import logging

from collections.abc import Iterable, Iterator, Sequence
from datetime import date
from typing import TypeAlias

import numpy as np

from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Prefetch, prefetch_related_objects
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


class IterationUnavailable(Exception):
    """The next iteration of a selection cannot be prepared now."""


# The decision texts a list of decisions does not need.
HEAVY_TEXT_FIELDS = (
    "document_html_text",
    "prepared_for_ngrams",
    "preprocessed_document",
)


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
    # The shown decisions, in one query.
    prefetch_related_objects(
        tablechoice_items,
        Prefetch("document", Document.objects.defer(*HEAVY_TEXT_FIELDS)),
    )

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
            # What the page sends its verdicts with: the decision, not the
            # row, which is replaced when another selection is opened.
            "id": tablechoice_e.document_id,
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
    # Ties are broken by decision, so no decision changes page when verdicts
    # are saved; undated decisions come last either way.
    if order_by == "decision_date":
        return list(
            tablechoice.order_by(
                F("document__decision_date").asc(nulls_last=True),
                "document_id",
            )
        )
    if order_by == "-decision_date":
        return list(
            tablechoice.order_by(
                F("document__decision_date").desc(nulls_last=True),
                "document_id",
            )
        )
    ordered = tablechoice.order_by("document_id")
    if order_by == "es_score":
        return sort_by_es_score(project, ordered)
    return list(ordered)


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


def lock_selection(user: User) -> None:
    """Hold the user's open selections until the transaction ends.

    Two requests of one user (two tabs) then replace or change them one
    after the other.

    Parameters
    ----------
    user : User
        The user whose selections (``TableChoice``) are read or changed.
    """
    # NO KEY: rows referring to the user can still be written meanwhile.
    User.objects.select_for_update(no_key=True).only("pk").get(pk=user.pk)


def create_iteration(
    user: User,
    project: Project,
    refinement_id: int,
    parent_iteration: RefinementIteration | None = None,
) -> None:
    """Save the user's open selection as a new iteration, which it is then
    the working copy of.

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
    refused_documents_ids = ids(table_choice.filter(is_check=False))

    number_documents = table_choice.filter(to_display=True).count()

    iteration = RefinementIteration.objects.create(
        refinement_id=refinement_id,
        parent_iteration=parent_iteration,
        number_documents=number_documents,
        checked_documents_ids=checked_documents_ids,
        refused_documents_ids=refused_documents_ids,
        excluded_documents_ids=no_display,
        new_neighbors_ids=new_neighbors_ids,
        result_documents_ids=result_documents_ids,
    )
    table_choice.update(iteration=iteration)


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
    """Open the project's best decisions as the selection to question.

    They belong to no refinement: the one open before keeps its verdicts in
    its iteration.

    Parameters
    ----------
    user : User
        The user asking.
    project : Project
        The project.
    """
    all_documents = list(
        Document.objects.filter(project=project)
        .defer("raw_document_text", *HEAVY_TEXT_FIELDS)
        .order_by("id")
    )

    max_documents_number = min(10, len(all_documents))

    ranked_documents = rerank_documents(
        project, sort_documents_by_es_score(project, all_documents)
    )
    all_documents_ids = [
        doc.id for doc in ranked_documents[:max_documents_number]
    ]

    with transaction.atomic():
        lock_selection(user)
        TableChoice.objects.filter(user=user, project=project).delete()
        TableChoice.objects.bulk_create(
            TableChoice(
                user=user,
                project=project,
                document_id=document_id,
                is_check=True,
            )
            for document_id in all_documents_ids
        )


def open_selection(
    user: User,
    project: Project,
    refinement_id: int,
    iteration_id: int | None,
) -> RefinementIteration | None:
    """Open the iteration a request names, or its refinement's last one.

    An iteration that is not (or no longer, deleted in another tab) of the
    user's refinement opens the last one, so the verdicts sent with it are
    kept, and never written to another refinement.

    Parameters
    ----------
    user : User
        The user.
    project : Project
        The project.
    refinement_id : int
        The user's refinement.
    iteration_id : int | None
        The iteration asked for.

    Returns
    -------
    RefinementIteration | None
        The iteration opened; ``None`` when the refinement has none.
    """
    iterations = RefinementIteration.objects.filter(
        refinement_id=refinement_id,
        refinement__project=project,
        refinement__owner=user,
    )
    with transaction.atomic():
        lock_selection(user)
        wanted = None
        if iteration_id is not None:
            wanted = iterations.filter(pk=iteration_id).first()
        wanted = wanted or iterations.order_by("id").last()
        if wanted is None:
            return None
        return get_iteration(user, project, refinement_id, wanted.pk)


@transaction.atomic
def get_iteration(
    user: User,
    project: Project,
    refinement_id: int,
    iteration_id: int,
) -> RefinementIteration | None:
    """Make an iteration the user's open selection, with its verdicts.

    Nothing changes when it is open already. Every change of the open
    selection is saved in its iteration (:func:`save_verdicts`), so
    replacing its rows loses nothing.

    Parameters
    ----------
    user : User
        project owner.
    project : project object Model database
        The project object model where is used to store
        search query, status and related data.
    refinement_id : int
        Refinement object id which is related with the iterations.
    iteration_id : int
        The iteration to open.

    Returns
    -------
    RefinementIteration | None
        The iteration; ``None`` when it is not of the user's refinement of
        this project (nothing is opened then).
    """
    lock_selection(user)
    iteration = RefinementIteration.objects.filter(
        id=iteration_id,
        refinement_id=refinement_id,
        refinement__project=project,
        refinement__owner=user,
    ).first()
    if iteration is None:
        return None
    rows = TableChoice.objects.filter(user=user, project=project)
    if (
        rows.filter(iteration=iteration).exists()
        and not rows.exclude(iteration=iteration).exists()
    ):
        return iteration

    no_display_ids = set(iteration.excluded_documents_ids)
    no_initial_ids = set(iteration.new_neighbors_ids)
    verdicts = {
        **dict.fromkeys(iteration.checked_documents_ids, True),
        **dict.fromkeys(iteration.refused_documents_ids, False),
    }

    # Only the caller's rows: on a shared project every user keeps their own
    # selection (ADR 0011), so the iteration's flags are set on the rows built
    # here, never by an update over the project's documents.
    rows.delete()
    TableChoice.objects.bulk_create(
        (
            TableChoice(
                user=user,
                project=project,
                document_id=document_id,
                iteration=iteration,
                to_display=document_id not in no_display_ids,
                is_initial=document_id not in no_initial_ids,
                # A decision without a verdict is a "maybe" (None).
                is_check=verdicts.get(document_id),
            )
            for document_id in dict.fromkeys(iteration.result_documents_ids)
        ),
        batch_size=1000,
    )
    return iteration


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


@transaction.atomic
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
    lock_selection(user)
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
    """Write the verdicts of a page in the user's open selection.

    Parameters
    ----------
    user : User
        The user.
    project : Project
        The project.
    check_list_yes, check_list_no, check_list_maybe : list[int]
        The ids of the decisions (``Document``) kept, refused and left
        undecided; one that is not in the selection is ignored.
    """
    rows = TableChoice.objects.filter(user=user, project=project)
    for document_ids, verdict in (
        (check_list_yes, True),
        (check_list_no, False),
        (check_list_maybe, None),
    ):
        if document_ids:
            rows.filter(document_id__in=document_ids).update(is_check=verdict)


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
    lock_selection(user)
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

    # Another selection may have been opened since the request.
    get_iteration(user, project, refinement_id, parent_iteration.pk)
    update_document_to_display_table_choice(
        user=user,
        project=project,
    )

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


def save_verdicts(
    user: User, project: Project, iteration: RefinementIteration
) -> None:
    """Save the verdicts of the user's open selection in its iteration.

    Parameters
    ----------
    user : User
        The user.
    project : Project
        The project.
    iteration : RefinementIteration
        The iteration the open selection is the working copy of
        (:func:`open_selection`).
    """
    rows = TableChoice.objects.filter(
        user=user, project=project, iteration=iteration
    ).order_by("document_id")
    iteration.checked_documents_ids = list(
        rows.filter(is_check=True).values_list("document_id", flat=True)
    )
    iteration.refused_documents_ids = list(
        rows.filter(is_check=False).values_list("document_id", flat=True)
    )
    iteration.save(
        update_fields=["checked_documents_ids", "refused_documents_ids"]
    )


def can_iterate(project: Project) -> bool:
    """Whether a selection's next iteration can be prepared: the project is
    finished (its map gives the neighbours) and prepares no other one."""
    return project.is_finish and project.step_number != ITERATE_STEP_NUMBER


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

    Raises
    ------
    IterationUnavailable
        When the project is not finished, or already prepares an iteration.
    """
    from literev.tasks import task_iterate_selection

    clear_stale_iteration(project)
    # Before the state it belongs to: a state without its marker is stale.
    cache.set(_iterate_marker(project.pk), 1, ITERATE_MARKER_TTL_S)
    started = (
        Project.objects.filter(pk=project.pk, is_finish=True)
        .exclude(step_number=ITERATE_STEP_NUMBER)
        .update(step_number=ITERATE_STEP_NUMBER)
    )
    if not started:
        raise IterationUnavailable(
            "The project is not ready for a new iteration: its themes, or "
            "another iteration, are still being prepared. Your choices are "
            "saved; try again later."
        )
    project.step_number = ITERATE_STEP_NUMBER
    transaction.on_commit(
        lambda: task_iterate_selection.delay(
            user.pk, project.pk, refinement_id, active_iteration_id
        )
    )
