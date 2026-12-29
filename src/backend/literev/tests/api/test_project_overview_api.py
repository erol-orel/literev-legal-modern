from __future__ import annotations

from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from literev.libs.openai_chat import WEB_REQUEST_LLM_BUDGET_S
from literev.libs.research.case_law import CaseLawUnavailable
from literev.models import (
    Cluster,
    ClusterElement,
    Document,
    Project,
    ProjectRefinement,
)
from lr_clustering import ClusterDescription

TOPIC = (
    "housing, rights, tenancy, contract, eviction, landlord, rent, lease, "
    "notice, deposit, repairs, court"
)
TEN_KEYWORDS = (
    "housing, rights, tenancy, contract, eviction, landlord, rent, lease, "
    "notice, deposit"
)


class ProjectOverviewApiTests(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="overview-user",
            email="overview@example.com",
            password="secure-password",
        )
        self.client.force_authenticate(user=self.user)

        self.project = Project.objects.create(
            user=self.user,
            name="Overview Project",
            query='"housing"',
            natural_language_query="What are the housing rights?",
            range_begin_date="2020-01-01",
            range_end_date="2020-12-31",
            total_documents=2,
            selected_indices=["chambre_administrative"],
            step="plotting",
            is_finish=True,
            is_running=False,
            best_dbcv=0.412,
        )
        self.cluster = Cluster.objects.create(
            project=self.project,
            order=1,
            topic=TOPIC,
            summary="",
        )
        self.document = Document.objects.create(
            project=self.project,
            raw_document_id="DOC-001",
            procedure_type="Appeal",
            decision_type="Decision",
            result="ADMIS",
            standards="CEDH.6",
            descriptors="Housing",
            raw_document_text="housing rights contract",
            decision_date="2020-03-10",
        )
        ClusterElement.objects.create(
            cluster=self.cluster,
            document=self.document,
            pos_x=1.0,
            pos_y=1.0,
        )
        self.refinement = ProjectRefinement.objects.create(
            project=self.project,
            owner=self.user,
            name="Initial refinement",
            filters='{"filter-union-0": {"Keyword": ["housing"]}}',
        )

    def test_project_overview_endpoint_returns_project_payload(self) -> None:
        response = self.client.get(
            reverse("api-project-overview", args=[self.project.id])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(payload["project"]["name"], "Overview Project")
        self.assertEqual(payload["project"]["processed_documents"], 1)
        self.assertEqual(
            payload["cluster_summaries"][0]["cluster_id"],
            self.cluster.id,
        )
        # The representative decision links to /document/<Document.id>/.
        self.assertEqual(
            payload["cluster_summaries"][0]["representative_document"]["id"],
            self.document.id,
        )
        self.assertNotIn("best_dbcv", payload["project"])
        self.assertEqual(payload["refinements"][0]["id"], self.refinement.id)
        self.assertEqual(
            payload["refinements"][0]["open_url"],
            f"/project/{self.project.id}/selection/{self.refinement.id}/",
        )
        self.assertEqual(
            payload["filters"]["refinement_limit"],
            settings.LIMIT_NUMBER_REFINEMENTS,
        )

    def test_outside_neighbours_of_a_decision(self) -> None:
        url = reverse(
            "api-project-outside-neighbours",
            args=[self.project.id, self.document.id],
        )
        found = [
            {
                "source": "atf",
                "record_key": "ATF_1",
                "citation": "ATF 140 III 1",
                "court": "Tribunal fédéral",
                "title": "",
                "year": 2014,
                "similarity": 0.8,
            }
        ]
        with patch(
            "literev.api.project_overview.outside_neighbours",
            return_value=found,
        ):
            response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["neighbours"], found)
        with patch(
            "literev.api.project_overview.outside_neighbours",
            side_effect=CaseLawUnavailable("down"),
        ):
            response = self.client.get(url)
        self.assertEqual(
            response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
        )
        with patch(
            "literev.api.project_overview.outside_neighbours",
            return_value=None,
        ):
            response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_neighbours_of_a_decision_on_the_map(self) -> None:
        other = Document.objects.create(
            project=self.project, raw_document_text="Housing rights again"
        )
        ClusterElement.objects.create(
            cluster=self.cluster, document=other, pos_x=1.5, pos_y=1.0
        )
        url = reverse(
            "api-project-neighbours", args=[self.project.id, self.document.id]
        )
        with patch("literev.libs.themes.decision_vectors", return_value=None):
            response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [n["document_id"] for n in response.json()["neighbours"]],
            [other.id],
        )

        off_map = reverse(
            "api-project-neighbours", args=[self.project.id, 10**9]
        )
        self.assertEqual(
            self.client.get(off_map).status_code, status.HTTP_404_NOT_FOUND
        )

        stranger = get_user_model().objects.create_user(
            username="stranger", email="s@example.com", password="x-pass-123"
        )
        self.client.force_authenticate(user=stranger)
        self.assertEqual(
            self.client.get(url).status_code, status.HTTP_404_NOT_FOUND
        )

    def test_finished_project_is_labelled_finished(self) -> None:
        # The pipeline empties the step when it ends.
        Project.objects.filter(id=self.project.id).update(step="")

        response = self.client.get(
            reverse("api-project-overview", args=[self.project.id])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        project = response.json()["project"]
        # The step's code, worded by the interface in the user's language.
        self.assertEqual(project["step"], "")
        self.assertNotIn("step_label", project)
        self.assertEqual(project["progress"], {"kind": "status"})

    def test_unclassified_cluster_is_shown_as_unclassified_decisions(
        self,
    ) -> None:
        Cluster.objects.create(
            project=self.project,
            order=2,
            topic="unclassified papers",
            summary="",
        )

        response = self.client.get(
            reverse("api-project-overview", args=[self.project.id])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        unclassified = response.json()["cluster_summaries"][-1]
        # The stored topic stays; only the shown label changes.
        self.assertEqual(unclassified["topic"], "unclassified papers")
        self.assertEqual(unclassified["topic_label"], "Unclassified decisions")

    def test_project_filter_preview_endpoint_counts_documents(self) -> None:
        response = self.client.post(
            reverse("api-project-filter-preview", args=[self.project.id]),
            {"filters": {"filter-union-0": {"Keyword": ["housing"]}}},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["number_documents"], 1)

    @patch("literev.libs.project_overview.create_iteration")
    @patch("literev.libs.project_overview.update_new_table_choice")
    def test_project_refinement_creation_endpoint_creates_refinement(
        self,
        mocked_update_new_table_choice,
        mocked_create_iteration,
    ) -> None:
        response = self.client.post(
            reverse("api-project-refinements", args=[self.project.id]),
            {
                "filters": {"filter-union-0": {"Keyword": ["housing"]}},
                "refinement_name": "Housing only",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["number_documents"], 1)
        self.assertTrue(
            ProjectRefinement.objects.filter(
                project=self.project,
                owner=self.user,
                name__startswith="Housing only",
            ).exists()
        )
        mocked_update_new_table_choice.assert_called_once()
        mocked_create_iteration.assert_called_once()

    def test_project_refinement_delete_endpoint_removes_refinement(
        self,
    ) -> None:
        response = self.client.delete(
            reverse(
                "api-project-refinement-detail",
                args=[self.project.id, self.refinement.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(
            ProjectRefinement.objects.filter(id=self.refinement.id).exists()
        )

    def test_cluster_without_label_shows_its_keywords(self) -> None:
        response = self.client.get(
            reverse("api-project-overview", args=[self.project.id])
        )

        cluster = response.json()["cluster_summaries"][0]
        self.assertEqual(cluster["label"], "")
        self.assertEqual(cluster["keywords"], TEN_KEYWORDS)
        self.assertEqual(cluster["topic_label"], TEN_KEYWORDS)
        self.assertEqual(cluster["topic"], TOPIC)

    def test_cluster_label_leads_with_keywords_kept(self) -> None:
        self.cluster.label = "Résiliation du bail"
        self.cluster.save(update_fields=["label"])

        response = self.client.get(
            reverse("api-project-overview", args=[self.project.id])
        )

        payload = response.json()
        cluster = payload["cluster_summaries"][0]
        self.assertEqual(cluster["label"], "Résiliation du bail")
        self.assertEqual(cluster["topic_label"], "Résiliation du bail")
        self.assertEqual(cluster["keywords"], TEN_KEYWORDS)

        # The topic filter shows the label; its value keeps the keywords the
        # filter matches on (and saved refinements store).
        topic_filter = next(
            item
            for item in payload["filters"]["types"]
            if item["value"] == "Topic"
        )
        self.assertEqual(
            topic_filter["options"],
            [
                {
                    "label": "1: Résiliation du bail",
                    "tooltip": TOPIC,
                    "value": f"1: {TEN_KEYWORDS}",
                }
            ],
        )

        preview = self.client.post(
            reverse("api-project-filter-preview", args=[self.project.id]),
            {"filters": {"filter-union-0": {"Topic": [f"1: {TEN_KEYWORDS}"]}}},
            format="json",
        )
        self.assertEqual(preview.json()["number_documents"], 1)

    @patch("literev.libs.nlp.nlp_topic_description")
    def test_project_cluster_summary_endpoint_generates_summary(
        self,
        mocked_nlp_topic_description,
    ) -> None:
        mocked_nlp_topic_description.return_value = ClusterDescription(
            label="Droit au logement",
            summary="Generated project summary",
        )

        response = self.client.post(
            reverse(
                "api-project-cluster-summary",
                args=[self.project.id, self.cluster.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.cluster.refresh_from_db()
        self.assertEqual(self.cluster.summary, "Generated project summary")
        self.assertEqual(self.cluster.label, "Droit au logement")
        cluster = response.json()["cluster"]
        self.assertEqual(cluster["summary_text"], "Generated project summary")
        self.assertEqual(cluster["topic_label"], "Droit au logement")
        self.assertEqual(cluster["keywords"], TEN_KEYWORDS)
        # The model calls run in the request: bounded under gunicorn's
        # worker timeout.
        self.assertEqual(
            mocked_nlp_topic_description.call_args.kwargs["timeout_s"],
            WEB_REQUEST_LLM_BUDGET_S,
        )
        self.assertLess(WEB_REQUEST_LLM_BUDGET_S, 120)

    @patch("literev.libs.nlp.nlp_topic_description")
    def test_a_stored_summary_is_returned_without_a_model_call(
        self,
        mocked_nlp_topic_description,
    ) -> None:
        self.cluster.summary = "Stored summary"
        self.cluster.save(update_fields=["summary"])

        response = self.client.post(
            reverse(
                "api-project-cluster-summary",
                args=[self.project.id, self.cluster.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.json()["cluster"]["summary_text"], "Stored summary"
        )
        mocked_nlp_topic_description.assert_not_called()

    @patch("literev.libs.project_overview.CLUSTER_SUMMARY_PER_HOUR", 0)
    @patch("literev.libs.nlp.nlp_topic_description")
    def test_cluster_summaries_are_limited_per_hour(
        self,
        mocked_nlp_topic_description,
    ) -> None:
        response = self.client.post(
            reverse(
                "api-project-cluster-summary",
                args=[self.project.id, self.cluster.id],
            )
        )

        self.assertEqual(
            response.status_code, status.HTTP_429_TOO_MANY_REQUESTS
        )
        mocked_nlp_topic_description.assert_not_called()

    @patch("literev.libs.nlp.nlp_topic_description")
    def test_summary_without_label_keeps_the_existing_label(
        self,
        mocked_nlp_topic_description,
    ) -> None:
        self.cluster.label = "Droit au logement"
        self.cluster.save(update_fields=["label"])
        mocked_nlp_topic_description.return_value = ClusterDescription(
            summary="Plain summary"
        )

        response = self.client.post(
            reverse(
                "api-project-cluster-summary",
                args=[self.project.id, self.cluster.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.cluster.refresh_from_db()
        self.assertEqual(self.cluster.label, "Droit au logement")
        self.assertEqual(self.cluster.summary, "Plain summary")

    @patch("literev.libs.nlp.nlp_topic_description")
    def test_cluster_summary_endpoint_reports_a_failed_call(
        self,
        mocked_nlp_topic_description,
    ) -> None:
        for outcome in (ClusterDescription(), RuntimeError("embeddings down")):
            mocked_nlp_topic_description.side_effect = (
                outcome if isinstance(outcome, Exception) else None
            )
            mocked_nlp_topic_description.return_value = outcome

            response = self.client.post(
                reverse(
                    "api-project-cluster-summary",
                    args=[self.project.id, self.cluster.id],
                )
            )

            self.assertEqual(
                response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
            )
        self.cluster.refresh_from_db()
        self.assertEqual(self.cluster.summary, "")

    @patch("literev.libs.project_overview.create_tablechoice_rag_iteration")
    def test_project_ask_top_documents_endpoint_redirects_to_rag(
        self,
        mocked_create_tablechoice_rag_iteration,
    ) -> None:
        response = self.client.post(
            reverse("api-project-ask-top-docs", args=[self.project.id])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.json()["urls"]["rag"],
            reverse("ask-page", args=[self.project.id]),
        )
        mocked_create_tablechoice_rag_iteration.assert_called_once_with(
            self.user,
            self.project,
        )

    def test_filters_that_cannot_be_read_are_a_bad_request(self) -> None:
        for filters in (
            {"filter-union-0": {"year_range": ["mai 2020"]}},
            {"filter-union-0": ["housing"]},
        ):
            response = self.client.post(
                reverse("api-project-filter-preview", args=[self.project.id]),
                {"filters": filters},
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn("filters", response.json())
