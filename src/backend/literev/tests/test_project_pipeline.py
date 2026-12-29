"""The project pipeline: its failures, its limits and a deletion while it runs.

A project's pipeline (collect, answer its question, map its themes) ends
finished or failed, never « running » for good; it collects at most
``PROJECT_MAX_DOCUMENTS`` decisions, one page at a time; and a project
deleted while it runs stops it (the threads pool cannot kill a task).
"""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import joblib
import pytest

from django.contrib.auth.models import User
from django.test import override_settings

from literev import tasks
from literev.libs import project_cleanup, themes
from literev.libs.collectors import MetaData
from literev.models import Document, Project, ProjectRAG


def _metadata(doc_id: str, es_score: float = 1.0) -> MetaData:
    return MetaData(
        doc_id=doc_id,
        chamber="acjc",
        document_text=f"Texte {doc_id}.",
        document_html_text="",
        procedure_type=f"C/{doc_id}/2024",
        decision_type=f"ACJC/{doc_id}/2024",
        decision_date="2024-01-01",
        descriptors="",
        summary="",
        standards="",
        result="",
        es_score=es_score,
        record_key=doc_id,
        language="fr",
        citation="",
    )


class FakeCollector:
    """An index of ``pages`` scroll pages; ``fail`` raises instead."""

    pages: list[list[MetaData]] = []
    fail = False
    limits: list[int | None] = []

    def __init__(self, index_name: str, client: object = None) -> None:
        self.index_name = index_name

    def iter_document_pages(self, search, begin, end, limit=None):
        FakeCollector.limits.append(limit)
        if FakeCollector.fail:
            raise ConnectionError("Elasticsearch is down")
        yield from FakeCollector.pages


@pytest.fixture
def user(db) -> User:
    return User.objects.create_user(username="pipeline", password="pw")


@pytest.fixture
def project(user: User) -> Project:
    return Project.objects.create(
        user=user,
        name="Bail",
        query='"bail"',
        selected_indices=["chambre_civile"],
        is_running=True,
    )


@pytest.fixture
def collector():
    FakeCollector.pages = [[_metadata("1"), _metadata("2")], [_metadata("3")]]
    FakeCollector.fail = False
    FakeCollector.limits = []
    with mock.patch.object(tasks, "ElasticSearchCollector", FakeCollector):
        yield FakeCollector


def _collect(project: Project) -> bool:
    return tasks.back_get_documents.run(project.id)


@pytest.mark.django_db
def test_the_decisions_are_saved_page_by_page_up_to_the_limit(
    project: Project, collector, tmp_path: Path
) -> None:
    with override_settings(ARTICLE_DATA=tmp_path, PROJECT_MAX_DOCUMENTS=7):
        assert _collect(project) is True
    assert collector.limits == [7]
    assert Document.objects.filter(project=project).count() == 3
    assert (tmp_path / f"es_scores_project_{project.id}.pkl").exists()


@pytest.mark.django_db
def test_a_source_that_fails_fails_the_project_instead_of_finishing_it(
    project: Project, collector, tmp_path: Path
) -> None:
    collector.fail = True
    with (
        override_settings(ARTICLE_DATA=tmp_path),
        pytest.raises(tasks.CollectionFailed),
    ):
        _collect(project)
    # The chain's error callback then marks the project failed: no longer
    # running, so it can be started again.
    tasks.fail_project_pipeline.run(project.id)
    project.refresh_from_db()
    assert project.is_running is False
    assert project.is_finish is False
    assert project.step == tasks.FAILED_STEP


@pytest.mark.django_db
def test_a_project_deleted_while_collecting_stops_and_writes_nothing(
    project: Project, collector, tmp_path: Path
) -> None:
    def pages():
        yield [_metadata("1")]
        Project.objects.filter(pk=project.pk).delete()
        yield [_metadata("2")]

    collector.pages = pages()  # type: ignore[assignment]
    with override_settings(ARTICLE_DATA=tmp_path):
        assert _collect(project) is False
    assert not Project.objects.filter(pk=project.pk).exists()
    assert not Document.objects.filter(project_id=project.pk).exists()
    assert not (tmp_path / f"es_scores_project_{project.id}.pkl").exists()


