import dataclasses
import logging
import os

from datetime import date
from typing import Any, Iterator

from celery import chain
from celery.result import AsyncResult
from django.conf import settings
from django.db import transaction
from django.db.models.query import QuerySet
from django.utils import timezone

# Local imports
from config.celery import app
from literev.libs.collectors import ElasticSearchCollector
from literev.libs.data_files import get_es_scores
from literev.libs.pipeline import pipeline_fields
from literev.libs.project_documents import ProjectDocuments
from literev.libs.research.runner import execute_research
from literev.libs.utils import (
    get_shared_projects_ids,
    is_corpus_project,
    update_es_scores_file,
    update_task_code,
)
from literev.models import (
    Document,
    Project,
    ProjectRAG,
    User,
)
from literev.task_clustering import back_building_themes

logger = logging.getLogger(__name__)

CLUSTERING_MIN_DOCUMENTS = settings.CLUSTERING_MIN_DOCUMENTS


def running_delete(project_id: str | int) -> None:
    """Delete a project, stop its pipeline and remove its files.

    A queued pipeline step is revoked. A step already running cannot be
    killed (the worker's threads pool cannot terminate a task): it notices
    the project is gone at its next page, batch or stage and stops
    (:func:`back_get_documents`, :func:`get_nl_rag_ans`,
    ``back_building_themes``). A shared project is never deleted.
    """
    if int(project_id) in get_shared_projects_ids():
        return

    project = Project.objects.filter(pk=project_id).first()

    if not project:
        logging.debug(f"There is no project with id: {project_id}")
        return

    task_id = project.actual_task_code
    if task_id:
        try:
            AsyncResult(task_id).revoke()
        except Exception as error:  # the deletion stands without a broker
            logger.warning(
                "Could not revoke the task of project %s (%s).",
                project_id,
                type(error).__name__,
            )

    Project.objects.filter(pk=project_id).delete()

    plot_path = settings.PLOT_DATA / f"{project_id}_plot.html"
    div_path = settings.PLOT_DATA / f"{project_id}_div.html"
    script_path = settings.PLOT_DATA / f"{project_id}_script.html"
    hdbscan_scores_path = (
        settings.ARTICLE_DATA / f"hdbscan_scores_project_{project_id}.pkl"
    )
    list_id_docs_path = (
        settings.ARTICLE_DATA / f"id_list_project_{project_id}.pkl"
    )
    tf_idf_path = settings.ARTICLE_DATA / f"tf_idf_project_{project_id}.pkl"
    columns_name_path = (
        settings.ARTICLE_DATA / f"column_name_project_{project_id}.pkl"
    )
    es_scores_path = (
        settings.ARTICLE_DATA / f"es_scores_project_{project_id}.pkl"
    )

    paths = [
        plot_path,
        div_path,
        script_path,
        hdbscan_scores_path,
        list_id_docs_path,
        tf_idf_path,
        columns_name_path,
        es_scores_path,
    ]

    for path in paths:
        if os.path.isfile(path):
            os.remove(path)


def remove_all_finished_projects(user: User) -> None:
    projects_query = Project.objects.filter(user=user, is_finish=True)

    for project in projects_query:
        running_delete(project.id)


# The step a project whose pipeline failed shows; it is then neither running
# nor finished, so it can be started again (« Relancer », or the dossier's
# analysis, ``literev.libs.research.analysis``).
FAILED_STEP = "failed"


def launch_process(project: Project) -> bool:
    """
    Initiates the document processing workflow for a given project.

    The project is marked running by a filtered ``UPDATE`` (a project
    deleted meanwhile is never inserted again) in the caller's transaction,
    and its pipeline is queued once that transaction commits. A failed step
    marks the project failed (:func:`fail_project_pipeline`).

    Parameters
    ----------
    project : Project
        The project instance containing details about the project.

    Returns
    -------
    bool
        True if the process was successfully started, False otherwise.
    """
    logger.info(f"Starting process for project {project.id}.")

    started = Project.objects.filter(
        pk=project.pk, is_running=False, is_finish=False
    ).update(is_running=True, progress_at=timezone.now())
    if not started:
        return False
    project.is_running = True
    project_id = project.pk
    transaction.on_commit(lambda: _queue_pipeline(project_id))

    logger.info(f"Processing workflow initiated for project {project.id}.")
    return True


