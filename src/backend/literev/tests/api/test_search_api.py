from __future__ import annotations

import datetime
import json

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from literev.libs.utils import (
    get_number_unsupported_language_documents,
    get_shared_projects_ids,
    is_corpus_project,
)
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

    @patch("literev.tasks.launch_process", return_value=True)
    @patch("literev.libs.search.get_number_documents", return_value=5)
    def test_corpus_query_is_reserved_for_staff(
        self,
        mocked_get_number_documents,
        mocked_launch_process,
    ) -> None:
        payload = {**self.payload, "query": "#PROCESS-ALL-CORPUS-LITEREV-00"}

        for name in (
            "api-search-validate",
            "api-search-preview",
            "api-search-projects",
        ):
            response = self.client.post(reverse(name), payload, format="json")
            self.assertEqual(
                response.status_code, status.HTTP_400_BAD_REQUEST, name
            )
            self.assertIn("This query is reserved.", str(response.json()))
        self.assertEqual(Project.objects.count(), 0)
        mocked_launch_process.assert_not_called()

        self.user.is_staff = True
        self.user.save()
        response = self.client.post(
            reverse("api-search-projects"), payload, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        project = Project.objects.get()
        self.assertTrue(is_corpus_project(project))
        self.assertEqual(get_shared_projects_ids(), [project.id])

    def test_corpus_query_of_a_non_staff_user_shares_nothing(self) -> None:
        # A project created with the corpus query before it was reserved.
        project = Project.objects.create(
            user=self.user,
            name="Not shared",
            query="#PROCESS-ALL-CORPUS-LITEREV-00",
            selected_indices=["chambre_civile"],
        )

        self.assertFalse(is_corpus_project(project))
        self.assertEqual(get_shared_projects_ids(), [])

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


def _llm_reply(content: str) -> MagicMock:
    response = MagicMock()
    response.choices[0].message.content = content
    return response


# What a model answers to the trilingual prompt (fake, no LLM is called).
CONCEPT_REPLY = json.dumps(
    {
        "concepts": [
            {
                "concept": "indemnisation",
                "fr": ["indemnisation", "réparation du tort moral"],
                "de": ["Entschädigung", "Genugtuung"],
                "it": ["indennità"],
            },
            {
                "concept": "détention",
                "fr": ["détention provisoire"],
                "de": ["Untersuchungshaft"],
                "it": ["carcerazione preventiva"],
            },
        ]
    },
    ensure_ascii=False,
)


class ConvertQueryApiTests(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="convert-user",
            email="convert@example.com",
            password="secure-password",
        )
        self.client.force_authenticate(user=self.user)

    def _convert(self, *sources: str) -> Any:
        return self.client.post(
            reverse("api-search-convert-query"),
            {
                "natural_language_query": "Indemnisation après une détention",
                "selected_indices": list(sources),
            },
            format="json",
        )

    @override_settings(
        USE_HACTAR_LLM_FOR_BOOLEAN_QUERY=True,
        HACTAR_BOOLEAN_QUERY_MODEL="test-model",
        HACTAR_BASE_URL="http://hactar.local",
        HACTAR_API_KEY="test-key",
    )
    @patch("lr_query.boolean_query.litellm")
    def test_geneva_only_stays_french_on_hactar(self, litellm: Any) -> None:
        litellm.completion.return_value = _llm_reply(CONCEPT_REPLY)

        response = self._convert("chambre_penale", "ge_tp")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.json(),
            {
                "query": '(indemnisation OR "réparation du tort moral")'
                ' AND "détention provisoire"',
                "languages": ["fr"],
            },
        )
        kwargs = litellm.completion.call_args.kwargs
        self.assertEqual(kwargs["model"], "openai/test-model")
        self.assertEqual(kwargs["api_base"], "http://hactar.local/api")
        self.assertEqual(kwargs["api_key"], "test-key")
        self.assertNotIn("response_format", kwargs)
        self.assertEqual(kwargs["temperature"], 0)
        self.assertEqual(kwargs["max_tokens"], 2048)
        self.assertIn(
            "rédigées en français.", kwargs["messages"][0]["content"]
        )

    @override_settings(
        USE_HACTAR_LLM_FOR_BOOLEAN_QUERY=False,
        CHAT_MODEL="gpt-6.1-terra",
        CHAT_REASONING_EFFORT="low",
        OPENAI_API_KEY="sk-test",
    )
    @patch("lr_query.boolean_query.litellm")
    def test_federal_sources_get_every_language_on_openai(
        self, litellm: Any
    ) -> None:
        litellm.completion.return_value = _llm_reply(CONCEPT_REPLY)

        response = self._convert("chambre_penale", "bundesgericht")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["languages"], ["fr", "de", "it"])
        self.assertEqual(
            response.json()["query"],
            '(indemnisation OR "réparation du tort moral" OR Entschädigung'
            " OR Genugtuung OR indennità) AND"
            ' ("détention provisoire" OR Untersuchungshaft'
            ' OR "carcerazione preventiva")',
        )
        kwargs = litellm.completion.call_args.kwargs
        self.assertEqual(kwargs["model"], "openai/gpt-6.1-terra")
        self.assertEqual(kwargs["api_key"], "sk-test")
        self.assertEqual(kwargs["response_format"], {"type": "json_object"})
        self.assertNotIn("api_base", kwargs)
        # A reasoning model: no temperature, effort and reasoning headroom.
        self.assertEqual(kwargs["reasoning_effort"], "low")
        self.assertEqual(kwargs["max_completion_tokens"], 2048 + 8192)
        self.assertNotIn("temperature", kwargs)
        self.assertNotIn("max_tokens", kwargs)

    @override_settings(
        USE_HACTAR_LLM_FOR_BOOLEAN_QUERY=False,
        CHAT_MODEL="gpt-4.1-mini",
        CHAT_REASONING_EFFORT="low",
        OPENAI_API_KEY="sk-test",
    )
    @patch("lr_query.boolean_query.litellm")
    def test_openai_temperature_model_gets_temperature_and_no_effort(
        self, litellm: Any
    ) -> None:
        litellm.completion.return_value = _llm_reply(CONCEPT_REPLY)

        response = self._convert("chambre_penale", "bundesgericht")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        kwargs = litellm.completion.call_args.kwargs
        self.assertEqual(kwargs["model"], "openai/gpt-4.1-mini")
        self.assertEqual(kwargs["temperature"], 0)
        self.assertEqual(kwargs["max_completion_tokens"], 2048)
        self.assertNotIn("reasoning_effort", kwargs)
        self.assertNotIn("max_tokens", kwargs)

    @patch("lr_query.boolean_query.litellm")
    def test_zurich_and_ticino_get_german_and_italian(
        self, litellm: Any
    ) -> None:
        litellm.completion.return_value = _llm_reply(CONCEPT_REPLY)

        response = self._convert("zh_og", "ti_trap")

        self.assertEqual(response.json()["languages"], ["de", "it"])
        self.assertNotIn("indemnisation", response.json()["query"])

    @patch("lr_query.boolean_query.litellm")
    def test_generated_query_passes_search_validation(
        self, litellm: Any
    ) -> None:
        litellm.completion.return_value = _llm_reply(CONCEPT_REPLY)
        query = self._convert("bundesgericht").json()["query"]

        response = self.client.post(
            reverse("api-search-validate"),
            {
                "project_name": "Détention",
                "selected_indices": ["bundesgericht"],
                "query": query,
                "range_begin_date": "2020-01-01",
                "range_end_date": "2020-12-31",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["query"], query)

    @patch("lr_query.boolean_query.litellm")
    def test_unusable_reply_is_a_clear_502(self, litellm: Any) -> None:
        litellm.completion.return_value = _llm_reply(
            "indemnisation AND détention"
        )

        response = self._convert("chambre_penale")

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.json()["detail"],
            "Could not generate a Boolean query. The model's reply is not "
            "valid JSON. Try again, or write the query yourself.",
        )

    @patch("lr_query.boolean_query.litellm")
    def test_unreachable_model_is_a_502(self, litellm: Any) -> None:
        litellm.completion.side_effect = ConnectionError("down")

        response = self._convert("chambre_penale")

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertIn("could not be reached", response.json()["detail"])

    @patch("lr_query.boolean_query.litellm")
    def test_sources_are_required_and_validated(self, litellm: Any) -> None:
        missing = self.client.post(
            reverse("api-search-convert-query"),
            {"natural_language_query": "Indemnisation"},
            format="json",
        )
        unknown = self._convert("not_a_source")
        empty = self._convert()

        for response in (missing, unknown, empty):
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("selected_indices", unknown.json())
        litellm.completion.assert_not_called()

    def test_requires_authentication(self) -> None:
        self.client.force_authenticate(user=None)

        response = self._convert("chambre_penale")

        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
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