@pytest.mark.django_db
def test_launching_marks_running_and_queues_once_committed(
    user: User, django_capture_on_commit_callbacks
) -> None:
    project = Project.objects.create(user=user, query='"bail"')
    with (
        mock.patch.object(tasks, "_queue_pipeline") as queue,
        django_capture_on_commit_callbacks(execute=True),
    ):
        assert tasks.launch_process(project) is True
        # Running before the commit: a caller waiting on a lock never
        # takes it for a stalled project.
        assert Project.objects.get(pk=project.pk).is_running is True
        assert tasks.launch_process(project) is False
    queue.assert_called_once_with(project.pk)


@pytest.mark.django_db
def test_launching_a_deleted_project_never_inserts_it_again(
    user: User,
) -> None:
    project = Project.objects.create(user=user, query='"bail"')
    Project.objects.filter(pk=project.pk).delete()
    with mock.patch.object(tasks, "_queue_pipeline") as queue:
        assert tasks.launch_process(project) is False
    assert not Project.objects.filter(pk=project.pk).exists()
    queue.assert_not_called()


@pytest.mark.django_db
def test_a_pipeline_that_cannot_be_queued_fails_the_project(
    project: Project,
) -> None:
    with mock.patch(
        "celery.canvas._chain.apply_async",
        side_effect=ConnectionError("no broker"),
    ):
        tasks._queue_pipeline(project.pk)
    project.refresh_from_db()
    assert project.is_running is False
    assert project.step == tasks.FAILED_STEP


@pytest.mark.django_db
def test_deleting_revokes_without_terminating_and_removes_the_scores(
    project: Project, tmp_path: Path, django_capture_on_commit_callbacks
) -> None:
    project.actual_task_code = "task-1"
    project.save()
    scores = tmp_path / f"es_scores_project_{project.id}.pkl"
    joblib.dump({1: 1.0}, scores)
    with (
        override_settings(ARTICLE_DATA=tmp_path, PLOT_DATA=tmp_path),
        mock.patch.object(project_cleanup, "AsyncResult") as result,
        django_capture_on_commit_callbacks(execute=True),
    ):
        tasks.running_delete(project.id)
    result.return_value.revoke.assert_called_once_with()
    assert not scores.exists()
    assert not Project.objects.filter(pk=project.pk).exists()


def _scored_project(
    user: User, tmp_path: Path, documents: int, question: str
) -> Project:
    project = Project.objects.create(
        user=user,
        query='"bail"',
        natural_language_query=question,
        selected_indices=["chambre_civile", "vd_tc"],
        is_running=True,
    )
    rows = Document.objects.bulk_create(
        [Document(project=project) for _ in range(documents)]
    )
    joblib.dump(
        {row.pk: float(index) for index, row in enumerate(rows)},
        tmp_path / f"es_scores_project_{project.id}.pkl",
    )
    return project


@pytest.mark.django_db
def test_the_question_is_asked_of_the_best_candidates_only(
    user: User, tmp_path: Path
) -> None:
    project = _scored_project(user, tmp_path, 200, "Quel délai ?")
    with (
        override_settings(ARTICLE_DATA=tmp_path),
        mock.patch("literev.libs.rag_pdf.RagAnswersManager") as manager,
    ):
        tasks.get_nl_rag_ans.run(project.id)
    asked = manager.call_args.kwargs["documents_ids"]
    assert len(asked) == (
        tasks.NL_RAG_ANSWERS * tasks.NL_RAG_CANDIDATES_PER_ANSWER
    )
    best = Document.objects.filter(project=project).order_by("-pk")[0]
    assert asked[0] == best.pk
    manager.return_value.run_pipeline.assert_called_once_with(max_doc_ans=10)


