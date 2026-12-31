"""Starting, reading and deleting project RAG runs through the API.

A run reads only documents of its own project, a completed run of the same
question over the same documents is reused, a project runs one question at
a time, the RAG read endpoints only show runs the user may read, and a
deleted run stops (its task is revoked and never re-creates the row).
"""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from literev import tasks
from literev.libs.rag_answers import Answer
from literev.libs.rag_runs import rag_task_id
from literev.models import Document, Project, ProjectDocumentRAG, ProjectRAG

APPLY_ASYNC = "literev.tasks.task_rag_result_table.apply_async"


def _project(user, name: str) -> Project:
    return Project.objects.create(
        user=user,
        name=name,
        query='"bail"',
        selected_indices=["chambre_civile"],
    )


class RagRunApiTests(APITestCase):
    def setUp(self) -> None:
        users = get_user_model().objects
        self.user = users.create_user(username="owner", password="pw-owner")
        self.other = users.create_user(username="other", password="pw-other")
        self.project = _project(self.user, "Mine")
        self.documents = [
            Document.objects.create(project=self.project) for _ in range(2)
        ]
        self.other_project = _project(self.other, "Theirs")
        self.other_document = Document.objects.create(
            project=self.other_project
        )
        self.client.force_authenticate(user=self.user)
        self.url = reverse("projectrag-by-project", args=[self.project.id])

    def _ask(self, documents_ids: object, query: str = "Résiliation ?"):
        return self.client.post(
            self.url,
            {"query": query, "documents_ids": documents_ids},
            format="json",
        )

    def test_a_run_starts_with_its_own_task_id(self) -> None:
        ids = [doc.id for doc in self.documents]
        with (
            mock.patch(APPLY_ASYNC) as apply_async,
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self._ask([*ids, ids[0]])

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        run = ProjectRAG.objects.get(id=response.json()["id"])
        self.assertEqual(run.project, self.project)
        apply_async.assert_called_once_with(
            args=(run.id, ids), task_id=rag_task_id(run.id)
        )

    def test_a_pasted_question_loses_its_control_characters(self) -> None:
        with mock.patch(APPLY_ASYNC):
            response = self._ask([self.documents[0].id], "délai\x00 de congé")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["query"], "délai de congé")

    def test_document_ids_are_plain_numbers(self) -> None:
        for wrong in ("²", "1a", 10**20):
            self.assertEqual(
                self._ask([wrong]).status_code, status.HTTP_400_BAD_REQUEST
            )

    def test_documents_of_another_project_are_refused(self) -> None:
        with mock.patch(APPLY_ASYNC) as apply_async:
            response = self._ask(
                [self.documents[0].id, self.other_document.id]
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(ProjectRAG.objects.exists())
        apply_async.assert_not_called()

    def test_malformed_requests_are_refused(self) -> None:
        for documents_ids in ([], "1,2", [True], [0], [-3], ["x"], None):
            with self.subTest(documents_ids=documents_ids):
                response = self._ask(documents_ids)
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST
                )
        response = self._ask([self.documents[0].id], query="   ")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        response = self.client.post(
            self.url, [self.documents[0].id], format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(ProjectRAG.objects.exists())

    def test_another_users_project_is_forbidden(self) -> None:
        url = reverse("projectrag-by-project", args=[self.other_project.id])
        with mock.patch(APPLY_ASYNC) as apply_async:
            response = self.client.post(
                url,
                {"query": "Q ?", "documents_ids": [self.other_document.id]},
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        apply_async.assert_not_called()

    def test_a_second_question_waits_for_the_running_one(self) -> None:
        running = ProjectRAG.objects.create(
            project=self.project, query="Q1", status="questioning_documents"
        )
        with mock.patch(APPLY_ASYNC) as apply_async:
            response = self._ask([self.documents[0].id], query="Q2")

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.json()["active_rag_id"], running.id)
        self.assertEqual(ProjectRAG.objects.count(), 1)
        apply_async.assert_not_called()

    def test_a_completed_run_of_the_same_question_is_reused(self) -> None:
        done = ProjectRAG.objects.create(
            project=self.project, query="résiliation", status="completed"
        )
        for document in self.documents:
            ProjectDocumentRAG.objects.create(
                project_rag=done, document=document, answer="Réponse"
            )
        with mock.patch(APPLY_ASYNC) as apply_async:
            response = self._ask(
                [doc.id for doc in reversed(self.documents)],
                query="  Résiliation\u00a0? ",
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["id"], done.id)
        self.assertEqual(ProjectRAG.objects.count(), 1)
        apply_async.assert_not_called()

    def test_a_run_whose_model_calls_failed_is_asked_again(self) -> None:
        # A failed document answer or a failed summary is not reused: an
        # outage would otherwise answer every later identical question.
        failed_answer = ProjectRAG.objects.create(
            project=self.project, query="résiliation", status="completed"
        )
        ProjectDocumentRAG.objects.create(
            project_rag=failed_answer,
            document=self.documents[0],
            answer="Error generating response",
        )
        failed_summary = ProjectRAG.objects.create(
            project=self.project,
            query="résiliation",
            status="completed",
            summary_answer='{"summary": "x", "incomplete": true}',
        )
        ProjectDocumentRAG.objects.create(
            project_rag=failed_summary,
            document=self.documents[0],
            answer="Réponse",
        )
        with mock.patch(APPLY_ASYNC):
            response = self._ask([self.documents[0].id], query="Résiliation")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn(
            response.json()["id"], (failed_answer.id, failed_summary.id)
        )

    def test_a_long_question_is_asked_and_a_too_long_one_refused(
        self,
    ) -> None:
        # A research question can be 2,000 characters long.
        long_question = "Quelle indemnité ? " * 40
        with (
            mock.patch(APPLY_ASYNC),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self._ask([self.documents[0].id], query=long_question)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        run = ProjectRAG.objects.get(id=response.json()["id"])
        self.assertEqual(run.query, long_question.strip())

        run.status = "failed"
        run.save()
        response = self._ask([self.documents[0].id], query="x" * 4097)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_a_run_that_cannot_be_queued_fails_at_once(self) -> None:
        with (
            mock.patch(APPLY_ASYNC, side_effect=ConnectionError("no broker")),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self._ask([self.documents[0].id])
        run = ProjectRAG.objects.get(id=response.json()["id"])
        self.assertEqual(run.status, "failed")
        # The project is free for the next question.
        with mock.patch(APPLY_ASYNC):
            response = self._ask([self.documents[0].id], query="Autre ?")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_another_question_or_document_set_starts_a_run(self) -> None:
        done = ProjectRAG.objects.create(
            project=self.project, query="résiliation", status="completed"
        )
        ProjectDocumentRAG.objects.create(
            project_rag=done, document=self.documents[0], answer="Réponse"
        )
        with mock.patch(APPLY_ASYNC):
            other_set = self._ask(
                [doc.id for doc in self.documents], query="Résiliation ?"
            )
            other_question = self._ask(
                [self.documents[0].id], query="Résiliation anticipée ?"
            )

        self.assertEqual(other_set.status_code, status.HTTP_201_CREATED)
        # The first new run is still in progress: one question at a time.
        self.assertEqual(other_question.status_code, status.HTTP_409_CONFLICT)

    def test_finished_runs_do_not_block_a_new_question(self) -> None:
        for state in ("completed", "failed"):
            ProjectRAG.objects.create(
                project=self.project, query=state, status=state
            )
        with mock.patch(APPLY_ASYNC):
            response = self._ask([self.documents[0].id])

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_a_stale_run_is_failed_and_no_longer_blocks(self) -> None:
        stale = ProjectRAG.objects.create(
            project=self.project,
            query="Q1",
            status="in-progress",
            created_at=timezone.now() - timedelta(hours=7),
        )
        with mock.patch(APPLY_ASYNC):
            response = self._ask([self.documents[0].id], query="Q2")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        stale.refresh_from_db()
        self.assertEqual(stale.status, "failed")

    def test_the_status_endpoint_fails_a_stale_run(self) -> None:
        stale = ProjectRAG.objects.create(
            project=self.project,
            query="Q1",
            status="questioning_documents",
            created_at=timezone.now() - timedelta(hours=7),
        )
        response = self.client.get(
            reverse(
                "projectrag-by-project-rag-id",
                args=[self.project.id, stale.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["status"], "failed")

    def test_deleting_a_run_revokes_its_task(self) -> None:
        run = ProjectRAG.objects.create(
            project=self.project, query="Q", status="questioning_documents"
        )
        with (
            mock.patch("config.celery.app.control.revoke") as revoke,
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.client.delete(
                reverse("api-rag-delete", args=[self.project.id, run.id])
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        revoke.assert_called_once_with(rag_task_id(run.id))
        self.assertFalse(ProjectRAG.objects.filter(id=run.id).exists())

    def test_a_deletion_stands_when_the_broker_is_down(self) -> None:
        run = ProjectRAG.objects.create(project=self.project, query="Q")
        with (
            mock.patch(
                "config.celery.app.control.revoke",
                side_effect=ConnectionError("broker down"),
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.client.delete(
                reverse("api-rag-delete", args=[self.project.id, run.id])
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(ProjectRAG.objects.filter(id=run.id).exists())


class RagReadEndpointsTests(APITestCase):
    """``project-rags`` and ``project-documents-rag`` show only own runs."""

    def setUp(self) -> None:
        users = get_user_model().objects
        self.user = users.create_user(username="reader", password="pw-r")
        other = users.create_user(username="stranger", password="pw-s")
        mine = _project(self.user, "Mine")
        theirs = _project(other, "Theirs")
        self.my_run = ProjectRAG.objects.create(project=mine, query="Mine ?")
        self.their_run = ProjectRAG.objects.create(
            project=theirs, query="Their confidential question ?"
        )
        self.my_answer = ProjectDocumentRAG.objects.create(
            project_rag=self.my_run,
            document=Document.objects.create(project=mine),
            answer="Mine",
        )
        self.their_answer = ProjectDocumentRAG.objects.create(
            project_rag=self.their_run,
            document=Document.objects.create(project=theirs),
            answer="Theirs",
        )
        self.client.force_authenticate(user=self.user)

    def test_runs_list_only_the_users_runs(self) -> None:
        response = self.client.get(reverse("projectrag-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([r["id"] for r in response.json()], [self.my_run.id])
        detail = self.client.get(
            reverse("projectrag-detail", args=[self.their_run.id])
        )
        self.assertEqual(detail.status_code, status.HTTP_404_NOT_FOUND)

    def test_answers_of_another_users_run_are_hidden(self) -> None:
        url = reverse("projectdocumentsrag-list")
        response = self.client.get(url, {"project_rag": self.their_run.id})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), [])
        mine = self.client.get(url, {"project_rag": self.my_run.id})
        self.assertEqual([a["id"] for a in mine.json()], [self.my_answer.id])

    def test_runs_and_answers_cannot_be_changed_through_these_routes(
        self,
    ) -> None:
        run_url = reverse("projectrag-detail", args=[self.my_run.id])
        answer_url = reverse(
            "projectdocumentsrag-detail", args=[self.my_answer.id]
        )
        for url in (run_url, answer_url):
            with self.subTest(url=url):
                self.assertEqual(
                    self.client.patch(url, {"answer": "x"}).status_code,
                    status.HTTP_405_METHOD_NOT_ALLOWED,
                )
                self.assertEqual(
                    self.client.delete(url).status_code,
                    status.HTTP_405_METHOD_NOT_ALLOWED,
                )
        self.assertTrue(ProjectRAG.objects.filter(id=self.my_run.id).exists())


class DeletedRunStopsTests(TransactionTestCase):
    """A run deleted while its task runs is not re-created by the task.

    A ``TransactionTestCase``: the task runs in autocommit, as in a worker,
    so the failed forced update does not break a wrapping transaction.
    """

    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="deleter", password="pw-d"
        )
        self.project = _project(self.user, "Mine")
        self.document = Document.objects.create(project=self.project)
        self.run = ProjectRAG.objects.create(project=self.project, query="Q")

    def test_a_run_stops_without_recreating_itself(self) -> None:
        for sources, worker in (
            (["chambre_penale"], "section_rag.answer_in_parts"),
            (["bundesgericht"], "rag_answers.answer_decision"),
        ):
            with self.subTest(worker=worker):
                self.project.selected_indices = sources
                self.project.save()
                run_id = ProjectRAG.objects.create(
                    project=self.project, query="Q"
                ).pk

                def answer(*_args: object, run_id: int = run_id) -> Answer:
                    ProjectRAG.objects.filter(id=run_id).delete()
                    return Answer("Oui.", valid=True)

                with (
                    mock.patch(
                        "literev.libs.rag_answers.is_closed_question",
                        return_value=False,
                    ),
                    mock.patch(
                        f"literev.libs.{worker}", side_effect=answer
                    ) as asked,
                ):
                    result = tasks.task_rag_result_table(
                        run_id, [self.document.id]
                    )

                asked.assert_called_once()
                self.assertEqual(result, run_id)
                self.assertFalse(ProjectRAG.objects.filter(id=run_id).exists())

    def test_a_run_deleted_before_it_starts_is_skipped(self) -> None:
        run_id = self.run.id
        self.run.delete()

        self.assertEqual(
            tasks.task_rag_result_table(run_id, [self.document.id]), run_id
        )
        self.assertFalse(ProjectRAG.objects.filter(id=run_id).exists())
