"""Statute API: ``GET /api/project/statutes/<act>/<article>/``."""

from __future__ import annotations

from typing import Any
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse
from elastic_transport import ApiResponseMeta, HttpHeaders
from elasticsearch import ConnectionError as ESConnectionError
from elasticsearch import NotFoundError
from rest_framework import status
from rest_framework.test import APITestCase

from lr_fedlex import ElasticsearchStatuteStore, article_doc_id


def _document(
    lang: str, article: str, heading: str, text: str
) -> dict[str, Any]:
    abbr = {"fr": "CPP", "de": "StPO", "it": "CPP"}[lang]
    return {
        "sr": "312.0",
        "act_abbr": abbr,
        "act_abbrs": ["CPP", "StPO"],
        "act_title": "Code de procédure pénale suisse",
        "lang": lang,
        "article": article,
        "article_sort": int(article.rstrip("abcdefghijklmnopqrstuvwxyz")),
        "heading": heading,
        "heading_full": f"Indemnités / {heading}",
        "text": text,
        "paragraphs": [
            {
                "number": "1",
                "text": "Si le prévenu est acquitté, il a droit à:",
                "letters": [["c", "une réparation du tort moral."]],
            }
        ],
        "section_path": ["Titre 10 Frais de procédure"],
        "url": (
            f"https://www.fedlex.admin.ch/eli/cc/2010/267/{lang}"
            f"?version=20250401#art_{article}"
        ),
        "version_date": "2025-04-01",
        "valid_until": "2026-12-31",
    }


DOCUMENTS = [
    _document("fr", "429", "Prétentions", "1 Si le prévenu est acquitté"),
    _document("de", "429", "Ansprüche", "1 Wird die beschuldigte Person"),
    _document("fr", "55a", "Compétence", "Lorsqu'une autorité"),
]


class FakeElasticsearch:
    """Answers like Elasticsearch 8, including for a missing index."""

    def __init__(self) -> None:
        self.indices_used: list[str] = []
        self.index_exists = True
        self.docs = {
            article_doc_id(doc["sr"], doc["lang"], doc["article"]): doc
            for doc in DOCUMENTS
        }

    def search(self, *, index: str, **body: Any) -> dict[str, Any]:
        # Only reached for abbreviations outside the catalogue (LPAC).
        self.indices_used.append(index)
        if not self.index_exists:
            raise NotFoundError(
                "index_not_found_exception",
                ApiResponseMeta(404, "1.1", HttpHeaders(), 0.0, None),  # type: ignore[arg-type]
                {"error": {"type": "index_not_found_exception"}},
            )
        return {"hits": {"hits": []}}

    def mget(self, *, index: str, ids: list[str]) -> dict[str, Any]:
        self.indices_used.append(index)
        if not self.index_exists:
            # mget on a missing index is a 200 with an error per document.
            return {
                "docs": [
                    {
                        "_index": index,
                        "_id": i,
                        "error": {
                            "type": "index_not_found_exception",
                            "reason": f"no such index [{index}]",
                        },
                    }
                    for i in ids
                ]
            }
        return {
            "docs": [
                {
                    "_index": index,
                    "_id": i,
                    "found": True,
                    "_source": self.docs[i],
                }
                if i in self.docs
                else {"_index": index, "_id": i, "found": False}
                for i in ids
            ]
        }


