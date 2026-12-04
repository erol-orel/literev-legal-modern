from __future__ import annotations

import datetime

from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from literev.libs.utils import get_number_unsupported_language_documents
from literev.models import Project
from lr_query.parsing import date_range_filter


class SearchApiTests(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="search-user",
            email="search@example.com",
            password="secure-password",
        )
        self.client.force_authenticate(user=self.user)
        self.payload = {
            "project_name": "Housing rights",
            "selected_indices": ["chambre_administrative"],
            "natural_language_query": "",
            "query": '"contrat" AND "résiliation"',
            "range_begin_date": "2020-01-01",
            "range_end_date": "2020-12-31",
        }

    def test_validate_endpoint_returns_normalized_payload(self) -> None:
        response = self.client.post(
            reverse("api-search-validate"),
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["project_name"], "Housing rights")
        self.assertEqual(
            response.json()["selected_indices"],
            ["chambre_administrative"],
        )
        self.assertEqual(response.json()["range_begin_date"], "2020-01-01")

    @patch("literev.libs.search.get_number_documents", return_value=21)
    def test_preview_endpoint_returns_document_count(
        self,
        mocked_get_number_documents,
    ) -> None:
        payload = {
            **self.payload,
            "selected_indices": [
                "chambre_administrative",
                "chambre_penale",
            ],
        }
        response = self.client.post(
            reverse("api-search-preview"),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["total_documents"], 42)
        self.assertTrue(response.json()["can_continue"])
        self.assertEqual(mocked_get_number_documents.call_count, 2)

    @override_settings(CLUSTERING_MIN_DOCUMENTS=20)
    @patch(
        "literev.libs.search.get_number_unsupported_language_documents",
        return_value=15,
    )
    @patch("literev.libs.search.get_number_documents", return_value=30)
    def test_preview_discounts_english_documents_for_clustering(
        self,
        mocked_get_number_documents,
        mocked_unsupported,
    ) -> None:
        response = self.client.post(
            reverse("api-search-preview"),
            {**self.payload, "selected_indices": ["echr"]},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        body = response.json()
        self.assertEqual(body["total_documents"], 30)
        self.assertEqual(body["unsupported_language_documents"], 15)
        # 30 matches, but only 15 the pipeline can process: below 20.
        self.assertFalse(body["can_cluster"])
        self.assertTrue(body["can_continue"])
        mocked_unsupported.assert_called_once()

    @patch("literev.libs.search.get_number_unsupported_language_documents")
    @patch("literev.libs.search.get_number_documents", return_value=21)
    def test_preview_counts_languages_only_for_english_sources(
        self,
        mocked_get_number_documents,
        mocked_unsupported,
    ) -> None:
        response = self.client.post(
            reverse("api-search-preview"), self.payload, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["unsupported_language_documents"], 0)
        mocked_unsupported.assert_not_called()

    @patch("literev.tasks.launch_process", return_value=True)
    @patch("literev.libs.search.get_number_documents", return_value=13)
    def test_project_creation_endpoint_creates_and_launches_project(
        self,
        mocked_get_number_documents,
        mocked_launch_process,
    ) -> None:
        response = self.client.post(
            reverse("api-search-projects"),
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Project.objects.count(), 1)

        project = Project.objects.get()
        self.assertEqual(project.user, self.user)
        self.assertEqual(project.name, "Housing rights")
        self.assertEqual(project.total_documents, 13)
        self.assertEqual(project.selected_indices, ["chambre_administrative"])
        self.assertEqual(
            response.json()["urls"]["running"], reverse("running")
        )
        mocked_get_number_documents.assert_called_once()
        mocked_launch_process.assert_called_once_with(project)

    def test_preview_endpoint_returns_validation_errors(self) -> None:
        response = self.client.post(
            reverse("api-search-preview"),
            {
                **self.payload,
                "range_begin_date": "2020-12-31",
                "range_end_date": "2020-01-01",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn(
            "Please provide an ending date equal to or more recent",
            str(response.json()),
        )

    @patch("literev.libs.search.get_number_documents", return_value=0)
    def test_project_creation_requires_matching_documents(
        self,
        mocked_get_number_documents,
    ) -> None:
        response = self.client.post(
            reverse("api-search-projects"),
            self.payload,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.json()["detail"],
            "No documents were found for this query.",
        )
        self.assertEqual(Project.objects.count(), 0)
        mocked_get_number_documents.assert_called_once()

    @override_settings(
        USE_HACTAR_LLM_FOR_BOOLEAN_QUERY=True,
        HACTAR_BOOLEAN_QUERY_MODEL="test-model",
        HACTAR_BASE_URL="http://hactar.local",
        HACTAR_API_KEY="test-key",
    )
    @patch(
        "literev.api.search.convert_nl_to_boolean",
        return_value='"contrat" AND "résiliation"',
    )
    def test_convert_query_endpoint_returns_boolean_query(
        self,
        mocked_convert_nl_to_boolean,
    ) -> None:
        response = self.client.post(
            reverse("api-search-convert-query"),
            {"natural_language_query": "Quels sont les droits du locataire ?"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.json()["query"],
            '"contrat" AND "résiliation"',
        )
        mocked_convert_nl_to_boolean.assert_called_once_with(
            "Quels sont les droits du locataire ?",
            model_name="openai/test-model",
            base_url="http://hactar.local/api",
            api_key="test-key",
        )


class _CountingClient:
    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []

    def count(self, index: str, body: dict[str, Any]) -> dict[str, int]:
        self.bodies.append(body)
        return {"count": 7}


def test_unsupported_language_count_filters_on_english() -> None:
    client = _CountingClient()
    with patch(
        "literev.libs.utils.ElasticSearchCollector",
        return_value=SimpleNamespace(es=client),
    ):
        count = get_number_unsupported_language_documents(
            "echr",
            '"détention"',
            datetime.date(2000, 1, 1),
            datetime.date(2020, 12, 31),
        )

    assert count == 7
    filters = client.bodies[0]["query"]["bool"]["filter"]
    assert {"terms": {"language": ["en"]}} in filters
    # The shared date filter: in range, or undated (see lr_query).
    assert (
        date_range_filter(
            datetime.date(2000, 1, 1), datetime.date(2020, 12, 31)
        )
        in filters
    )


class SearchSourcesApiTests(APITestCase):
    def test_sources_with_their_freshness(self) -> None:
        user = get_user_model().objects.create_user(
            username="sources-user", password="secure-password"
        )
        self.client.force_authenticate(user=user)
        statuses = [
            {
                "value": "atf",
                "label": "ATF",
                "level": "federal",
                "canton": "CH",
                "available": True,
                "documents": 46,
                "latest_decision_date": "2025-08-26",
            }
        ]
        with patch(
            "literev.api.search.get_source_status", return_value=statuses
        ):
            response = self.client.get(reverse("api-search-sources"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {"sources": statuses})

    def test_sign_in_is_required(self) -> None:
        response = self.client.get(reverse("api-search-sources"))
        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