def _queue_pipeline(project_id: int) -> None:
    """Queue the project's pipeline: collect, answer its question, map its
    themes; any step that fails marks the project failed."""
    task_chain = chain(
        back_get_documents.si(project_id),
        get_nl_rag_ans.si(project_id),
        back_building_themes.si(project_id),
    ).on_error(fail_project_pipeline.si(project_id))
    try:
        task_chain.apply_async()
    except Exception as error:
        logger.error(
            "Could not queue the pipeline of project %s (%s).",
            project_id,
            type(error).__name__,
        )
        mark_pipeline_failed(project_id)


def mark_pipeline_failed(project_id: int) -> None:
    """Mark an unfinished project's pipeline failed: no longer running, so
    it can be started again."""
    Project.objects.filter(pk=project_id, is_finish=False).update(
        is_running=False, step=FAILED_STEP, actual_task_code=""
    )


@app.task
def fail_project_pipeline(project_id: int) -> None:
    """Error callback of a project's pipeline (:func:`launch_process`)."""
    logger.error("The pipeline of project %s failed.", project_id)
    mark_pipeline_failed(project_id)


def restart_pipeline(project_id: int) -> Project | None:
    """Start a project's pipeline again, from the start.

    The project is replaced by a new one with the same search
    (:func:`~literev.libs.pipeline.pipeline_fields`), whose pipeline is
    started; the old one is deleted with its documents, themes and
    questions, and its steps still running stop at their next check.

    Parameters
    ----------
    project_id
        The project to start again; a finished one is not.

    Returns
    -------
    Project | None
        The new project, ``None`` when there was nothing to restart.
    """
    with transaction.atomic():
        project = (
            Project.objects.select_for_update()
            .filter(pk=project_id, is_finish=False)
            .first()
        )
        if project is None or project.pk in get_shared_projects_ids():
            return None
        fresh = Project.objects.create(**pipeline_fields(project))
        running_delete(project.pk)
        launch_process(fresh)
    logger.info("Project %s restarted as project %s.", project_id, fresh.pk)
    return fresh


def seeded_documents(
    collector: ElasticSearchCollector,
    index: str,
    seeds: list[dict[str, Any]],
) -> list[Any]:
    """The decisions of ``seeds`` held by ``index``, collected by
    ``record_key``; each scored by its place among the seeds (the first
    highest), so the project's order is the research's."""
    ranks = {
        str(seed.get("record_key")): int(seed.get("rank") or 0)
        for seed in seeds
        if seed.get("source") == index
    }
    total = len(seeds) + 1
    return [
        dataclasses.replace(
            document,
            es_score=float(total - ranks.get(document.record_key, total - 1)),
        )
        for document in collector.collect_by_record_keys(list(ranks))
    ]


class CollectionFailed(Exception):
    """Collecting a project's decisions failed for some of its sources."""


def _project_exists(project_id: int) -> bool:
    """Whether the project is still there; records its progress."""
    return beat(project_id)


def beat(project_id: int) -> bool:
    """Record that a project's pipeline made progress; ``False`` when the
    project was deleted (the pipeline then stops)."""
    return bool(
        Project.objects.filter(pk=project_id).update(
            progress_at=timezone.now()
        )
    )


def _document_pages(
    collector: ElasticSearchCollector,
    project: Project,
    index: str,
    limit: int | None,
) -> Iterator[list[Any]]:
    """The decisions ``project`` collects from ``index``, page by page."""
    if project.seed_decisions:
        yield seeded_documents(collector, index, project.seed_decisions)
    elif is_corpus_project(project):
        yield from collector.iter_all_document_pages()
    else:
        yield from collector.iter_document_pages(
            project.query,
            project.range_begin_date,
            project.range_end_date,
            limit=limit,
        )


