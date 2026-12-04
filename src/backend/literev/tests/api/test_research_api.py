"""API tests for the legal research assistant (docs/legal-research.md).

Covers every endpoint for unauthenticated users, other users and the owner;
creation (validation, queueing, the per-user limit, follow-ups), the
contract's JSON shapes, stuck-job expiry, deletion, the Word export and the
decision viewer endpoint with a mocked Elasticsearch client.
"""

from __future__ import annotations

import datetime
import sys

from io import BytesIO
from typing import Any
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from docx import Document as WordDocument
from elasticsearch import ConnectionError as ESConnectionError
from elasticsearch import NotFoundError
from rest_framework import status
from rest_framework.test import APITestCase

from literev.libs.research import runner, service
from literev.models import LegalResearch

DELAY = "literev.tasks.run_legal_research.delay"
ES_CLIENT = "literev.libs.research.case_law.elasticsearch_client"

SUMMARY_KEYS = {"id", "question", "title", "status", "created_at", "parent"}
OBJECT_KEYS = {
    "id",
    "question",
    "title",
    "status",
    "stage",
    "progress",
    "message",
    "error",
    "parent",
    "options",
    "created_at",
    "updated_at",
    "result",
}
QUESTION = (
    "Éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de "
    "détention préventive"
)
MEMO: dict[str, Any] = {
    "language": "fr",
    "title": "Indemnisation pour 4,5 mois de détention provisoire",
    "short_answer": "Une indemnité pour tort moral est due [L1], en "
    "principe CHF 200 par jour [S1].",
    "legal_bases": [
        {
            "id": "L1",
            "label": "Art. 429 al. 1 let. c CPP",
            "act": "CPP",
            "article": "429",
            "text": "1 Si le prévenu est acquitté, il a droit à ...",
        }
    ],
    "case_law": [
        {
            "id": "S1",
            "source": "bundesgericht",
            "record_key": "CH_BGer_6B-1234-2020",
            "court": "Tribunal fédéral",
            "level": "federal",
            "citation": "6B_1234/2020",
            "decision_date": "2021-03-01",
            "holding": "CHF 200 par jour de détention injustifiée.",
            "quote": "un montant de 200 francs par jour",
            "quote_verified": True,
        }
    ],
}


class ResearchApiTestCase(APITestCase):
    def setUp(self) -> None:
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="research-user",
            email="research@example.com",
            password="secure-password",
        )
        self.other = user_model.objects.create_user(
            username="other-user",
            email="other@example.com",
            password="secure-password",
        )
        self.client.force_authenticate(user=self.user)

    def _research(self, user: Any = None, **fields: Any) -> LegalResearch:
        defaults: dict[str, Any] = {
            "user": user or self.user,
            "question": QUESTION,
            "title": "Indemnisation",
            "options": {"sources": [], "languages": []},
        }
        defaults.update(fields)
        return LegalResearch.objects.create(**defaults)

    def _completed(self, user: Any = None) -> LegalResearch:
        return self._research(
            user=user,
            title=MEMO["title"],
            status=LegalResearch.STATUS_COMPLETED,
            stage="done",
            progress=100,
            result=MEMO,
        )

    def _post(self, payload: dict[str, Any]) -> Any:
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                reverse("api-research"), payload, format="json"
            )


