"""API tests for « Cité par » and the subsequent history.

``GET /api/project/decisions/<source>/<key>/cited-by/`` and ``…/history/``.

Elasticsearch is a mock client; the shapes are those of docs/legal-research.md.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from elasticsearch import ConnectionError as ESConnectionError
from rest_framework import status
from rest_framework.test import APITestCase

ES_CLIENT = "literev.libs.research.cited_by.elasticsearch_client"
KEY = "CH_BGer_006_6B-1160-2022_2023-05-01"


def _client() -> MagicMock:
    client = MagicMock()
    client.get.return_value = {
        "found": True,
        "_source": {
            "record_key": KEY,
            "citation": "6B_1160/2022",
            "decision_date": "2023-05-01",
        },
    }
    empty = {"hits": {"total": {"value": 0}, "hits": []}}
    client.msearch.return_value = {"responses": [empty] * 4}
    return client


class DecisionCitedByAPITests(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="reader",
            password="x",
        )
        self.client.force_authenticate(user=self.user)
        self.url = reverse(
            "api-decision-cited-by", args=["bundesgericht", KEY]
        )

    def test_unauthenticated_is_rejected(self) -> None:
        self.client.force_authenticate(user=None)
        with patch(ES_CLIENT) as es_client:
            response = self.client.get(self.url)
        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
        es_client.assert_not_called()

    def test_returns_the_cited_by_object(self) -> None:
        with patch(ES_CLIENT, return_value=_client()):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.json(),
            {
                "source": "bundesgericht",
                "record_key": KEY,
                "citation": "6B_1160/2022",
                "phrases": ["6B_1160/2022"],
                "page": 1,
                "page_size": 20,
                "total": 0,
                "has_more": False,
                "results": [],
                "signals": [],
                "published_as": None,
            },
        )

    def test_is_not_the_decision_route(self) -> None:
        self.assertTrue(self.url.endswith("/cited-by/"))
        with patch(ES_CLIENT, return_value=_client()) as es_client:
            self.client.get(self.url)
        self.assertEqual(
            es_client.return_value.get.call_args.kwargs["id"], KEY
        )

    def test_page_outside_the_window_is_400(self) -> None:
        with patch(ES_CLIENT) as es_client:
            for page in ("0", "51", "x"):
                response = self.client.get(self.url, {"page": page})
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, page
                )
        es_client.assert_not_called()

    def test_unknown_source_is_404(self) -> None:
        with patch(ES_CLIENT) as es_client:
            response = self.client.get(
                reverse("api-decision-cited-by", args=[".security", "x"])
            )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        es_client.assert_not_called()

    def test_outage_is_503(self) -> None:
        client = _client()
        client.msearch.side_effect = ESConnectionError("down")
        with patch(ES_CLIENT, return_value=client):
            response = self.client.get(self.url)
        self.assertEqual(
            response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
        )


class DecisionHistoryAPITests(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="reader",
            password="x",
        )
        self.client.force_authenticate(user=self.user)
        self.url = reverse("api-decision-history", args=["bundesgericht", KEY])

    def test_unauthenticated_is_rejected(self) -> None:
        self.client.force_authenticate(user=None)
        with patch(ES_CLIENT) as es_client:
            response = self.client.get(self.url)
        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
        es_client.assert_not_called()

    def test_returns_the_history_object(self) -> None:
        client = _client()
        count = {"hits": {"total": {"value": 7}, "hits": []}}
        empty = {"hits": {"total": {"value": 0}, "hits": []}}
        client.msearch.return_value = {"responses": [count, empty]}
        with patch(ES_CLIENT, return_value=client):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.json(),
            {
                "source": "bundesgericht",
                "record_key": KEY,
                "citation": "6B_1160/2022",
                "subsequent_history": [],
                "cited_by_total": 7,
            },
        )
        self.assertTrue(self.url.endswith("/history/"))

    def test_unknown_source_is_404(self) -> None:
        with patch(ES_CLIENT) as es_client:
            response = self.client.get(
                reverse("api-decision-history", args=[".security", "x"])
            )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        es_client.assert_not_called()

    def test_outage_is_503(self) -> None:
        client = _client()
        client.msearch.side_effect = ESConnectionError("down")
        with patch(ES_CLIENT, return_value=client):
            response = self.client.get(self.url)
        self.assertEqual(
            response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
        )


class DecisionLookupAPITests(APITestCase):
    LOOKUP = "literev.libs.research.decision_lookup.elasticsearch_client"

    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user("reader2")
        self.client.force_authenticate(user=self.user)
        self.url = reverse("api-decision-lookup")

    def _get(self, query: str, es: MagicMock) -> Any:
        with patch(self.LOOKUP, return_value=es):
            return self.client.get(self.url, {"q": query})

    def _es(self) -> MagicMock:
        es = MagicMock()
        es.search.return_value = {
            "hits": {
                "hits": [
                    {
                        "_index": "bundesgericht",
                        "_id": KEY,
                        "_source": {
                            "record_key": KEY,
                            "citation": "6B_1160/2022",
                            "court": "Tribunal fédéral",
                            "decision_date": "2023-05-01",
                        },
                    }
                ]
            }
        }
        return es

    def test_a_reference_as_typed_opens_its_decision(self) -> None:
        es = self._es()
        response = self._get(" 6b 1160/2022 ", es)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        [result] = response.json()["results"]
        self.assertEqual(result["source"], "bundesgericht")
        self.assertEqual(result["record_key"], KEY)
        self.assertIn("6B_1160/2022", str(es.search.call_args))

    def test_a_leading_decision_is_found_under_its_three_names(self) -> None:
        for query in ("BGE 143 IV 339", "dtf 143 iv 339"):
            es = self._es()
            self._get(query, es)
            self.assertIn("ATF 143 IV 339", str(es.search.call_args))

    def test_a_question_is_no_reference(self) -> None:
        es = self._es()
        for query in ("", "congé abusif", "délai de 30 jours " * 10, "\x00"):
            response = self._get(query, es)
            self.assertEqual(response.json(), {"results": []})
        es.search.assert_not_called()

    def test_an_unavailable_search_is_said(self) -> None:
        es = MagicMock()
        es.search.side_effect = ESConnectionError("down")
        response = self._get("ATF 143 IV 339", es)
        self.assertEqual(
            response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
        )

    def test_unauthenticated_is_rejected(self) -> None:
        self.client.force_authenticate(user=None)
        self.assertIn(
            self._get("ATF 1 I 1", self._es()).status_code, (401, 403)
        )