@app.task(bind=True)
def back_get_documents(self, project_id: int) -> bool:
    """
    Fetches documents based on the project's criteria for each selected index and saves them into the database.

    The decisions are saved one scroll page at a time, at most
    ``PROJECT_MAX_DOCUMENTS`` of them (a corpus project of a whole source
    has no limit). The collection stops when the project is deleted.

    Parameters
    ----------
    project_id : int
        The ID of the project for which documents are fetched.

    Returns
    -------
    bool
        True if documents were successfully fetched and saved, False when
        the project was deleted meanwhile.

    Raises
    ------
    CollectionFailed
        When a source could not be read: the project is marked failed
        (the chain's error callback) instead of finishing without them.
    """

    project = Project.objects.filter(id=project_id).first()
    if project is None:
        return False
    Project.objects.filter(pk=project_id).update(
        step="getting_documents", progress_at=timezone.now()
    )

    update_task_code(project, self.request.id)

    logger.info(
        "Starting document collection for project %s (%d-character query).",
        project_id,
        len(project.query or ""),
    )

    failed_indices = []
    saved = ProjectDocuments(project)
    limit = (
        None
        if is_corpus_project(project)
        else int(settings.PROJECT_MAX_DOCUMENTS)
    )

    for index in project.selected_indices:
        logger.info(f"Processing index: {index}")
        try:
            collector = ElasticSearchCollector(index_name=index)
            remaining = None if limit is None else limit - saved.count
            if remaining is not None and remaining <= 0:
                logger.warning(
                    "Project %s reached %d documents: %s not collected.",
                    project_id,
                    limit,
                    index,
                )
                continue
            for page in _document_pages(collector, project, index, remaining):
                if not _project_exists(project_id):
                    logger.info(
                        "Project %s was deleted: collection stopped.",
                        project_id,
                    )
                    return False
                saved.save(index, page)

            logger.info(f"Successfully saved documents for index: {index}")

        except Exception as e:
            logger.error(
                "Failed to collect documents for index %s (%s).",
                index,
                type(e).__name__,
            )
            failed_indices.append(index)

    if not _project_exists(project_id):
        return False

    # One document per decision held by two of the indexes.
    saved.finish()

    if failed_indices:
        raise CollectionFailed(
            f"Document collection failed for indices: {', '.join(failed_indices)}"
        )

    logger.info(
        f"Document collection and saving completed successfully for project {project_id}"
    )
    return True


def get_top_docs_by_es(
    project: Project, documents: list[Document], n: int = 1
) -> list[Document]:
    scores = get_es_scores(project)

    if scores:
        from literev.libs.scoring import sort_documents_by_es_score

        sorted_tablechoice = sort_documents_by_es_score(project, documents)
        top10_docs = sorted_tablechoice[:n]
        return top10_docs

    return []


def _section_source_for(selected_indices: list[str]) -> str | None:
    """Return the source that should drive the section-based RAG pipeline.

    Only a single-source project can use it: ``CustomRagAnswersGenerator``
    reads every document's sections from ONE source's ``<source>_sections``
    index, so the decisions of any other source would be
    answered without context. A project over several sources therefore uses
    the generic ``RagAnswersManager``, which reads each decision's own text
    (``None``). ``Document.chamber`` cannot split a project by source instead:
    it holds the importer's ``collector_name`` (``ata`` for Geneva), not the
    source key.

    The single source qualifies only when it is section-capable *and* its
    ``<source>_sections`` index actually exists and is non-empty. This lets
    a source join the section pipeline transparently once its section index
    is built, while falling back to the generic pipeline until then — so a
    project always yields answers.
    """
    from literev.libs.es_section_retrieval import has_section_index
    from literev.libs.geneva_update import GENEVA_CHAMBER_SOURCES
    from literev.libs.search import SECTION_SOURCES

    sources = list(dict.fromkeys(str(source) for source in selected_indices))
    if len(sources) > 1:
        logging.info(
            "Project searches %d sources (%s); using the generic RAG pipeline, "
            "which reads each decision's own text.",
            len(sources),
            ", ".join(sources),
        )
        return None
    for source in sources:
        if source not in SECTION_SOURCES:
            continue
        if has_section_index(source):
            return source
        # Section-eligible source without a usable section index: the
        # project will fall back to the generic (lower-quality) RAG pipeline.
        # For the Geneva chambers this should never happen in a correct
        # deployment, so flag it loudly; a missing chamber index is the usual
        # cause of "answers/summaries look thinner than production".
        if source in GENEVA_CHAMBER_SOURCES:
            logging.warning(
                "Section index missing/empty for Geneva chamber %r; falling "
                "back to the generic RAG pipeline (thinner answers and "
                "summaries). Restore its <source>_sections index to restore "
                "full-quality section answers.",
                source,
            )
        else:
            logging.info(
                "Section index not built for %r yet; using the generic "
                "RAG pipeline until they are.",
                source,
            )
    return None