class ResearchPermissionTests(ResearchApiTestCase):
    def _urls(self, research: LegalResearch) -> list[tuple[str, str]]:
        return [
            ("get", reverse("api-research")),
            ("post", reverse("api-research")),
            ("get", reverse("api-research-detail", args=[research.pk])),
            ("delete", reverse("api-research-detail", args=[research.pk])),
            ("get", reverse("api-research-report-docx", args=[research.pk])),
            ("get", reverse("api-decision", args=["atf", "ATF_1"])),
        ]

    def test_unauthenticated_requests_are_rejected(self) -> None:
        research = self._completed()
        self.client.force_authenticate(user=None)
        with patch(DELAY) as delay, patch(ES_CLIENT) as es_client:
            for method, url in self._urls(research):
                response = getattr(self.client, method)(
                    url, {"question": QUESTION}, format="json"
                )
                self.assertIn(
                    response.status_code,
                    (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
                    f"{method.upper()} {url}",
                )
        delay.assert_not_called()
        es_client.assert_not_called()
        self.assertTrue(LegalResearch.objects.filter(pk=research.pk).exists())

    def test_other_users_research_is_not_found(self) -> None:
        theirs = self._completed(user=self.other)

        for name in ("api-research-detail", "api-research-report-docx"):
            response = self.client.get(reverse(name, args=[theirs.pk]))
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        response = self.client.delete(
            reverse("api-research-detail", args=[theirs.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(LegalResearch.objects.filter(pk=theirs.pk).exists())

        response = self.client.get(reverse("api-research"))
        self.assertEqual(response.json(), [])

    def test_owner_can_use_every_research_endpoint(self) -> None:
        research = self._completed()

        detail = self.client.get(
            reverse("api-research-detail", args=[research.pk])
        )
        report = self.client.get(
            reverse("api-research-report-docx", args=[research.pk])
        )
        listing = self.client.get(reverse("api-research"))
        deleted = self.client.delete(
            reverse("api-research-detail", args=[research.pk])
        )

        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(report.status_code, status.HTTP_200_OK)
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)


class ResearchReadTests(ResearchApiTestCase):
    def test_detail_matches_the_contract(self) -> None:
        research = self._completed()

        payload = self.client.get(
            reverse("api-research-detail", args=[research.pk])
        ).json()

        self.assertEqual(set(payload), OBJECT_KEYS)
        self.assertEqual(payload["id"], research.pk)
        self.assertEqual(payload["status"], "completed")
        self.assertEqual(payload["stage"], "done")
        self.assertEqual(payload["progress"], 100)
        self.assertEqual(payload["options"], {"sources": [], "languages": []})
        self.assertEqual(payload["result"], MEMO)
        self.assertIsNone(payload["parent"])
        self.assertTrue(payload["created_at"].endswith("Z"))

    def test_list_returns_summaries_newest_first(self) -> None:
        older = self._completed()
        newer = self._research(question="Une autre question juridique ?")
        LegalResearch.objects.filter(pk=older.pk).update(
            created_at=timezone.now() - datetime.timedelta(days=1)
        )

        payload = self.client.get(reverse("api-research")).json()

        self.assertEqual(
            [item["id"] for item in payload], [newer.pk, older.pk]
        )
        self.assertTrue(all(set(item) == SUMMARY_KEYS for item in payload))
        self.assertEqual(payload[1]["title"], MEMO["title"])

    def test_stuck_job_is_expired_on_read(self) -> None:
        research = self._research(status=LegalResearch.STATUS_RUNNING)
        LegalResearch.objects.filter(pk=research.pk).update(
            updated_at=timezone.now()
            - service.stale_after()
            - datetime.timedelta(minutes=1)
        )
        fresh = self._research(status=LegalResearch.STATUS_RUNNING)

        payload = self.client.get(
            reverse("api-research-detail", args=[research.pk])
        ).json()
        fresh_payload = self.client.get(
            reverse("api-research-detail", args=[fresh.pk])
        ).json()

        self.assertEqual(payload["status"], "failed")
        self.assertEqual(payload["error"], service.STALE_ERROR)
        self.assertEqual(fresh_payload["status"], "running")

    def test_job_that_never_started_gets_its_own_message(self) -> None:
        research = self._research(status=LegalResearch.STATUS_PENDING)
        LegalResearch.objects.filter(pk=research.pk).update(
            updated_at=timezone.now()
            - service.stale_after()
            - datetime.timedelta(minutes=1)
        )

        payload = self.client.get(reverse("api-research")).json()

        self.assertEqual(payload[0]["status"], "failed")
        research.refresh_from_db()
        self.assertEqual(research.error, service.NEVER_STARTED_ERROR)

    def test_polling_a_live_job_writes_nothing(self) -> None:
        research = self._research(status=LegalResearch.STATUS_RUNNING)
        url = reverse("api-research-detail", args=[research.pk])

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        statements = [query["sql"].lstrip().upper() for query in queries]
        self.assertFalse(
            [sql for sql in statements if sql.startswith("UPDATE")]
        )


class ResearchCreateTests(ResearchApiTestCase):
    def test_create_queues_the_job(self) -> None:
        with patch(DELAY) as delay:
            response = self._post(
                {
                    "question": f"  {QUESTION}  ",
                    "sources": [" bundesgericht", "bundesgericht", "vd_tc"],
                    "languages": ["FR", "de"],
                }
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        payload = response.json()
        self.assertEqual(set(payload), OBJECT_KEYS)
        self.assertEqual(payload["status"], "pending")
        self.assertEqual(payload["stage"], "planning")
        self.assertEqual(payload["progress"], 0)
        self.assertEqual(payload["question"], QUESTION)
        self.assertTrue(payload["title"])
        self.assertIsNone(payload["result"])
        self.assertEqual(
            payload["options"],
            {"sources": ["bundesgericht", "vd_tc"], "languages": ["fr", "de"]},
        )
        delay.assert_called_once_with(payload["id"])
        research = LegalResearch.objects.get(pk=payload["id"])
        self.assertEqual(research.user, self.user)

    def test_sources_and_languages_are_optional(self) -> None:
        with patch(DELAY):
            response = self._post({"question": QUESTION, "sources": None})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            response.json()["options"], {"sources": [], "languages": []}
        )

    def test_invalid_requests_are_rejected(self) -> None:
        cases: list[tuple[dict[str, Any], str]] = [
            ({}, "question"),
            ({"question": "Bail ?"}, "question"),
            ({"question": "x" * 2001}, "question"),
            ({"question": "  a   b   c  "}, "question"),
            ({"question": QUESTION, "sources": ["nope"]}, "sources"),
            ({"question": QUESTION, "sources": "atf"}, "sources"),
            ({"question": QUESTION, "languages": ["en"]}, "languages"),
            ({"question": QUESTION, "parent": "abc"}, "parent"),
        ]
        with patch(DELAY) as delay:
            for payload, field in cases:
                response = self._post(payload)
                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                    payload,
                )
                self.assertIn(field, response.json(), payload)
        delay.assert_not_called()
        self.assertFalse(LegalResearch.objects.exists())

    def test_unknown_source_error_names_it(self) -> None:
        with patch(DELAY):
            response = self._post(
                {"question": QUESTION, "sources": ["atf", "nope"]}
            )
        self.assertIn("nope", response.json()["sources"][0])

    def test_source_errors_stay_short(self) -> None:
        unknown = [f"unknown-{index}" for index in range(20)]
        with patch(DELAY):
            response = self._post(
                {"question": QUESTION, "sources": [*unknown, *unknown]}
            )
        message = response.json()["sources"][0]
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("unknown-0, unknown-1", message)
        self.assertIn("and 15 more", message)
        self.assertNotIn("unknown-19", message)

    def test_oversized_lists_are_rejected_before_item_validation(
        self,
    ) -> None:
        too_many = [{"not": "a string"}] * (
            service.MAX_SOURCES_PER_REQUEST + 1
        )
        with patch(DELAY):
            response = self._post({"question": QUESTION, "sources": too_many})
            languages = self._post(
                {
                    "question": QUESTION,
                    "languages": ["fr"]
                    * (service.MAX_LANGUAGES_PER_REQUEST + 1),
                }
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.json()["sources"],
            [
                "Ensure this field has no more than "
                f"{service.MAX_SOURCES_PER_REQUEST} elements."
            ],
        )
        self.assertEqual(languages.status_code, status.HTTP_400_BAD_REQUEST)

    def test_control_characters_are_removed_from_the_question(self) -> None:
        with patch(DELAY):
            response = self._post({"question": f"{QUESTION}\x07\x1b ?"})
            with_nul = self._post({"question": f"{QUESTION}\x00 ?"})

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["question"], f"{QUESTION} ?")
        # DRF itself refuses NUL characters in a CharField.
        self.assertEqual(with_nul.status_code, status.HTTP_400_BAD_REQUEST)

    def test_follow_up_links_a_completed_parent(self) -> None:
        parent = self._completed()
        with patch(DELAY):
            response = self._post(
                {
                    "question": "Et si la détention était justifiée ?",
                    "parent": parent.pk,
                }
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.json()["parent"], parent.pk)

    def test_follow_up_needs_an_own_completed_parent(self) -> None:
        theirs = self._completed(user=self.other)
        running = self._research(status=LegalResearch.STATUS_RUNNING)
        with patch(DELAY):
            for parent in (theirs.pk, running.pk, 999999):
                response = self._post({"question": QUESTION, "parent": parent})
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST
                )
                self.assertIn("parent", response.json())

    @override_settings(RESEARCH_MAX_RUNNING_PER_USER=2)
    def test_limit_on_active_jobs_answers_429(self) -> None:
        self._research(status=LegalResearch.STATUS_PENDING)
        self._research(status=LegalResearch.STATUS_RUNNING)
        self._completed()
        self._research(user=self.other, status=LegalResearch.STATUS_RUNNING)

        with patch(DELAY) as delay:
            response = self._post({"question": QUESTION})

        self.assertEqual(
            response.status_code, status.HTTP_429_TOO_MANY_REQUESTS
        )
        self.assertIn("2 research jobs in progress", response.json()["detail"])
        delay.assert_not_called()
        self.assertEqual(
            LegalResearch.objects.filter(user=self.user).count(), 3
        )

    @override_settings(
        RESEARCH_MAX_RUNNING_GLOBAL=2, RESEARCH_MAX_RUNNING_PER_USER=5
    )
    def test_global_limit_keeps_worker_slots_for_projects(self) -> None:
        third = get_user_model().objects.create_user(
            username="third", password="secure-password"
        )
        self._research(user=self.other, status=LegalResearch.STATUS_RUNNING)
        self._research(user=third, status=LegalResearch.STATUS_PENDING)
        self._completed(user=self.other)

        with patch(DELAY) as delay:
            response = self._post({"question": QUESTION})

        self.assertEqual(
            response.status_code, status.HTTP_429_TOO_MANY_REQUESTS
        )
        self.assertIn("at capacity", response.json()["detail"])
        delay.assert_not_called()
        self.assertFalse(LegalResearch.objects.filter(user=self.user).exists())

    @override_settings(
        RESEARCH_MAX_RUNNING_GLOBAL=1, RESEARCH_MAX_RUNNING_PER_USER=5
    )
    def test_other_users_stuck_jobs_do_not_block_everyone(self) -> None:
        stuck = self._research(
            user=self.other, status=LegalResearch.STATUS_RUNNING
        )
        LegalResearch.objects.filter(pk=stuck.pk).update(
            updated_at=timezone.now()
            - service.stale_after()
            - datetime.timedelta(minutes=1)
        )

        with patch(DELAY):
            response = self._post({"question": QUESTION})

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        stuck.refresh_from_db()
        self.assertEqual(stuck.status, LegalResearch.STATUS_FAILED)

    @override_settings(RESEARCH_MAX_RUNNING_PER_USER=1)
    def test_stuck_jobs_do_not_count_toward_the_limit(self) -> None:
        stuck = self._research(status=LegalResearch.STATUS_RUNNING)
        LegalResearch.objects.filter(pk=stuck.pk).update(
            updated_at=timezone.now()
            - service.stale_after()
            - datetime.timedelta(minutes=1)
        )

        with patch(DELAY):
            response = self._post({"question": QUESTION})

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        stuck.refresh_from_db()
        self.assertEqual(stuck.status, LegalResearch.STATUS_FAILED)

    def test_queue_failure_is_reported_on_the_research(self) -> None:
        with patch(DELAY, side_effect=OSError("broker down")):
            response = self._post({"question": QUESTION})

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        detail = self.client.get(
            reverse("api-research-detail", args=[response.json()["id"]])
        ).json()
        self.assertEqual(detail["status"], "failed")
        self.assertEqual(detail["error"], service.QUEUE_ERROR)

    def test_created_research_runs_to_completion(self) -> None:
        """End to end through the eager Celery task with a fake engine."""
        from literev.tests.test_research_task import FakeEngine

        engine = FakeEngine(lambda on_progress: MEMO)
        with (
            patch.dict(sys.modules, {"lr_research": engine.module()}),
            patch.object(runner, "elasticsearch_client"),
            patch.object(runner, "build_statute_port"),
            patch.object(runner, "build_research_llm"),
        ):
            created = self._post({"question": QUESTION, "languages": ["fr"]})

        detail = self.client.get(
            reverse("api-research-detail", args=[created.json()["id"]])
        ).json()
        self.assertEqual(detail["status"], "completed")
        self.assertEqual(detail["result"], MEMO)
        self.assertEqual(detail["title"], MEMO["title"])
        self.assertEqual(engine.calls[0]["options"].languages, ("fr",))


