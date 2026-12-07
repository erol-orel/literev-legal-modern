from __future__ import annotations

import json

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from literev.models import (
    Document,
    Project,
    ProjectDocumentRAG,
    ProjectRAG,
    ProjectRefinement,
    RefinementIteration,
    TableChoice,
)


class RagWorkspaceApiTests(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="rag-user",
            email="rag@example.com",
            password="secure-password",
        )
        self.client.force_authenticate(user=self.user)

        self.project = Project.objects.create(
            user=self.user,
            name="RAG Project",
            query='"housing"',
            range_begin_date="2020-01-01",
            range_end_date="2020-12-31",
            total_documents=1,
            selected_indices=["chambre_administrative"],
            step="plotting",
            step_number=0,
            is_finish=True,
            natural_language_query="What is the ruling?",
        )
        self.refinement = ProjectRefinement.objects.create(
            project=self.project,
            owner=self.user,
            name="Refinement",
        )
        self.iteration = RefinementIteration.objects.create(
            refinement=self.refinement,
            number_documents=1,
            checked_documents_ids=[],
            excluded_documents_ids=[],
            new_neighbors_ids=[],
            result_documents_ids=[],
        )
        self.document = Document.objects.create(
            project=self.project,
            decision_type="Decision",
            procedure_type="Appeal",
            raw_document_text="Document body",
            decision_date="2020-01-01",
        )
        TableChoice.objects.create(
            user=self.user,
            project=self.project,
            document=self.document,
            is_check=True,
        )
        self.project_rag = ProjectRAG.objects.create(
            project=self.project,
            query="What is the ruling?",
            status="completed",
            summary_answer=json.dumps(
                {
                    "summary": "Summary text",
                    "considerations": [
                        {
                            "text": "Consideration",
                            "frequency": 1,
                            "percent": 50,
                            "procedure_types": ["Appeal"],
                        }
                    ],
                }
            ),
            num_documents=1,
            valid_answer_count=1,
        )
        ProjectDocumentRAG.objects.create(
            project_rag=self.project_rag,
            document=self.document,
            citation="Citation",
            answer="Answer",
        )

    def test_rag_context_endpoint_returns_payload(self) -> None:
        response = self.client.get(
            reverse("api-rag-context", args=[self.project.id])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(payload["project"]["id"], self.project.id)
        self.assertEqual(payload["number_documents"], 1)
        self.assertEqual(payload["refinement"]["id"], self.refinement.id)

    def test_rag_context_detail_includes_current_rag(self) -> None:
        response = self.client.get(
            reverse(
                "api-rag-context-detail",
                args=[self.project.id, self.project_rag.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(payload["current"]["id"], self.project_rag.id)
        self.assertEqual(payload["current"]["summary_text"], "Summary text")

    def test_rag_delete_endpoint_removes_entry(self) -> None:
        response = self.client.delete(
            reverse(
                "api-rag-delete",
                args=[self.project.id, self.project_rag.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(
            ProjectRAG.objects.filter(id=self.project_rag.id).exists()
        )


class RagRunAdmissionApiTests(APITestCase):
    """``POST /api/project-rags-by-project/<id>/`` admission rules."""

    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="rag-owner",
            email="owner@example.com",
            password="secure-password",
        )
        self.other_user = get_user_model().objects.create_user(
            username="rag-other",
            email="other@example.com",
            password="secure-password",
        )
        self.client.force_authenticate(user=self.user)
        self.project = self._project(self.user, "Mine")
        self.other_project = self._project(self.other_user, "Theirs")
        self.document = self._document(self.project)
        self.second_document = self._document(self.project)
        self.foreign_document = self._document(self.other_project)
        self.url = reverse("projectrag-by-project", args=[self.project.id])

        patcher = patch("literev.tasks.task_rag_result_table")
        self.task = patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def _project(user: object, name: str) -> Project:
        return Project.objects.create(
            user=user,
            name=name,
            query='"housing"',
            range_begin_date="2020-01-01",
            range_end_date="2020-12-31",
            total_documents=1,
            selected_indices=["chambre_administrative"],
            step="plotting",
            step_number=0,
            is_finish=True,
        )

    @staticmethod
    def _document(project: Project) -> Document:
        return Document.objects.create(
            project=project,
            decision_type="Decision",
            procedure_type="Appeal",
            raw_document_text="Document body",
            decision_date="2020-01-01",
        )

    def _post(self, documents_ids: object, query: str = "Quel droit ?"):
        return self.client.post(
            self.url,
            {"query": query, "documents_ids": documents_ids},
            format="json",
        )

    def test_starts_run_with_deterministic_task_id(self) -> None:
        response = self._post(
            [self.document.id, self.second_document.id, self.document.id]
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        rag_id = response.json()["id"]
        self.task.s.assert_called_once_with(
            rag_id, [self.document.id, self.second_document.id]
        )
        self.task.s.return_value.apply_async.assert_called_once_with(
            task_id=f"project-rag-{rag_id}"
        )

    def test_refuses_document_of_another_project(self) -> None:
        response = self._post([self.document.id, self.foreign_document.id])

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            ProjectRAG.objects.filter(project=self.project).exists()
        )
        self.task.s.assert_not_called()

    def test_refuses_empty_or_malformed_ids(self) -> None:
        for documents_ids in ([], "1,2", [True], [1.5], None):
            with self.subTest(documents_ids=documents_ids):
                response = self._post(documents_ids)
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST
                )
        self.task.s.assert_not_called()

    def test_refuses_second_run_while_one_is_active(self) -> None:
        running = ProjectRAG.objects.create(
            project=self.project, query="Autre ?", status="generating_scores"
        )

        response = self._post([self.document.id])

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.json()["active_rag_id"], running.id)
        self.task.s.assert_not_called()

    def test_stale_active_run_does_not_block(self) -> None:
        stale = ProjectRAG.objects.create(
            project=self.project, query="Autre ?", status="in-progress"
        )
        ProjectRAG.objects.filter(id=stale.id).update(
            created_at=timezone.now() - timedelta(days=2)
        )

        response = self._post([self.document.id])

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_reuses_completed_run_with_same_question_and_documents(
        self,
    ) -> None:
        done = ProjectRAG.objects.create(
            project=self.project, query="quel droit", status="completed"
        )
        ProjectDocumentRAG.objects.create(
            project_rag=done, document=self.document, answer="Answer"
        )

        response = self._post([self.document.id], query="  Quel   DROIT ? ")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["id"], done.id)
        self.task.s.assert_not_called()

    def test_other_document_set_starts_new_run(self) -> None:
        done = ProjectRAG.objects.create(
            project=self.project, query="quel droit", status="completed"
        )
        ProjectDocumentRAG.objects.create(
            project_rag=done, document=self.document, answer="Answer"
        )

        response = self._post([self.document.id, self.second_document.id])

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_non_member_cannot_start_run(self) -> None:
        self.client.force_authenticate(user=self.other_user)

        response = self._post([self.document.id])

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_delete_revokes_task(self) -> None:
        run = ProjectRAG.objects.create(
            project=self.project, query="Q ?", status="in-progress"
        )

        with patch("celery.result.AsyncResult") as async_result:
            response = self.client.delete(
                reverse("api-rag-delete", args=[self.project.id, run.id])
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        async_result.assert_called_once_with(f"project-rag-{run.id}")
        async_result.return_value.revoke.assert_called_once_with(
            terminate=True
        )