# The natural-language question of a project is answered from at most this
# many decisions, and only the best ES-ranked candidates (this many per answer)
# are asked: a project of thousands of decisions is never asked through.
NL_RAG_ANSWERS = 10
NL_RAG_CANDIDATES_PER_ANSWER = 5


@app.task(bind=True)
def get_nl_rag_ans(self, project_id: int) -> None:
    """Answer the project's natural-language question from its best
    decisions (a run of « Interroger »).

    The answer is optional: a failure marks the run failed and returns, so
    the pipeline goes on to the themes. A project deleted meanwhile, or a
    run the user deleted, stops it quietly.
    """
    logging.info("Starting NL RAG ANS")
    project = Project.objects.filter(id=project_id).first()

    if project is None or not project.natural_language_query:
        return None

    Project.objects.filter(pk=project_id).update(
        step="question-answering", progress_at=timezone.now()
    )
    update_task_code(project, self.request.id)

    # Only the primary key is needed here: ``get_top_docs_by_es`` ranks by the
    # persisted ES score keyed on ``document.id`` and we immediately reduce to
    # ``docs_ids`` below.
    documents = Document.objects.filter(project=project).only("id")
    number_documents = documents.count()
    max_doc_ans = min(NL_RAG_ANSWERS, number_documents)

    top_docs = get_top_docs_by_es(
        project,
        list(documents),
        max_doc_ans * NL_RAG_CANDIDATES_PER_ANSWER,
    )
    if not top_docs:
        return None

    docs_ids = [doc.id for doc in top_docs]
    project_rag: ProjectRAG | None = None
    try:
        project_rag, _ = ProjectRAG.objects.get_or_create(
            project=project,
            query=project.natural_language_query,
            defaults={"user": project.user},
        )
        section_source = _section_source_for(project.selected_indices)
        if section_source:
            from literev.libs.rag_pdf import CustomRagAnswersGenerator

            rag_op = CustomRagAnswersGenerator(
                project_rag_id=project_rag.id,
                documents_ids=docs_ids,
                chambre_name=section_source,
            )
            rag_op.get_and_save_answers_from_documents(max_doc_ans=max_doc_ans)
        else:
            from literev.libs.rag_pdf import RagAnswersManager

            rag = RagAnswersManager(
                project_rag_id=project_rag.id,
                documents_ids=docs_ids,
            )
            rag.run_pipeline(max_doc_ans=max_doc_ans)
    except Exception as error:
        if project_rag is None:
            logging.error(
                "[get_nl_rag_ans] project %s: the question was not asked "
                "(%s).",
                project_id,
                type(error).__name__,
            )
            return None
        if not ProjectRAG.objects.filter(pk=project_rag.pk).exists():
            # Deleted while it ran (by the user, or with its project).
            logging.info(
                "[get_nl_rag_ans] project %s: stopped, the run was deleted.",
                project_id,
            )
            return None
        logging.error(
            "[get_nl_rag_ans] project %s: the question failed (%s).",
            project_id,
            type(error).__name__,
        )
        ProjectRAG.objects.filter(pk=project_rag.pk).update(status="failed")

    return None