class StatuteArticleApiTests(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="statute-user",
            email="statute-user@example.com",
            password="secure-password",
        )
        self.es = FakeElasticsearch()
        patcher = mock.patch(
            "literev.libs.statutes.elasticsearch_client",
            return_value=self.es,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _get(self, act: str, article: str, **params: str) -> Any:
        return self.client.get(
            reverse("api-statute-article", args=[act, article]), params
        )

    def test_unauthenticated_requests_are_rejected(self) -> None:
        response = self._get("CPP", "429")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.es.indices_used, [])

    def test_returns_the_article(self) -> None:
        self.client.force_authenticate(user=self.user)
        response = self._get("CPP", "429", lang="fr")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(
            set(payload),
            {
                "sr",
                "act_abbr",
                "act_title",
                "lang",
                "article",
                "heading",
                "text",
                "url",
                "version_date",
                "valid_until",
                "section_path",
                "paragraphs",
            },
        )
        self.assertEqual(payload["sr"], "312.0")
        self.assertEqual(payload["act_abbr"], "CPP")
        self.assertEqual(payload["lang"], "fr")
        self.assertEqual(payload["heading"], "Prétentions")
        self.assertEqual(
            payload["url"],
            "https://www.fedlex.admin.ch/eli/cc/2010/267/fr"
            "?version=20250401#art_429",
        )
        self.assertEqual(payload["valid_until"], "2026-12-31")
        self.assertEqual(
            payload["section_path"], ["Titre 10 Frais de procédure"]
        )
        self.assertEqual(
            payload["paragraphs"],
            [
                {
                    "number": "1",
                    "text": "Si le prévenu est acquitté, il a droit à:",
                    "letters": [["c", "une réparation du tort moral."]],
                }
            ],
        )
        self.assertEqual(self.es.indices_used, ["fedlex_articles"])

    def test_defaults_to_french_and_accepts_other_names(self) -> None:
        self.client.force_authenticate(user=self.user)
        self.assertEqual(self._get("CPP", "429").json()["lang"], "fr")
        german = self._get("StPO", "Art. 429", lang="de").json()
        self.assertEqual(
            (german["lang"], german["heading"]), ("de", "Ansprüche")
        )
        by_sr = self._get("312.0", "429", lang="de").json()
        self.assertEqual(by_sr["act_abbr"], "StPO")

    def test_falls_back_to_another_language(self) -> None:
        self.client.force_authenticate(user=self.user)
        italian = self._get("CPP", "429", lang="it")
        self.assertEqual(italian.status_code, status.HTTP_200_OK)
        self.assertEqual(italian.json()["lang"], "fr")
        lettered = self._get("StPO", "55a", lang="de")
        self.assertEqual(lettered.json()["lang"], "fr")

    def test_missing_article_is_404(self) -> None:
        self.client.force_authenticate(user=self.user)
        for act, article in (("CPP", "999"), ("LPAC", "20"), ("CPP", "abc")):
            response = self._get(act, article, lang="fr")
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_acts_with_a_slash_are_json_404(self) -> None:
        self.client.force_authenticate(user=self.user)
        for act in ("LPA/GE", "Cst./GE", "CPP/GE"):
            response = self.client.get(f"/api/project/statutes/{act}/12/")
            self.assertEqual(
                response.status_code, status.HTTP_404_NOT_FOUND, act
            )
            self.assertEqual(response["Content-Type"], "application/json")
            self.assertEqual(
                response.json(), {"detail": "Statute article not found."}
            )
        self.assertEqual(
            reverse("api-statute-article", args=["LPA/GE", "12"]),
            "/api/project/statutes/LPA/GE/12/",
        )

    def test_unsupported_language_is_400(self) -> None:
        self.client.force_authenticate(user=self.user)
        response = self._get("CPP", "429", lang="en")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unreachable_index_is_503(self) -> None:
        self.client.force_authenticate(user=self.user)
        with mock.patch.object(
            self.es, "mget", side_effect=ESConnectionError("down")
        ):
            response = self._get("CPP", "429")
        self.assertEqual(
            response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
        )

    def test_missing_index_is_503(self) -> None:
        self.client.force_authenticate(user=self.user)
        self.es.index_exists = False
        for act in ("CPP", "LPAC"):
            response = self._get(act, "429")
            self.assertEqual(
                response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE, act
            )
            self.assertEqual(
                response.json(),
                {"detail": "The statute index is unavailable."},
            )

    @override_settings(FEDLEX_INDEX="statutes_test")
    def test_reads_the_configured_index(self) -> None:
        self.client.force_authenticate(user=self.user)
        self._get("CPP", "429")
        self.assertEqual(self.es.indices_used, ["statutes_test"])

    def test_store_is_the_statute_port_over_the_index(self) -> None:
        from literev.libs.statutes import get_statute_store

        store = get_statute_store()
        self.assertIsInstance(store, ElasticsearchStatuteStore)
        self.assertEqual(store.index, "fedlex_articles")
