"""Deleting an account deletes what the user asked, and nobody else's work."""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest

from django.test import override_settings

from literev.libs import project_cleanup
from literev.models import (
    Cluster,
    Document,
    LegalResearch,
    Project,
    ProjectDocumentRAG,
    ProjectRAG,
    ProjectRAGStats,
    User,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def leaver() -> User:
    return User.objects.create_user("leaver")


@pytest.fixture
def colleague() -> User:
    return User.objects.create_user("colleague")


def _project(user: User, **fields) -> Project:
    project = Project.objects.create(
        user=user, name="Mandat", query='"bail"', **fields
    )
    document = Document.objects.create(project=project)
    Cluster.objects.create(project=project)
    run = ProjectRAG.objects.create(
        project=project, user=user, query="Quel délai ?", status="completed"
    )
    ProjectDocumentRAG.objects.create(
        project_rag=run, document=document, answer="Trente jours"
    )
    ProjectRAGStats.objects.create(project_rag=run, user=user)
    return project


def _files(folder: Path, project: Project) -> list[Path]:
    paths = project_cleanup.project_files(project.pk)
    assert paths and all(path.parent == folder for path in paths)
    for path in paths:
        path.write_bytes(b"x")
    return paths


def test_the_account_goes_with_its_projects_questions_and_files(
    leaver: User,
    colleague: User,
    tmp_path: Path,
    django_capture_on_commit_callbacks,
) -> None:
    with override_settings(ARTICLE_DATA=tmp_path, PLOT_DATA=tmp_path):
        keyword = _project(leaver, actual_task_code="task-1")
        research = LegalResearch.objects.create(user=leaver, question="Q ?")
        analysis = _project(leaver, research=research)
        kept = _project(colleague)
        gone_files = _files(tmp_path, keyword) + _files(tmp_path, analysis)
        kept_files = _files(tmp_path, kept)
        # Asked by the leaver on a colleague's dossier, and the reverse.
        ProjectRAG.objects.create(project=kept, user=leaver, query="Secret ?")
        ProjectRAG.objects.create(
            project=keyword, user=colleague, query="Autre ?"
        )
        with (
            mock.patch.object(project_cleanup, "AsyncResult") as result,
            mock.patch.object(project_cleanup, "revoke_rag_task"),
            django_capture_on_commit_callbacks(execute=True),
        ):
            leaver.delete()

    assert list(Project.objects.all()) == [kept]
    assert {d.project_id for d in Document.objects.all()} == {kept.pk}
    assert {c.project_id for c in Cluster.objects.all()} == {kept.pk}
    [question] = ProjectRAG.objects.all()
    assert (question.project_id, question.user) == (kept.pk, colleague)
    assert ProjectDocumentRAG.objects.count() == 1
    assert ProjectRAGStats.objects.count() == 1
    result.assert_called_once_with("task-1")
    assert not any(path.exists() for path in gone_files)
    assert all(path.exists() for path in kept_files)


def test_a_deletion_rolled_back_keeps_the_files(
    leaver: User, tmp_path: Path, django_capture_on_commit_callbacks
) -> None:
    with override_settings(ARTICLE_DATA=tmp_path, PLOT_DATA=tmp_path):
        paths = _files(tmp_path, _project(leaver))
        with django_capture_on_commit_callbacks(execute=False) as callbacks:
            leaver.delete()
        assert all(path.exists() for path in paths)
        assert callbacks


def test_a_file_or_a_broker_that_fails_does_not_stop_the_rest(
    tmp_path: Path,
) -> None:
    with override_settings(ARTICLE_DATA=tmp_path, PLOT_DATA=tmp_path):
        first, *others = project_cleanup.project_files(7)
        first.mkdir()  # cannot be unlinked
        for path in others:
            path.write_bytes(b"x")
        with mock.patch.object(
            project_cleanup, "AsyncResult", side_effect=OSError("no broker")
        ):
            project_cleanup.clean_up_project(7, "task")
        assert not any(path.exists() for path in others)
