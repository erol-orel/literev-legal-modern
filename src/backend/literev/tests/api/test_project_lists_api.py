from __future__ import annotations

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from literev.models import Cluster, ClusterElement, Document, Project


class ProjectListsApiTests(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="project-list-user",
            email="project-list@example.com",
            password="secure-password",
        )
        # Corpus projects are shared only when a staff member started them.
        self.other_user = get_user_model().objects.create_user(
            username="other-user",
            email="other@example.com",
            password="secure-password",
            is_staff=True,
        )
        self.client.force_authenticate(user=self.user)

        self.running_project = Project.objects.create(
            user=self.user,
            name="Running Alpha",
            query='"alpha"',
            total_documents=10,
            step="getting_documents",
            selected_indices=["chambre_administrative"],
        )
        Document.objects.create(project=self.running_project)
        Document.objects.create(project=self.running_project)

        self.shared_running_project = Project.objects.create(
            user=self.other_user,
            name="Shared Running",
            query="#PROCESS-ALL-CORPUS-LITEREV-00",
            total_documents=4,
            step="themes",
            selected_indices=["chambre_civile"],
        )

        self.historical_project = Project.objects.create(
            user=self.user,
            name="Historical Water",
            query="water rights",
            is_finish=True,
            total_documents=3,
            selected_indices=["chambre_administrative"],
        )
        historical_cluster = Cluster.objects.create(
            project=self.historical_project
        )
        for index in range(3):
            document = Document.objects.create(project=self.historical_project)
            ClusterElement.objects.create(
                cluster=historical_cluster,
                document=document,
                pos_x=index,
                pos_y=index,
            )

        self.historical_project_small = Project.objects.create(
            user=self.user,
            name="Historical Water Small",
            query="water contract",
            is_finish=True,
            total_documents=2,
            selected_indices=["chambre_administrative"],
        )
        small_cluster = Cluster.objects.create(
            project=self.historical_project_small
        )
        for index in range(2):
            document = Document.objects.create(
                project=self.historical_project_small
            )
            ClusterElement.objects.create(
                cluster=small_cluster,
                document=document,
                pos_x=index,
                pos_y=index,
            )

        self.shared_finished_project = Project.objects.create(
            user=self.other_user,
            name="Shared Finished",
            query="#PROCESS-ALL-CORPUS-LITEREV-00",
            is_finish=True,
            total_documents=1,
            selected_indices=["chambre_penale"],
        )
        shared_cluster = Cluster.objects.create(
            project=self.shared_finished_project
        )
        document = Document.objects.create(
            project=self.shared_finished_project
        )
        ClusterElement.objects.create(
            cluster=shared_cluster,
            document=document,
            pos_x=0,
            pos_y=0,
        )

    def test_running_projects_endpoint_lists_accessible_projects(self) -> None:
        response = self.client.get(reverse("api-running-projects"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()["projects"]
        self.assertEqual(len(payload), 2)
        self.assertEqual(payload[0]["name"], "Shared Running")
        self.assertFalse(payload[0]["can_delete"])
        # Codes and counts only: the interface words them per language.
        self.assertEqual(payload[0]["step"], "themes")
        self.assertEqual(payload[0]["progress"], {"kind": "status"})
        self.assertNotIn("step_label", payload[0])
        self.assertEqual(payload[1]["name"], "Running Alpha")
        self.assertTrue(payload[1]["can_delete"])
        self.assertEqual(
            payload[1]["progress"],
            {"kind": "progress", "current": 2, "max": 10, "percentage": 20},
        )

    @patch("literev.tasks._queue_pipeline")
    def test_running_restart_endpoint_restarts_owned_project(
        self,
        queue_pipeline,
    ) -> None:
        old_id = self.running_project.id
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("api-running-project-restart", args=[old_id])
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        new_id = response.json()["project_id"]
        self.assertNotEqual(new_id, old_id)
        # The project starts again from the start: the old one and its
        # documents are gone, the new one runs the same search.
        self.assertFalse(Project.objects.filter(pk=old_id).exists())
        self.assertFalse(Document.objects.filter(project_id=old_id).exists())
        fresh = Project.objects.get(pk=new_id)
        self.assertEqual(fresh.query, '"alpha"')
        self.assertEqual(fresh.selected_indices, ["chambre_administrative"])
        self.assertTrue(fresh.is_running)
        queue_pipeline.assert_called_once_with(new_id)

    def test_a_finished_project_is_not_restarted(self) -> None:
        response = self.client.post(
            reverse(
                "api-running-project-restart",
                args=[self.historical_project.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(
            Project.objects.filter(pk=self.historical_project.id).exists()
        )

    def test_running_restart_endpoint_rejects_shared_project(self) -> None:
        response = self.client.post(
            reverse(
                "api-running-project-restart",
                args=[self.shared_running_project.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_historical_projects_endpoint_filters_and_sorts_projects(
        self,
    ) -> None:
        response = self.client.get(
            reverse("api-historical-projects"),
            {"search": "water", "sort_type": "more_documents_first"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(payload["query_filter"], "water")
        self.assertEqual(payload["sort_type"], "more_documents_first")
        self.assertEqual(payload["projects"][0]["name"], "Historical Water")
        self.assertEqual(
            payload["projects"][1]["name"], "Historical Water Small"
        )

    @patch("literev.tasks.running_delete")
    def test_project_delete_endpoint_deletes_owned_project(
        self,
        mocked_running_delete,
    ) -> None:
        response = self.client.delete(
            reverse("api-project-delete", args=[self.historical_project.id])
        )

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        mocked_running_delete.assert_called_once_with(
            self.historical_project.id
        )

    @patch("literev.tasks.remove_all_finished_projects")
    def test_historical_delete_all_endpoint_deletes_owned_finished_projects(
        self,
        mocked_remove_all_finished_projects,
    ) -> None:
        response = self.client.delete(reverse("api-historical-delete-all"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["deleted_count"], 2)
        mocked_remove_all_finished_projects.assert_called_once_with(self.user)

    def test_a_longer_list_takes_no_more_queries(self) -> None:
        for name in ("api-historical-projects", "api-running-projects"):
            finished = name == "api-historical-projects"
            with CaptureQueriesContext(connection) as before:
                self.client.get(reverse(name))
            for index in range(5):
                Project.objects.create(
                    user=self.user, name=f"p{index}", is_finish=finished
                )
            with CaptureQueriesContext(connection) as after:
                self.client.get(reverse(name))
            self.assertEqual(len(after), len(before))

    def test_projects_are_searched_by_text_not_pattern(self) -> None:
        response = self.client.get(
            reverse("api-historical-projects"), {"search": "(water"}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["projects"], [])