class ResearchDeleteAndReportTests(ResearchApiTestCase):
    def test_delete_removes_the_research_and_keeps_follow_ups(self) -> None:
        parent = self._completed()
        child = self._research(parent=parent)

        response = self.client.delete(
            reverse("api-research-detail", args=[parent.pk])
        )

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(LegalResearch.objects.filter(pk=parent.pk).exists())
        child.refresh_from_db()
        self.assertIsNone(child.parent)

    def test_report_is_a_word_memo(self) -> None:
        research = self._completed()

        response = self.client.get(
            reverse("api-research-report-docx", args=[research.pk])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            response["Content-Type"].startswith(
                "application/vnd.openxmlformats-officedocument"
            )
        )
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="indemnisation-pour-4-5-mois-de-detention-'
            'provisoire.docx"',
        )
        document = WordDocument(BytesIO(response.content))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn(MEMO["title"], text)
        self.assertIn("6B_1234/2020", text)
        self.assertIn("[Art. 429 al. 1 let. c CPP]", text)

    def test_report_survives_control_characters(self) -> None:
        memo = {
            **MEMO,
            "case_law": [{**MEMO["case_law"][0], "quote": "fin\x0cdébut\x1b"}],
        }
        research = self._research(
            question="Une question\x07 enregistrée avant le nettoyage",
            status=LegalResearch.STATUS_COMPLETED,
            result=memo,
        )

        response = self.client.get(
            reverse("api-research-report-docx", args=[research.pk])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        document = WordDocument(BytesIO(response.content))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        self.assertIn("Une question enregistrée avant le nettoyage", text)
        self.assertIn("« fin début »", text)

    def test_report_needs_a_completed_memo(self) -> None:
        research = self._research(status=LegalResearch.STATUS_RUNNING)
        response = self.client.get(
            reverse("api-research-report-docx", args=[research.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)


class DecisionApiTests(ResearchApiTestCase):
    def _client(self, **behaviour: Any) -> MagicMock:
        client = MagicMock()
        for name, value in behaviour.items():
            setattr(client, name, value)
        return client

    def test_returns_the_decision_object(self) -> None:
        client = MagicMock()
        client.get.return_value = {
            "found": True,
            "_source": {
                "record_key": "CH_BGer_006_6B-1234-2020_2021-03-01",
                "document_text": "Texte intégral",
                "decision_type": "6B_1234/2020",
                "decision_date": "2021-03-01",
                "language": "fr",
                "title": "Détention provisoire; indemnité",
                "url": "https://entscheidsuche.ch/docs/x.html",
            },
        }
        with patch(ES_CLIENT, return_value=client):
            response = self.client.get(
                reverse(
                    "api-decision",
                    args=[
                        "bundesgericht",
                        "CH_BGer_006_6B-1234-2020_2021-03-01",
                    ],
                )
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.json(),
            {
                "source": "bundesgericht",
                "record_key": "CH_BGer_006_6B-1234-2020_2021-03-01",
                "court": "Tribunal fédéral (Bundesgericht)",
                "level": "federal",
                "canton": "CH",
                "citation": "6B_1234/2020",
                "decision_date": "2021-03-01",
                "language": "fr",
                "title": "Détention provisoire; indemnité",
                "url": "https://entscheidsuche.ch/docs/x.html",
                "credit": "",
                "ocr": False,
                "unofficial_translation": False,
                "text": "Texte intégral",
                "sections": None,
            },
        )

    def test_record_keys_may_contain_slashes(self) -> None:
        client = MagicMock()
        client.get.return_value = {
            "_source": {"record_key": "ACPR/12/2021", "document_text": "T"}
        }
        with patch(ES_CLIENT, return_value=client):
            response = self.client.get(
                "/api/project/decisions/chambre_penale/ACPR/12/2021/"
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(client.get.call_args.kwargs["id"], "ACPR/12/2021")

    def test_record_keys_may_arrive_as_one_encoded_segment(self) -> None:
        """The SPA encodes a key's slashes (%2F) so ".." cannot escape."""
        client = MagicMock()
        client.get.return_value = {
            "_source": {"record_key": "ACPR/12/2021", "document_text": "T"}
        }
        with patch(ES_CLIENT, return_value=client):
            response = self.client.get(
                "/api/project/decisions/chambre_penale/ACPR%2F12%2F2021/"
            )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(client.get.call_args.kwargs["id"], "ACPR/12/2021")

    def test_missing_decision_is_404(self) -> None:
        client = MagicMock()
        client.get.side_effect = NotFoundError(
            "not found", MagicMock(status=404), {}
        )
        client.search.return_value = {"hits": {"hits": []}}
        with patch(ES_CLIENT, return_value=client):
            response = self.client.get(
                reverse("api-decision", args=["atf", "missing"])
            )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_unknown_source_is_404_without_querying(self) -> None:
        with patch(ES_CLIENT) as es_client:
            response = self.client.get(
                reverse("api-decision", args=[".security", "x"])
            )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        es_client.assert_not_called()

    def test_search_outage_is_503(self) -> None:
        client = MagicMock()
        client.get.side_effect = ESConnectionError("down")
        with patch(ES_CLIENT, return_value=client):
            response = self.client.get(
                reverse("api-decision", args=["atf", "x"])
            )
        self.assertEqual(
            response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
        )
