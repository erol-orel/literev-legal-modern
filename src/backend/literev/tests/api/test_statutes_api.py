"""Statute API: ``GET /api/project/statutes/<act>/<article>/`` and its
``cited-by/``."""

from __future__ import annotations

from typing import Any
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from elastic_transport import ApiResponseMeta, HttpHeaders
from elasticsearch import ConnectionError as ESConnectionError
from elasticsearch import NotFoundError
from rest_framework import status
from rest_framework.test import APITestCase

from lr_fedlex import CombinedStatuteStore, article_doc_id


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


# Art. 62 LPA (rsGE E 5 10) as the Geneva index holds it.
GENEVA_DOCUMENT: dict[str, Any] = {
    "sr": "E 5 10",
    "act_abbr": "LPA",
    "act_abbrs": ["LPA"],
    "act_title": "Loi sur la procédure administrative",
    "act_kind": "act",
    "lang": "fr",
    "article": "62",
    "article_sort": 62,
    "heading": "Délai de recours",
    "heading_full": "Délai de recours",
    "text": "1 Le délai de recours est de : a. 30 jours [...]",
    "paragraphs": [
        {
            "number": "1",
            "text": "Le délai de recours est de :",
            "letters": [["a", "30 jours [...]"]],
        }
    ],
    "section_path": ["Titre IV Procédure de recours en général"],
    "url": "https://silgeneve.ch/legis/data/rsg_e5_10.htm",
    "version_date": "2025-06-01",
    "valid_until": "",
}


