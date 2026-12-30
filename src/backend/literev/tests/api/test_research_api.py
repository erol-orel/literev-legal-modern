"""API tests for the legal research assistant (docs/legal-research.md).

Covers every endpoint for unauthenticated users, other users and the owner;
creation (validation, queueing, the per-user limit, follow-ups), the
contract's JSON shapes, the paginated list, the preview of a running job,
stuck-job expiry, re-runs, feedback, deletion, the Word and PDF exports (the
converter mocked) and the decision viewer endpoint with a mocked
Elasticsearch client.
"""

from __future__ import annotations

import datetime
import json
import sys

from io import BytesIO, StringIO
from typing import Any
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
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
from literev.libs.research.report_pdf import (
    PdfConversionError,
    PdfConverterBusy,
)
from literev.models import LegalResearch, ResearchFeedback

DELAY = "literev.tasks.run_legal_research.delay"
TO_PDF = "literev.libs.research.report_pdf.docx_to_pdf"
ES_CLIENT = "literev.libs.research.case_law.elasticsearch_client"

SUMMARY_KEYS = {
    "id",
    "question",
    "title",
    "status",
    "stage",
    "progress",
    "created_at",
    "parent",
    "shared_by",
}
OBJECT_KEYS = {
    "id",
    "question",
    "facts",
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
    "preview",
    "result",
    "analysis",
    "shared_by",
}
FEEDBACK_KEYS = {"rating", "comment", "not_relevant", "updated_at"}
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
            "stance": "favourable",
            "issues": ["I1"],
        },
        {
            "id": "S2",
            "source": "vd_tc",
            "record_key": "VD_TC_1",
            "court": "Tribunal cantonal",
            "level": "cantonal",
            "citation": "CREP 2020/1",
            "holding": "Indemnité réduite.",
        },
    ],
}


def _word_text(content: bytes) -> str:
    """Text of a Word file: its paragraphs, then its table cells."""
    document = WordDocument(BytesIO(content))
    lines = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        lines.extend(cell.text for row in table.rows for cell in row.cells)
    return "\n".join(lines)


# No decision chosen or set aside by the lawyer.
NO_SELECTION: dict[str, list[Any]] = {"read": [], "exclude": []}