@pytest.mark.django_db
def test_a_failed_question_fails_its_run_and_lets_the_themes_run(
    user: User, tmp_path: Path
) -> None:
    # A research question can run past 500 characters.
    question = "Quelle indemnité pour une détention injustifiée ? " * 14
    project = _scored_project(user, tmp_path, 3, question)
    with (
        override_settings(ARTICLE_DATA=tmp_path),
        mock.patch("literev.libs.rag_pdf.RagAnswersManager") as manager,
    ):
        manager.return_value.run_pipeline.side_effect = TimeoutError
        assert tasks.get_nl_rag_ans.run(project.id) is None
    run = ProjectRAG.objects.get(project=project)
    assert run.query == question
    assert run.status == "failed"


@pytest.mark.django_db
def test_a_question_without_ranked_decisions_leaves_no_run(
    user: User, tmp_path: Path
) -> None:
    project = Project.objects.create(
        user=user, query='"bail"', natural_language_query="Quel délai ?"
    )
    with override_settings(ARTICLE_DATA=tmp_path):
        tasks.get_nl_rag_ans.run(project.id)
    assert not ProjectRAG.objects.filter(project=project).exists()


def test_the_embeddings_stop_once_the_project_is_deleted() -> None:
    documents = [
        Document(pk=index, raw_document_text="Texte.") for index in (1, 2)
    ]
    with (
        mock.patch.object(themes, "embed_texts") as embed,
        mock.patch.object(themes.cache, "get_many", return_value={}),
        pytest.raises(themes.ProjectDeleted),
    ):
        themes.decision_vectors(documents, keep_going=lambda: False)
    embed.assert_not_called()


@pytest.mark.django_db
def test_the_themes_ask_before_each_batch_whether_the_project_exists(
    project: Project,
) -> None:
    Document.objects.create(project=project, raw_document_text="Texte.")
    with mock.patch.object(
        themes, "decision_vectors", side_effect=themes.ProjectDeleted
    ) as vectors:
        with pytest.raises(themes.ProjectDeleted):
            themes.build_themes(project)
    keep_going = vectors.call_args.kwargs["keep_going"]
    assert keep_going() is True
    Project.objects.filter(pk=project.pk).delete()
    assert keep_going() is False


@pytest.mark.django_db
def test_a_pipeline_without_progress_is_marked_failed_when_read() -> None:
    import datetime

    from django.utils import timezone

    from literev.libs.project_listing import get_running_projects

    user = User.objects.create_user("stale-owner")
    now = timezone.now()

    def running(name: str, progress_at: datetime.datetime | None) -> Project:
        return Project.objects.create(
            user=user,
            name=name,
            query="bail",
            is_running=True,
            step="themes",
            progress_at=progress_at,
        )

    dead = running("dead", now - datetime.timedelta(hours=3))
    alive = running("alive", now - datetime.timedelta(minutes=5))
    unknown = running("unknown", None)
    with override_settings(PROJECT_STALE_AFTER_S=2 * 3600):
        listed = {project.name for project in get_running_projects(user)}
    assert listed == {"dead", "alive", "unknown"}
    dead.refresh_from_db()
    alive.refresh_from_db()
    unknown.refresh_from_db()
    assert (dead.is_running, dead.step) == (False, tasks.FAILED_STEP)
    assert (alive.is_running, alive.step) == (True, "themes")
    assert (unknown.is_running, unknown.step) == (True, "themes")


@pytest.mark.django_db
def test_each_step_records_the_pipeline_progress() -> None:
    project = Project.objects.create(name="p", query="bail")
    assert project.progress_at is None
    assert tasks.beat(project.pk) is True
    project.refresh_from_db()
    assert project.progress_at is not None
    project.delete()
    assert tasks.beat(project.pk) is False