def _commentary(language: str) -> dict[str, Any]:
    """The first paragraph of a version of a commentary on Art. 429 StPO."""
    title = {"de": "Art. 429 StPO", "fr": "Art. 429 CPP"}[language]
    return {
        "commentary_id": f"{language}-429",
        "work_key": "w429",
        "original_id": "de-429",
        "language": language,
        "original_language": "de",
        "translated": language != "de",
        "title": title,
        "kind": "article",
        "articles": ["429"],
        "subdivision": "",
        "act_abbr": title.split()[-1],
        "sr": "312.0",
        "paragraphs": 12,
        "authors": ["Anna Muster"],
        "editors": ["Ben Beispiel"],
        "citation_stem": f"OK-Muster, {title}",
        "citation_long": (
            "Anna Muster, Kommentierung zu Art. 429 StPO"
            if language == "de"
            else "Anna Muster, Commentaire de l\u2019art. 429 CPP"
        ),
        "date": "2025-03-01",
        "commentary_url": (
            f"https://onlinekommentar.ch/{language}/kommentare/stpo429"
        ),
        "pdf_url": "",
        "licence": "CC BY 4.0",
        "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    }


DOCUMENTS = [
    _document("fr", "429", "Prétentions", "1 Si le prévenu est acquitté"),
    _document("de", "429", "Ansprüche", "1 Wird die beschuldigte Person"),
    _document("fr", "55a", "Compétence", "Lorsqu'une autorité"),
    GENEVA_DOCUMENT,
]


class FakeElasticsearch:
    """Answers like Elasticsearch 8, including for a missing index."""

    def __init__(self) -> None:
        self.indices_used: list[str] = []
        self.index_exists = True
        # Paragraphs of the commentary index (onlinekommentar.ch).
        self.commentaries: list[dict[str, Any]] = []
        self.commentary_error: Exception | None = None
        self.docs = {
            article_doc_id(doc["sr"], doc["lang"], doc["article"]): doc
            for doc in DOCUMENTS
        }

    def search(self, *, index: str, **body: Any) -> dict[str, Any]:
        self.indices_used.append(index)
        if index == "commentary_paragraphs":
            if self.commentary_error is not None:
                raise self.commentary_error
            return {
                "hits": {"hits": [{"_source": c} for c in self.commentaries]}
            }
        # Otherwise only reached for abbreviations outside the catalogue
        # (LPAC).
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
                "canton",
                "commentaries",
            },
        )
        self.assertEqual(payload["sr"], "312.0")
        self.assertEqual(payload["canton"], "")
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
        self.assertEqual(payload["commentaries"], [])
        self.assertEqual(
            self.es.indices_used, ["fedlex_articles", "commentary_paragraphs"]
        )

    def test_commentaries_on_the_article(self) -> None:
        self.client.force_authenticate(user=self.user)
        self.es.commentaries = [_commentary("de"), _commentary("fr")]
        commentaries = self._get("CPP", "429", lang="fr").json()[
            "commentaries"
        ]
        self.assertEqual(len(commentaries), 1)
        self.assertEqual(
            commentaries[0],
            {
                "source": "onlinekommentar",
                "title": "Art. 429 CPP",
                "kind": "article",
                "subdivision": "",
                "language": "fr",
                "original_language": "de",
                "translated": True,
                "authors": ["Anna Muster"],
                "editors": ["Ben Beispiel"],
                "citation": "OK-Muster, Art. 429 CPP",
                "citation_long": "Anna Muster, Commentaire de l\u2019art. 429 CPP",
                "date": "2025-03-01",
                "paragraphs": 12,
                "url": "https://onlinekommentar.ch/fr/kommentare/stpo429",
                "pdf_url": "",
                "licence": "CC BY 4.0",
                "licence_url": "https://creativecommons.org/licenses/by/4.0/",
            },
        )
        # Asked about the article the statute index returned.
        self.assertEqual(self.es.indices_used[-1], "commentary_paragraphs")

    def test_unavailable_commentaries_leave_the_article(self) -> None:
        self.client.force_authenticate(user=self.user)
        self.es.commentary_error = ESConnectionError("down")
        response = self._get("CPP", "429", lang="fr")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["commentaries"], [])

    @override_settings(COMMENTARY_INDEX="doctrine_test")
    def test_reads_the_configured_commentary_index(self) -> None:
        self.client.force_authenticate(user=self.user)
        self._get("CPP", "429")
        self.assertEqual(self.es.indices_used[-1], "doctrine_test")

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
        # Geneva acts (not this article), and a federal act with a canton.
        for act in ("LPA/GE", "Cst./GE", "CPP/GE", "LPA/VD"):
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
        self.assertEqual(self.es.indices_used[0], "statutes_test")

    def test_store_is_the_statute_port_over_the_index(self) -> None:
        from literev.libs.statutes import get_statute_store

        store = get_statute_store()
        self.assertIsInstance(store, CombinedStatuteStore)
        self.assertEqual(store.federal.index, "fedlex_articles")
        assert store.geneva is not None
        self.assertEqual(store.geneva.index, "rsge_articles")

    def test_returns_a_geneva_article(self) -> None:
        self.client.force_authenticate(user=self.user)
        for act in ("E 5 10", "LPA-GE", "LPA GE", "rsGE E 5 10"):
            response = self._get(act, "62", lang="de")
            self.assertEqual(response.status_code, status.HTTP_200_OK, act)
            payload = response.json()
            self.assertEqual(
                (payload["sr"], payload["canton"], payload["lang"]),
                ("E 5 10", "GE", "fr"),
            )
            self.assertEqual(
                payload["url"], "https://silgeneve.ch/legis/data/rsg_e5_10.htm"
            )
        response = self.client.get("/api/project/statutes/LPA/GE/62/")
        self.assertEqual(response.json()["canton"], "GE")
        self.assertEqual(set(self.es.indices_used), {"rsge_articles"})

    def test_a_bare_geneva_abbreviation_is_not_looked_up_in_geneva(
        self,
    ) -> None:
        self.client.force_authenticate(user=self.user)
        response = self._get("LPA", "62")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertNotIn("rsge_articles", self.es.indices_used)

    @override_settings(RSGE_INDEX="geneva_test")
    def test_reads_the_configured_geneva_index(self) -> None:
        self.client.force_authenticate(user=self.user)
        self._get("E 5 10", "62")
        self.assertEqual(self.es.indices_used, ["geneva_test"])


def _citing_page(total: int) -> dict[str, Any]:
    """One msearch response: a decision citing art. 429 CPP."""
    passage = "une indemnité au sens de l'art. 429 CPP lui est allouée."
    return {
        "responses": [
            {
                "hits": {
                    "total": {"value": total},
                    "hits": [
                        {
                            "_index": "vd_tc",
                            "_id": "VD_1",
                            "_source": {
                                "record_key": "VD_1",
                                "citation": "CAPE 6 novembre 2026/327",
                                "decision_date": "2026-11-06",
                                "language": "fr",
                            },
                            "highlight": {"document_text": [passage]},
                        }
                    ],
                }
            }
        ]
    }