class ResearchApiTestCase(APITestCase):
    def setUp(self) -> None:
        # Opening a completed research starts its themes: not here.
        themes = patch("literev.api.research.ensure_themes")
        themes.start()
        self.addCleanup(themes.stop)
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
            ("get", reverse("api-research-report-pdf", args=[research.pk])),
            ("post", reverse("api-research-rerun", args=[research.pk])),
            ("get", reverse("api-research-feedback", args=[research.pk])),
            ("put", reverse("api-research-feedback", args=[research.pk])),
            ("get", reverse("api-decision", args=["atf", "ATF_1"])),
        ]

    def test_unauthenticated_requests_are_rejected(self) -> None:
        research = self._completed()
        self.client.force_authenticate(user=None)
        with (
            patch(DELAY) as delay,
            patch(ES_CLIENT) as es_client,
            patch(TO_PDF) as to_pdf,
        ):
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
        to_pdf.assert_not_called()
        self.assertTrue(LegalResearch.objects.filter(pk=research.pk).exists())
        self.assertEqual(LegalResearch.objects.count(), 1)
        self.assertFalse(ResearchFeedback.objects.exists())

    def test_other_users_research_is_not_found(self) -> None:
        theirs = self._completed(user=self.other)

        for name in (
            "api-research-detail",
            "api-research-report-docx",
            "api-research-report-pdf",
            "api-research-feedback",
        ):
            response = self.client.get(reverse(name, args=[theirs.pk]))
            self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        # Another user's research is not found before the mode is read.
        response = self.client.get(
            reverse("api-research-report-docx", args=[theirs.pk]),
            {"mode": "summary"},
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        response = self.client.delete(
            reverse("api-research-detail", args=[theirs.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(LegalResearch.objects.filter(pk=theirs.pk).exists())

        with patch(DELAY) as delay:
            response = self.client.post(
                reverse("api-research-rerun", args=[theirs.pk])
            )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        delay.assert_not_called()
        response = self.client.put(
            reverse("api-research-feedback", args=[theirs.pk]),
            {"rating": -1},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertFalse(ResearchFeedback.objects.exists())
        self.assertEqual(LegalResearch.objects.count(), 1)

        response = self.client.get(reverse("api-research"))
        self.assertEqual(response.json()["results"], [])
        self.assertEqual(response.json()["count"], 0)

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
        self.assertEqual(
            payload["options"],
            {**NO_SELECTION, "sources": [], "languages": []},
        )
        self.assertEqual(payload["result"], MEMO)
        self.assertIsNone(payload["parent"])
        self.assertTrue(payload["created_at"].endswith("Z"))

    def test_detail_serves_a_lowered_rate_as_no_award(self) -> None:
        # A memo stored before the reader classified a court's calculation
        # steps: 120 fr. a day lowered to 60 fr., 25'500 fr. for 425 days
        # (AARP/167/2024). The page shows what the export shows.
        step = {
            "source_id": "S1",
            "amount": 120,
            "currency": "CHF",
            "unit": "per_day",
            "days": None,
            "basis": "",
            "kind": "awarded",
        }
        award = {
            **step,
            "amount": 25500,
            "unit": "total",
            "days": 425,
            "basis": "art. 429 al. 1 let. c et 431 al. 2 CPP",
        }
        memo = {
            **MEMO,
            "amounts": {"comparables": [step, award]},
            "case_law": [{"id": "S1", "amounts": [step, award]}],
        }
        research = self._research(
            status=LegalResearch.STATUS_COMPLETED, result=memo
        )

        result = self.client.get(
            reverse("api-research-detail", args=[research.pk])
        ).json()["result"]

        for amounts in (
            result["amounts"]["comparables"],
            result["case_law"][0]["amounts"],
        ):
            self.assertEqual(
                [row["kind"] for row in amounts], ["other", "awarded"]
            )
        research.refresh_from_db()
        self.assertEqual(research.result, memo)

    def test_detail_warns_of_a_rate_the_decision_did_not_award(self) -> None:
        # The G1 dossier of 12 December 2026 gave AARP/167/2024 CHF 120 a
        # day where it awarded CHF 60: a memo stored before the check is
        # served with its warning, and stays as stored.
        award = {
            "amount": 25500,
            "currency": "CHF",
            "unit": "total",
            "days": 425,
            "basis": "art. 429 al. 1 let. c et 431 al. 2 CPP",
            "kind": "awarded",
        }
        memo = {
            **MEMO,
            "short_answer": "AARP/167/2024 [S1] : CHF 120 par jour.",
            "case_law": [
                {"id": "S1", "citation": "AARP/167/2024", "amounts": [award]}
            ],
            "verification": {"warnings": [], "unverified": 0},
        }
        research = self._research(
            status=LegalResearch.STATUS_COMPLETED, result=memo
        )

        result = self.client.get(
            reverse("api-research-detail", args=[research.pk])
        ).json()["result"]

        [warning] = result["verification"]["warnings"]
        self.assertTrue(
            warning.startswith(
                "Taux journalier à vérifier : CHF 120 par jour est attribué "
                "à AARP/167/2024 [S1], qui a alloué CHF 60 par jour"
            ),
            warning,
        )
        self.assertEqual(result["verification"]["unverified"], 1)
        research.refresh_from_db()
        self.assertEqual(research.result, memo)

    def test_list_returns_summaries_newest_first(self) -> None:
        older = self._completed()
        newer = self._research(question="Une autre question juridique ?")
        LegalResearch.objects.filter(pk=older.pk).update(
            created_at=timezone.now() - datetime.timedelta(days=1)
        )

        payload = self.client.get(reverse("api-research")).json()

        self.assertEqual(set(payload), {"count", "next", "active", "results"})
        results = payload["results"]
        self.assertEqual(
            [item["id"] for item in results], [newer.pk, older.pk]
        )
        self.assertTrue(all(set(item) == SUMMARY_KEYS for item in results))
        self.assertEqual(results[1]["title"], MEMO["title"])
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["active"], 1)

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

        self.assertEqual(payload["results"][0]["status"], "failed")
        self.assertEqual(payload["active"], 0)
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


class ResearchListTests(ResearchApiTestCase):
    def _page(self, **params: Any) -> dict[str, Any]:
        response = self.client.get(reverse("api-research"), params)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.json()

    def test_list_is_paginated_by_id(self) -> None:
        created = [
            self._research(question=f"Question juridique numéro {n}")
            for n in range(5)
        ]
        newest = [research.pk for research in reversed(created)]

        first = self._page(page_size=2)
        self.assertEqual([item["id"] for item in first["results"]], newest[:2])
        self.assertEqual(first["count"], 5)
        self.assertEqual(first["next"], newest[1])

        # Research created or deleted meanwhile never shifts the next page.
        self._research(question="Question juridique créée entre-temps")
        LegalResearch.objects.filter(pk=newest[0]).delete()
        second = self._page(page_size=2, before=first["next"])
        self.assertEqual(
            [item["id"] for item in second["results"]], newest[2:4]
        )
        last = self._page(page_size=2, before=second["next"])
        self.assertEqual([item["id"] for item in last["results"]], newest[4:])
        self.assertIsNone(last["next"])
        # A cursor past the end, or on a deleted row, is not an error.
        self.assertEqual(self._page(before=newest[4])["results"], [])
        self.assertEqual(len(self._page(before=newest[0])["results"]), 4)

    def test_invalid_list_parameters_answer_400(self) -> None:
        for params in (
            {"page_size": 100_000},
            {"page_size": 0},
            {"before": "x"},
            {"before": 0},
            {"q": "dé\x00tention"},
        ):
            response = self.client.get(reverse("api-research"), params)
            self.assertEqual(
                response.status_code, status.HTTP_400_BAD_REQUEST, params
            )

    def test_filter_ignores_case_and_accents(self) -> None:
        detention = self._research(
            question="Indemnisation après une DÉTENTION préventive injustifiée"
        )
        self._research(question="Résiliation d'un bail commercial à Genève")
        titled = self._research(
            question="Question sans le mot", title="Détention et tort moral"
        )

        def ids(query: str) -> list[int]:
            response = self.client.get(reverse("api-research"), {"q": query})
            return [item["id"] for item in response.json()["results"]]

        self.assertEqual(
            sorted(ids("detention")), sorted([detention.pk, titled.pk])
        )
        self.assertEqual(ids("  preventive   injustifiee "), [detention.pk])
        self.assertEqual(ids("bail (commercial"), [])
        self.assertEqual(len(ids("")), 3)

    def test_filter_folds_any_diacritic_and_apostrophe(self) -> None:
        dvorak = self._research(
            question="Droits d'auteur sur une œuvre de Dvořák jouée à Genève"
        )
        apostrophe = self._research(
            question="Calcul de l\u2019indemnité pour détention injustifiée"
        )

        def ids(query: str) -> list[int]:
            response = self.client.get(reverse("api-research"), {"q": query})
            return [item["id"] for item in response.json()["results"]]

        self.assertEqual(ids("dvorak"), [dvorak.pk])
        self.assertEqual(ids("DVOŘÁK"), [dvorak.pk])
        self.assertEqual(ids("l'indemnite"), [apostrophe.pk])
        self.assertEqual(ids("d\u2019auteur"), [dvorak.pk])
        # Control characters are ignored.
        self.assertEqual(ids("l'indem\x07nite"), [apostrophe.pk])

    def test_accent_insensitive_pattern(self) -> None:
        pattern = service.accent_insensitive_pattern("Dé  a.b'\x01")
        letters = pattern.split("\\s+")
        self.assertEqual(len(letters), 2)
        self.assertTrue(letters[0].startswith("[dD"))
        for accented in "eéèêëEÉÈÊËěĚ":
            self.assertIn(accented, pattern)
        self.assertIn("]\\.[bB", letters[1])
        self.assertTrue(letters[1].endswith("['\u2019\u02bc]"))
        self.assertNotIn("\x01", pattern)
        self.assertEqual(service.accent_insensitive_pattern("   "), "")

    def test_list_queries_do_not_grow_with_the_rows(self) -> None:
        def queries() -> int:
            with CaptureQueriesContext(connection) as captured:
                self._page(page_size=20)
            return len(captured)

        self._research(status=LegalResearch.STATUS_RUNNING)
        self._page()  # the list is logged once per window
        one_row = queries()
        for n in range(4):
            self._research(question=f"Question juridique numéro {n}")

        self.assertEqual(queries(), one_row)

    def test_active_counts_every_page(self) -> None:
        running = self._research(status=LegalResearch.STATUS_RUNNING)
        LegalResearch.objects.filter(pk=running.pk).update(
            created_at=timezone.now() - datetime.timedelta(days=3)
        )
        self._completed()
        self._research(user=self.other, status=LegalResearch.STATUS_RUNNING)

        payload = self.client.get(
            reverse("api-research"), {"page_size": 1}
        ).json()

        self.assertEqual(payload["active"], 1)
        self.assertNotEqual(payload["results"][0]["id"], running.pk)


class ResearchPreviewTests(ResearchApiTestCase):
    PREVIEW = {"language": "fr", "issues": [{"id": "I1", "question": "?"}]}

    def test_running_research_shows_its_preview(self) -> None:
        research = self._research(
            status=LegalResearch.STATUS_RUNNING, preview=self.PREVIEW
        )
        payload = self.client.get(
            reverse("api-research-detail", args=[research.pk])
        ).json()
        self.assertEqual(payload["preview"], self.PREVIEW)
        self.assertIsNone(payload["result"])

    def test_preview_is_hidden_once_the_research_ends(self) -> None:
        for fields in (
            {"status": LegalResearch.STATUS_COMPLETED, "result": MEMO},
            {"status": LegalResearch.STATUS_FAILED},
            {"status": LegalResearch.STATUS_PENDING},
        ):
            research = self._research(preview=self.PREVIEW, **fields)
            payload = self.client.get(
                reverse("api-research-detail", args=[research.pk])
            ).json()
            self.assertIsNone(payload["preview"], fields)

    def test_expired_job_loses_its_preview(self) -> None:
        research = self._research(
            status=LegalResearch.STATUS_RUNNING, preview=self.PREVIEW
        )
        LegalResearch.objects.filter(pk=research.pk).update(
            updated_at=timezone.now()
            - service.stale_after()
            - datetime.timedelta(minutes=1)
        )
        self.client.get(reverse("api-research-detail", args=[research.pk]))
        research.refresh_from_db()
        self.assertEqual(research.status, LegalResearch.STATUS_FAILED)
        self.assertIsNone(research.preview)


class ResearchRerunTests(ResearchApiTestCase):
    def _rerun(self, research: LegalResearch) -> Any:
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                reverse("api-research-rerun", args=[research.pk])
            )

    def test_rerun_starts_the_same_research_again(self) -> None:
        parent = self._completed()
        research = self._research(
            status=LegalResearch.STATUS_COMPLETED,
            result=MEMO,
            parent=parent,
            options={"sources": ["bundesgericht"], "languages": ["fr"]},
        )

        with patch(DELAY) as delay:
            response = self._rerun(research)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        payload = response.json()
        self.assertEqual(set(payload), OBJECT_KEYS)
        self.assertNotEqual(payload["id"], research.pk)
        self.assertEqual(payload["status"], "pending")
        self.assertEqual(payload["question"], research.question)
        self.assertEqual(
            payload["options"],
            {
                **NO_SELECTION,
                "sources": ["bundesgericht"],
                "languages": ["fr"],
            },
        )
        self.assertEqual(payload["parent"], parent.pk)
        delay.assert_called_once_with(payload["id"])
        research.refresh_from_db()
        self.assertEqual(research.status, LegalResearch.STATUS_COMPLETED)
        self.assertEqual(research.result, MEMO)

    def test_rerun_keeps_the_lawyer_s_answers(self) -> None:
        facts = [{"question": "Issue de la procédure ?", "answer": "Acquitté"}]
        research = self._research(
            status=LegalResearch.STATUS_COMPLETED, result=MEMO, facts=facts
        )
        with patch(DELAY):
            response = self._rerun(research)
        self.assertEqual(response.json()["facts"], facts)

    def test_rerun_with_the_lawyer_s_selection(self) -> None:
        research = self._research(
            status=LegalResearch.STATUS_COMPLETED, result=MEMO
        )
        read = {
            "source": "bundesgericht",
            "record_key": "CH_BGer_6B_1_2020",
            "citation": "6B_1/2020",
        }
        exclude = {"source": "atf", "record_key": "ATF_140_IV_1"}
        with patch(DELAY), self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("api-research-rerun", args=[research.pk]),
                {"read": [read], "exclude": [exclude]},
                format="json",
            )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        options = response.json()["options"]
        self.assertEqual(options["read"], [read])
        self.assertEqual(options["exclude"], [{**exclude, "citation": ""}])

        # Updated again without a selection, the new one keeps it.
        created = LegalResearch.objects.get(pk=response.json()["id"])
        created.status = LegalResearch.STATUS_COMPLETED
        created.save()
        with patch(DELAY):
            again = self._rerun(created)
        self.assertEqual(again.json()["options"]["read"], [read])

    def test_rerun_keeps_the_memo_s_highly_relevant_decisions(self) -> None:
        def decision(number: int, level: str = "high") -> dict[str, Any]:
            return {
                "id": f"S{number}",
                "source": "bundesgericht",
                "record_key": f"CH_BGer_6B_{number}_2020",
                "citation": f"6B_{number}/2020",
                "relevance_level": level,
            }

        research = self._research(
            status=LegalResearch.STATUS_COMPLETED,
            result={
                **MEMO,
                "case_law": [
                    decision(1),
                    decision(2, "medium"),
                    decision(3),
                    decision(4),
                ],
            },
        )
        ResearchFeedback.objects.create(
            research=research, user=self.user, not_relevant=["S3"]
        )
        excluded = {
            "source": "bundesgericht",
            "record_key": "CH_BGer_6B_4_2020",
            "citation": "6B_4/2020",
        }
        with patch(DELAY):
            response = self.client.post(
                reverse("api-research-rerun", args=[research.pk]),
                {"exclude": [excluded]},
                format="json",
            )
        created = LegalResearch.objects.get(pk=response.json()["id"])
        known = [
            {
                "source": "bundesgericht",
                "record_key": "CH_BGer_6B_1_2020",
                "citation": "6B_1/2020",
            }
        ]
        self.assertEqual(created.options["known"], known)
        self.assertEqual(
            runner.engine_options(created)["known_reads"],
            (("bundesgericht", "CH_BGer_6B_1_2020", "6B_1/2020"),),
        )

    def test_a_selection_with_an_unknown_source_is_refused(self) -> None:
        research = self._research(
            status=LegalResearch.STATUS_COMPLETED, result=MEMO
        )
        response = self.client.post(
            reverse("api-research-rerun", args=[research.pk]),
            {"read": [{"source": "nowhere", "record_key": "x"}]},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(LegalResearch.objects.count(), 1)

    def test_failed_research_can_be_run_again(self) -> None:
        research = self._research(status=LegalResearch.STATUS_FAILED)
        with patch(DELAY):
            response = self._rerun(research)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_a_parent_that_is_no_longer_usable_is_dropped(self) -> None:
        parent = self._research(status=LegalResearch.STATUS_FAILED)
        research = self._research(
            status=LegalResearch.STATUS_COMPLETED, result=MEMO, parent=parent
        )
        with patch(DELAY):
            response = self._rerun(research)
        self.assertIsNone(response.json()["parent"])

    def test_running_research_cannot_be_run_again(self) -> None:
        for state in (
            LegalResearch.STATUS_PENDING,
            LegalResearch.STATUS_RUNNING,
        ):
            research = self._research(status=state)
            with patch(DELAY) as delay:
                response = self._rerun(research)
            self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
            delay.assert_not_called()
        self.assertEqual(LegalResearch.objects.count(), 2)

    @override_settings(RESEARCH_MAX_RUNNING_PER_USER=1)
    def test_rerun_respects_the_limits(self) -> None:
        research = self._completed()
        self._research(status=LegalResearch.STATUS_RUNNING)
        with patch(DELAY) as delay:
            response = self._rerun(research)
        self.assertEqual(
            response.status_code, status.HTTP_429_TOO_MANY_REQUESTS
        )
        delay.assert_not_called()
        self.assertEqual(LegalResearch.objects.count(), 2)


class ResearchFeedbackTests(ResearchApiTestCase):
    def _url(self, research: LegalResearch) -> str:
        return reverse("api-research-feedback", args=[research.pk])

    def test_no_feedback_yet_reads_as_empty(self) -> None:
        payload = self.client.get(self._url(self._completed())).json()
        self.assertEqual(
            payload,
            {
                "rating": None,
                "comment": "",
                "not_relevant": [],
                "updated_at": None,
            },
        )

    def test_feedback_is_saved_and_replaced(self) -> None:
        research = self._completed()

        first = self.client.put(
            self._url(research),
            {
                "rating": -1,
                "comment": "  Il manque l'ATF 146 IV 231.\x07 ",
                "not_relevant": ["S2", "S2"],
            },
            format="json",
        )
        second = self.client.put(
            self._url(research), {"rating": 1}, format="json"
        )
        read = self.client.get(self._url(research)).json()

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(set(first.json()), FEEDBACK_KEYS)
        self.assertEqual(first.json()["rating"], -1)
        self.assertEqual(
            first.json()["comment"], "Il manque l'ATF 146 IV 231."
        )
        self.assertEqual(first.json()["not_relevant"], ["S2"])
        self.assertEqual(second.json()["rating"], 1)
        self.assertEqual(second.json()["not_relevant"], [])
        self.assertEqual(read, second.json())
        self.assertEqual(ResearchFeedback.objects.count(), 1)
        feedback = ResearchFeedback.objects.get()
        self.assertEqual(feedback.user, self.user)
        self.assertEqual(feedback.research, research)

    def test_invalid_feedback_is_rejected(self) -> None:
        research = self._completed()
        for body, field in (
            ({"rating": 2}, "rating"),
            ({"rating": True}, "rating"),
            ({"comment": "x" * 2001}, "comment"),
            ({"not_relevant": ["S9"]}, "not_relevant"),
            ({"not_relevant": ["L1"]}, "not_relevant"),
            ({"not_relevant": "S1"}, "not_relevant"),
            ({"not_relevant": ["S1"] * 201}, "not_relevant"),
        ):
            response = self.client.put(
                self._url(research), body, format="json"
            )
            self.assertEqual(
                response.status_code, status.HTTP_400_BAD_REQUEST, body
            )
            self.assertIn(field, response.json(), body)
        self.assertFalse(ResearchFeedback.objects.exists())

    def test_feedback_needs_a_completed_memo(self) -> None:
        for state in (
            LegalResearch.STATUS_RUNNING,
            LegalResearch.STATUS_FAILED,
        ):
            research = self._research(status=state)
            self.assertEqual(
                self.client.get(self._url(research)).status_code,
                status.HTTP_409_CONFLICT,
            )
            response = self.client.put(
                self._url(research), {"rating": 1}, format="json"
            )
            self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertFalse(ResearchFeedback.objects.exists())

    def test_feedback_goes_with_its_research(self) -> None:
        research = self._completed()
        self.client.put(self._url(research), {"rating": 1}, format="json")
        self.client.delete(reverse("api-research-detail", args=[research.pk]))
        self.assertFalse(ResearchFeedback.objects.exists())

    def test_export_writes_one_json_line_per_feedback(self) -> None:
        research = self._completed()
        self.client.put(
            self._url(research),
            {"rating": -1, "comment": "S2 hors sujet", "not_relevant": ["S2"]},
            format="json",
        )
        old = self._completed()
        self.client.put(self._url(old), {"rating": 1}, format="json")
        ResearchFeedback.objects.filter(research=old).update(
            updated_at=timezone.now() - datetime.timedelta(days=10)
        )

        everything, recent = StringIO(), StringIO()
        call_command(
            "export_research_feedback", stdout=everything, stderr=StringIO()
        )
        since = (timezone.now() - datetime.timedelta(days=1)).date()
        call_command(
            "export_research_feedback",
            since=since.isoformat(),
            stdout=recent,
            stderr=StringIO(),
        )

        lines = everything.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        [line] = recent.getvalue().splitlines()
        record = json.loads(line)
        self.assertEqual(record["research_id"], research.pk)
        self.assertEqual(record["question"], QUESTION)
        self.assertEqual(record["language"], "fr")
        self.assertEqual(record["rating"], -1)
        self.assertEqual(record["comment"], "S2 hors sujet")
        self.assertEqual(record["statutes"], ["Art. 429 al. 1 let. c CPP"])
        self.assertEqual(
            [(d["citation"], d["not_relevant"]) for d in record["decisions"]],
            [("6B_1234/2020", False), ("CREP 2020/1", True)],
        )
        self.assertEqual(record["decisions"][0]["stance"], "favourable")
        self.assertNotIn("user", record)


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
            {
                **NO_SELECTION,
                "sources": ["bundesgericht", "vd_tc"],
                "languages": ["fr", "de"],
            },
        )
        delay.assert_called_once_with(payload["id"])
        research = LegalResearch.objects.get(pk=payload["id"])
        self.assertEqual(research.user, self.user)

    def test_the_lawyer_s_answers_are_stored_with_the_question(self) -> None:
        with patch(DELAY):
            response = self._post(
                {
                    "question": QUESTION,
                    "facts": [
                        {
                            "question": " Issue de la procédure ? ",
                            "answer": "Acquittement\n définitif",
                        },
                        {"question": "Revenus ?", "answer": "  "},
                        {"answer": "Détenue à Champ-Dollon"},
                    ],
                }
            )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        expected = [
            {
                "question": "Issue de la procédure ?",
                "answer": "Acquittement définitif",
            },
            {"question": "", "answer": "Détenue à Champ-Dollon"},
        ]
        self.assertEqual(response.json()["facts"], expected)
        research = LegalResearch.objects.get(pk=response.json()["id"])
        self.assertEqual(research.facts, expected)

    def test_malformed_facts_are_rejected(self) -> None:
        cases: list[Any] = [
            "Acquitté",
            [{"question": "Issue ?", "answer": 3}],
            [{"question": "Q ?", "answer": "R"}] * 9,
        ]
        with patch(DELAY) as delay:
            for facts in cases:
                response = self._post({"question": QUESTION, "facts": facts})
                self.assertEqual(
                    response.status_code, status.HTTP_400_BAD_REQUEST, facts
                )
                self.assertIn("facts", response.json())
        delay.assert_not_called()

    def test_sources_and_languages_are_optional(self) -> None:
        with patch(DELAY):
            response = self._post({"question": QUESTION, "sources": None})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            response.json()["options"],
            {**NO_SELECTION, "sources": [], "languages": []},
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

    @override_settings(
        RESEARCH_MAX_RUNNING_GLOBAL=4, RESEARCH_MAX_RUNNING_PER_USER=2
    )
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
        RESEARCH_MAX_RUNNING_GLOBAL=2, RESEARCH_MAX_RUNNING_PER_USER=3
    )
    def test_one_user_never_holds_every_research_slot(self) -> None:
        self._research(status=LegalResearch.STATUS_RUNNING)

        with patch(DELAY):
            mine = self._post({"question": QUESTION})
            self.client.force_authenticate(user=self.other)
            theirs = self._post({"question": QUESTION})

        self.assertEqual(mine.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertIn("1 research job in progress", mine.json()["detail"])
        self.assertEqual(theirs.status_code, status.HTTP_201_CREATED)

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
        text = _word_text(response.content)
        self.assertIn(MEMO["title"], text)
        self.assertIn("Mémo de recherche", text)
        self.assertNotIn("Dossier complet", text)
        self.assertIn("6B_1234/2020", text)
        self.assertIn("(Art. 429 al. 1 let. c CPP)", text)
        self.assertNotIn("[L1]", text)

    def test_report_links_each_decision_to_its_page_in_the_app(self) -> None:
        # 6-F8: the note cited the decisions with no way to open them.
        from docx.opc.constants import RELATIONSHIP_TYPE

        research = self._completed()

        response = self.client.get(
            reverse("api-research-report-docx", args=[research.pk])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        document = WordDocument(BytesIO(response.content))
        targets = {
            rel.target_ref
            for rel in document.part.rels.values()
            if rel.reltype == RELATIONSHIP_TYPE.HYPERLINK
        }
        self.assertIn(
            "http://testserver/decision/bundesgericht/CH_BGer_6B-1234-2020/",
            targets,
        )

    def test_full_mode_is_the_full_dossier(self) -> None:
        research = self._completed()

        response = self.client.get(
            reverse("api-research-report-docx", args=[research.pk]),
            {"mode": "full"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="indemnisation-pour-4-5-mois-de-detention-'
            'provisoire-dossier-complet.docx"',
        )
        text = _word_text(response.content)
        self.assertIn("Dossier complet", text)
        self.assertNotIn("Mémo de recherche", text)

    def test_an_unknown_mode_answers_400(self) -> None:
        research = self._completed()
        for name in ("api-research-report-docx", "api-research-report-pdf"):
            with patch(TO_PDF) as to_pdf:
                response = self.client.get(
                    reverse(name, args=[research.pk]), {"mode": "summary"}
                )
            self.assertEqual(
                response.status_code, status.HTTP_400_BAD_REQUEST, name
            )
            self.assertEqual(
                response.json(), {"detail": "mode must be 'note' or 'full'."}
            )
            to_pdf.assert_not_called()

    def test_pdf_is_the_word_memo_converted(self) -> None:
        research = self._completed()

        for mode, suffix in (("note", ""), ("full", "-dossier-complet")):
            with patch(TO_PDF, return_value=b"%PDF-1.7 memo") as to_pdf:
                response = self.client.get(
                    reverse("api-research-report-pdf", args=[research.pk]),
                    {"mode": mode},
                )
            self.assertEqual(response.status_code, status.HTTP_200_OK, mode)
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertEqual(
                response["Content-Disposition"],
                'attachment; filename="indemnisation-pour-4-5-mois-de-'
                f'detention-provisoire{suffix}.pdf"',
            )
            self.assertEqual(response.content, b"%PDF-1.7 memo")
            # The converter receives the Word file of the same mode.
            (content,), _ = to_pdf.call_args
            subtitle = "Dossier complet" if mode == "full" else "Mémo de"
            self.assertIn(subtitle, _word_text(content))

    def test_pdf_answers_503_when_the_conversion_fails(self) -> None:
        research = self._completed()

        with patch(
            TO_PDF,
            side_effect=PdfConversionError("The PDF conversion failed."),
        ):
            response = self.client.get(
                reverse("api-research-report-pdf", args=[research.pk])
            )

        self.assertEqual(
            response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
        )
        self.assertEqual(
            response.json(),
            {"detail": "The PDF export is unavailable; try the Word export."},
        )

    def test_pdf_answers_503_with_retry_after_when_the_converter_is_busy(
        self,
    ) -> None:
        # X5: a conversion beyond the cap is refused at once rather than
        # hold another gunicorn worker.
        research = self._completed()

        with patch(
            TO_PDF,
            side_effect=PdfConverterBusy("Every slot is taken."),
        ):
            response = self.client.get(
                reverse("api-research-report-pdf", args=[research.pk])
            )

        self.assertEqual(
            response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
        )
        self.assertEqual(response["Retry-After"], "10")
        self.assertEqual(
            response.json(),
            {
                "detail": "The PDF export is busy; try again in a moment, "
                "or use the Word export."
            },
        )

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
        text = _word_text(response.content)
        self.assertIn("Une question enregistrée avant le nettoyage", text)
        # The quotes are in the full dossier only.
        response = self.client.get(
            reverse("api-research-report-docx", args=[research.pk]),
            {"mode": "full"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("« fin début »", _word_text(response.content))

    def test_report_needs_a_completed_memo(self) -> None:
        research = self._research(status=LegalResearch.STATUS_RUNNING)
        for name in ("api-research-report-docx", "api-research-report-pdf"):
            with patch(TO_PDF) as to_pdf:
                response = self.client.get(reverse(name, args=[research.pk]))
            self.assertEqual(
                response.status_code, status.HTTP_409_CONFLICT, name
            )
            to_pdf.assert_not_called()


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
                "outcome": None,
                "links": [],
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


INTAKE_LLM = "literev.libs.research.intake.build_research_llm"


class ResearchIntakeTests(ResearchApiTestCase):
    """« Préciser les faits »: the key questions asked before a research."""

    def setUp(self) -> None:
        super().setUp()
        cache.delete(f"research-intake:{self.user.pk}")

    def _intake(self, question: str = QUESTION) -> Any:
        return self.client.post(
            reverse("api-research-intake"),
            {"question": question},
            format="json",
        )

    def _llm(self, reply: Any) -> MagicMock:
        llm = MagicMock(name="llm")
        if isinstance(reply, Exception):
            llm.complete_json.side_effect = reply
        else:
            llm.complete_json.return_value = reply
        return llm

    def test_the_model_gives_the_key_questions(self) -> None:
        reply = {
            "questions": [
                {"question": f"Question {n} ?", "why": f"Enjeu {n}"}
                for n in range(4)
            ]
        }
        with patch(INTAKE_LLM, return_value=self._llm(reply)) as build:
            response = self._intake()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), reply)
        # Tighter limits than a research job: the call holds a web worker.
        limits = build.call_args.args[0]
        self.assertLessEqual(limits.deadline_s, 90)
        self.assertFalse(LegalResearch.objects.exists())

    def test_without_questions_the_lawyer_starts_from_the_question(
        self,
    ) -> None:
        with patch(INTAKE_LLM, return_value=self._llm(RuntimeError("down"))):
            response = self._intake()
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertIn("Start the research", response.json()["detail"])

    def test_each_user_has_an_hourly_limit(self) -> None:
        reply = {"questions": [{"question": f"Q{n} ?"} for n in range(3)]}
        with (
            patch("literev.libs.research.intake.INTAKE_PER_HOUR", 1),
            patch(INTAKE_LLM, return_value=self._llm(reply)),
        ):
            self.assertEqual(self._intake().status_code, status.HTTP_200_OK)
            response = self._intake()
        self.assertEqual(
            response.status_code, status.HTTP_429_TOO_MANY_REQUESTS
        )

    def test_the_question_is_validated(self) -> None:
        with patch(INTAKE_LLM) as build:
            response = self._intake("Bail ?")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("question", response.json())
        build.assert_not_called()

    def test_anonymous_users_are_refused(self) -> None:
        self.client.force_authenticate(user=None)
        with patch(INTAKE_LLM) as build:
            response = self._intake()
        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
        build.assert_not_called()