@app.task
def task_rag_result_table(
    project_rag_id: int,
    document_ids: list[int],
) -> int:
    """Run RAG for the data from result table."""
    try:
        project_rag = ProjectRAG.objects.get(id=project_rag_id)
        section_source = _section_source_for(
            project_rag.project.selected_indices
        )
        if section_source:
            from literev.libs.rag_pdf import CustomRagAnswersGenerator

            rag = CustomRagAnswersGenerator(
                project_rag_id,
                document_ids,
                section_source,
            )
            rag.get_and_save_answers_from_documents()
        else:
            from literev.libs.rag_pdf import RagAnswersManager

            rag = RagAnswersManager(  # type: ignore
                project_rag_id=project_rag.id,
                documents_ids=document_ids,
            )
            rag.run_pipeline()  # type: ignore

    except Exception as e:
        if not ProjectRAG.objects.filter(id=project_rag_id).exists():
            # The run was deleted while it ran: its next write failed on
            # purpose (``force_update``), so stop without an error.
            logging.info(
                "[task_rag_result_table] (#%s) stopped: the run was deleted.",
                project_rag_id,
            )
            return project_rag_id
        logging.error(
            "[task_rag_result_table] (#%s) failed (%s).",
            project_rag_id,
            type(e).__name__,
        )
        project_rag_fallback = ProjectRAG.objects.filter(
            id=project_rag_id
        ).first()
        if project_rag_fallback:
            project_rag_fallback.status = "failed"
            project_rag_fallback.save()
        raise e

    return project_rag_id


@app.task
def task_iterate_selection(
    user_id: int,
    project_id: int,
    refinement_id: int,
    parent_iteration_id: int,
) -> None:
    """Prepare the next iteration of a user's selection (selection page).

    Parameters
    ----------
    user_id : int
        The user whose selection is iterated.
    project_id : int
        The project.
    refinement_id : int
        The user's refinement.
    parent_iteration_id : int
        The iteration to continue, ``-1`` for the refinement's last one.
    """
    from literev.libs.table_choice import back_process_iterate

    user = User.objects.filter(pk=user_id).first()
    project = Project.objects.filter(pk=project_id).first()
    if user is None or project is None:
        return
    back_process_iterate(user, project, refinement_id, parent_iteration_id)


@app.task(bind=True)
def back_get_update_documents(
    self,
    old_project_id: int,
    new_project_id: int,
    pair_document_ids: list[tuple[int, int]],
) -> bool:
    """
    Fetches documents based on the project's criteria for each selected index and saves them into the database.

    Parameters
    ----------
    old_project_id : int
        The ID of the project for which documents are being updated.
    new_project_id : int
        The ID of the project which will be the updated version for old project
        and will fetch new documents.

    Returns
    -------
    bool
        True if documents were successfully fetched and saved, False otherwise.
    """

    old_project = Project.objects.get(id=old_project_id)
    new_project = Project.objects.get(id=new_project_id)

    update_task_code(new_project, self.request.id)

    indices = new_project.selected_indices
    new_project_query = new_project.query
    start_date = old_project.range_end_date
    end_date = new_project.range_end_date

    logger.info(
        "Starting document collection for project %s (%d-character query).",
        old_project_id,
        len(new_project_query or ""),
    )

    failed_indices = []
    saved = ProjectDocuments(new_project)

    for index in indices:
        logger.info(f"Processing index: {index}")
        try:
            collector = ElasticSearchCollector(index_name=index)

            documents = collector.collect_documents(
                new_project_query, start_date, end_date
            )

            saved.save(index, documents)

            logger.info(f"Successfully saved documents for index: {index}")

        except Exception as e:
            logger.error(
                "Failed to collect documents for index %s (%s).",
                index,
                type(e).__name__,
            )
            failed_indices.append(index)

    # One document per decision held by two of the indexes.
    saved.finish()

    if failed_indices:
        logger.error(
            f"Document collection failed for indices: {', '.join(failed_indices)}"
        )
        return False

    update_es_scores_file(old_project_id, new_project_id, pair_document_ids)

    new_project.step = "preparing"
    new_project.save()
    logger.info(
        f"Document collection and saving completed successfully for project {new_project_id}"
    )
    return True