class StatuteCitedByApiTests(APITestCase):
    """``GET /api/project/statutes/<act>/<article>/cited-by/``."""

    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="statute-cited-by-user",
            email="statute-cited-by-user@example.com",
            password="secure-password",
        )
        self.es = FakeElasticsearch()
        self.case_law = mock.MagicMock()
        self.case_law.msearch.return_value = _citing_page(21)
        # The service asks the shared client for one without retries.
        self.case_law.options.return_value = self.case_law
        cache.clear()
        self.addCleanup(cache.clear)
        for target, value in (
            ("literev.libs.statutes.elasticsearch_client", self.es),
            (
                "literev.libs.research.statute_cited_by.elasticsearch_client",
                self.case_law,
            ),
        ):
            patcher = mock.patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _get(self, act: str, article: str, **params: str) -> Any:
        return self.client.get(
            reverse("api-statute-cited-by", args=[act, article]), params
        )

    def test_unauthenticated_requests_are_rejected(self) -> None:
        response = self._get("CPP", "429")
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.case_law.msearch.assert_not_called()

    def test_returns_the_citing_decisions(self) -> None:
        self.client.force_authenticate(user=self.user)
        self.assertEqual(
            reverse("api-statute-cited-by", args=["CPP", "429"]),
            "/api/project/statutes/CPP/429/cited-by/",
        )
        response = self._get("StPO", "429", lang="de", page="2")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(
            {key: payload[key] for key in ("sr", "act", "citation", "page")},
            {
                "sr": "312.0",
                "act": "StPO",
                "citation": "Art. 429 StPO",
                "page": 2,
            },
        )
        self.assertEqual((payload["total"], payload["has_more"]), (21, False))
        self.assertIs(payload["timed_out"], False)
        [decision] = payload["results"]
        self.assertEqual(decision["citation"], "CAPE 6 novembre 2026/327")
        self.assertIsNone(decision["outcome"])
        [passage] = decision["passages"]
        start, end = passage["highlights"][0]
        self.assertEqual(passage["text"][start:end], "art. 429 CPP")

    def test_count_only(self) -> None:
        self.client.force_authenticate(user=self.user)
        response = self._get("CPP", "429", count="1")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["results"], [])
        [_, body] = self.case_law.msearch.call_args.kwargs["searches"]
        self.assertEqual(body["size"], 0)

    def test_a_count_cut_short_says_so_and_is_asked_again(self) -> None:
        self.client.force_authenticate(user=self.user)
        cut = _citing_page(3)
        cut["responses"][0]["timed_out"] = True
        self.case_law.msearch.return_value = cut
        for _ in range(2):
            response = self._get("CPP", "429", count="1")
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertIs(response.json()["timed_out"], True)
        self.assertEqual(self.case_law.msearch.call_count, 2)

    def test_bad_parameters_are_400(self) -> None:
        self.client.force_authenticate(user=self.user)
        for params in (
            {"lang": "en"},
            {"page": "0"},
            {"page": "51"},
            {"page": "x"},
        ):
            response = self._get("CPP", "429", **params)
            self.assertEqual(
                response.status_code, status.HTTP_400_BAD_REQUEST, params
            )
        self.case_law.msearch.assert_not_called()

    def test_unknown_article_is_404(self) -> None:
        self.client.force_authenticate(user=self.user)
        # A Geneva article has no cited-by yet.
        for act, article in (
            ("CPP", "999"),
            ("LPA/GE", "12"),
            ("E 5 10", "62"),
        ):
            response = self._get(act, article)
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
            self.assertEqual(
                response.json(), {"detail": "Statute article not found."}
            )
        self.case_law.msearch.assert_not_called()

    def test_unavailable_indexes_are_503(self) -> None:
        self.client.force_authenticate(user=self.user)
        self.case_law.msearch.side_effect = ESConnectionError("down")
        response = self._get("CPP", "429")
        self.assertEqual(
            response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
        )
        self.assertEqual(
            response.json(),
            {"detail": "The case-law search service is unavailable."},
        )
        self.es.index_exists = False
        response = self._get("CPP", "429")
        self.assertEqual(
            response.json(), {"detail": "The statute index is unavailable."}
        )