def divide_in_chunks_query(
    query_set: QuerySet[Document], batch_size: int = 500
) -> Iterator[list[Document]]:
    """Divides a list into chuncks.

    Parameters
    ----------
    query_set : QuerySet[Document]
        QuerySet containing Document objects.
    batch_size : int
        size of chunks

    Returns
    -------
    Iterator[list[Document]]
        A chunked Document list.
    """
    total = query_set.count()

    for i in range(0, total, batch_size):
        end = min(i + batch_size, total)
        yield list(query_set[i:end])


def launch_update_process(
    old_project: Project, new_name: str, new_number_docs: int
) -> bool:
    """
    Creates a new project which is the updated version of project.

    Parameters
    ----------
    project : Project
        The project instance containing details about the project.
    new_name: str
        New name for the updated project.
    new_number_docs : int
        The new estimated total number of documents for the
        updated project.

    Returns
    -------
    bool
        True if the process was successfully started, False otherwise.
    """

    today = date.today()

    new_project = Project.objects.create(
        user=old_project.user,
        name=new_name,
        query=old_project.query,
        range_begin_date=old_project.range_begin_date,
        range_end_date=today,
        total_documents=new_number_docs,
        selected_indices=old_project.selected_indices,
    )

    documents = Document.objects.filter(project=old_project)

    pair_document_ids = []
    # Copy documents from the old project to the new project
    for documents_list in divide_in_chunks_query(documents):
        new_documents_obj = []
        for document in documents_list:
            new_documents_obj.append(
                Document(
                    project=new_project,
                    decision_type=document.decision_type,
                    decision_date=document.decision_date,
                    procedure_type=document.procedure_type,
                    descriptors=document.descriptors,
                    standards=document.standards,
                    result=document.result,
                    raw_document_id=document.raw_document_id,
                    raw_document_text=document.raw_document_text,
                    document_html_text=document.document_html_text,
                    procedure_year=document.procedure_year,
                    chamber=document.chamber,
                    record_key=document.record_key,
                    language=document.language,
                )
            )

        new_documents = Document.objects.bulk_create(new_documents_obj)

        for new_document, old_document in zip(new_documents, documents_list):
            pair_document_ids.append((old_document.id, new_document.id))

    with transaction.atomic():
        if new_project.is_finish or new_project.is_running:
            return False

        # Pass the selected_indices as an argument to the first task
        task_chain = chain(
            back_get_update_documents.si(
                old_project.id, new_project.id, pair_document_ids
            ),
            back_building_themes.si(new_project.id),
        )

        task_chain.apply_async()
        new_project.is_running = True
        new_project.save()

    logger.info(f"Processing workflow initiated for project {new_project.id}.")

    return True


# Celery enforces these limits on a prefork worker only; the threads pool the
# compose deployment runs ignores them, so the job also enforces
# RESEARCH_TIME_LIMIT_S itself (``runner.ProgressRecorder``). The hard limit
# leaves the soft limit's handler a minute to record the failure; a job
# killed by it is expired on the next read
# (``literev.libs.research.service.expire_stale_research``).
@app.task(
    soft_time_limit=settings.RESEARCH_TIME_LIMIT_S,
    time_limit=settings.RESEARCH_TIME_LIMIT_S + 60,
)
def run_legal_research(research_id: int) -> None:
    """Run the legal research assistant for one ``LegalResearch`` row.

    Queued by ``POST /api/project/research/``. Runs ``lr_research`` and stores
    the memo, or a readable error, on the row (see
    ``literev.libs.research.runner.execute_research``).

    Parameters
    ----------
    research_id
        Primary key of the pending ``LegalResearch``.
    """
    execute_research(research_id)
