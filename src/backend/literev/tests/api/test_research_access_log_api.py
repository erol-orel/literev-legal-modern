"""Research access log: what the API records, the admin and the purge.

The log says who did what with which research and when, never the question
(docs/legal-research.md, "Confidentiality"). Covers each logged action, the
de-duplication of polled views, failed accesses (not logged), the read-only
admin, and the retention purge (``purge_expired`` and ``purge_research``).
"""

from __future__ import annotations

import datetime

from io import StringIO
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from literev.libs.research import access_log
from literev.models import LegalResearch, ResearchAccessLog

DELAY = "literev.tasks.run_legal_research.delay"
QUESTION = (
    "Mon client, Jean Dupont, a passé 4,5 mois en détention préventive à "
    "Genève : quelle indemnisation ?"
)
MEMO: dict[str, Any] = {
    "language": "fr",
    "title": "Indemnisation de la détention",
    "short_answer": "Une indemnité est due.",
}


class AccessLogTestCase(APITestCase):
    def setUp(self) -> None:
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="lawyer", email="lawyer@example.com", password="pw-1234!"
        )
        self.other = user_model.objects.create_user(
            username="other", email="other@example.com", password="pw-1234!"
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

    def _entries(self) -> list[tuple[str, int, str]]:
        return [
            (entry.username, entry.research_id, entry.action)
            for entry in ResearchAccessLog.objects.order_by("id")
        ]


class ApiAccessLogTests(AccessLogTestCase):
    def test_create_is_logged(self) -> None:
        with patch(DELAY):
            response = self.client.post(
                reverse("api-research"), {"question": QUESTION}, format="json"
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            self._entries(), [("lawyer", response.data["id"], "create")]
        )

    def test_rejected_create_is_not_logged(self) -> None:
        response = self.client.post(
            reverse("api-research"), {"question": "short"}, format="json"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self._entries(), [])

    def test_polled_views_are_logged_once_per_window(self) -> None:
        research = self._research(status=LegalResearch.STATUS_RUNNING)
        url = reverse("api-research-detail", args=[research.pk])

        for _ in range(3):
            self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self._entries(), [("lawyer", research.pk, "view")])

        later = timezone.now() + access_log.VIEW_LOG_WINDOW
        with patch("django.utils.timezone.now", return_value=later):
            self.client.get(url)
        self.assertEqual(
            self._entries(),
            [("lawyer", research.pk, "view"), ("lawyer", research.pk, "view")],
        )

    def test_word_export_is_logged_each_time(self) -> None:
        research = self._research(
            status=LegalResearch.STATUS_COMPLETED, result=MEMO
        )
        url = reverse("api-research-report-docx", args=[research.pk])

        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 200)

        self.assertEqual(
            self._entries(),
            [
                ("lawyer", research.pk, "export"),
                ("lawyer", research.pk, "export"),
            ],
        )

    def test_export_before_completion_is_not_logged(self) -> None:
        research = self._research(status=LegalResearch.STATUS_RUNNING)
        response = self.client.get(
            reverse("api-research-report-docx", args=[research.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(self._entries(), [])

    def test_delete_is_logged_and_outlives_the_research(self) -> None:
        research = self._research()
        url = reverse("api-research-detail", args=[research.pk])

        self.assertEqual(self.client.delete(url).status_code, 204)

        self.assertFalse(LegalResearch.objects.filter(pk=research.pk).exists())
        self.assertEqual(self._entries(), [("lawyer", research.pk, "delete")])

    def test_another_users_research_leaves_no_entry(self) -> None:
        research = self._research(
            user=self.other,
            status=LegalResearch.STATUS_COMPLETED,
            result=MEMO,
        )
        for url in (
            reverse("api-research-detail", args=[research.pk]),
            reverse("api-research-report-docx", args=[research.pk]),
        ):
            self.assertEqual(self.client.get(url).status_code, 404)
        detail = reverse("api-research-detail", args=[research.pk])
        self.assertEqual(self.client.delete(detail).status_code, 404)

        self.assertEqual(self._entries(), [])

    def test_entries_never_hold_the_question(self) -> None:
        research = self._research(
            status=LegalResearch.STATUS_COMPLETED, result=MEMO
        )
        self.client.get(reverse("api-research-detail", args=[research.pk]))
        entry = ResearchAccessLog.objects.get()

        values = " ".join(
            str(getattr(entry, field.attname))
            for field in ResearchAccessLog._meta.fields
        )
        self.assertNotIn("Dupont", values)
        self.assertNotIn("Dupont", str(entry))
        self.assertNotIn("Dupont", str(research))

    def test_unknown_action_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            access_log.record_access(self.user, 1, "read")

    def test_deleting_the_user_keeps_the_username(self) -> None:
        research = self._research()
        access_log.record_access(
            self.user, research.pk, ResearchAccessLog.ACTION_VIEW
        )

        self.user.delete()

        entry = ResearchAccessLog.objects.get()
        self.assertIsNone(entry.user)
        self.assertEqual(entry.username, "lawyer")


class AccessLogAdminTests(AccessLogTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin = get_user_model().objects.create_superuser(
            username="admin", email="admin@example.com", password="pw-1234!"
        )
        self.browser = APIClient()
        self.browser.force_login(self.admin)

    def test_admin_lists_entries_read_only(self) -> None:
        research = self._research()
        access_log.record_access(
            self.user, research.pk, ResearchAccessLog.ACTION_VIEW
        )
        entry = ResearchAccessLog.objects.get()

        listing = self.browser.get(
            reverse("admin:literev_researchaccesslog_changelist"),
            {"q": str(research.pk)},
        )
        self.assertEqual(listing.status_code, 200)
        self.assertContains(listing, "lawyer")
        self.assertNotContains(listing, "Dupont")

        detail = self.browser.get(
            reverse("admin:literev_researchaccesslog_change", args=[entry.pk])
        )
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, 'type="submit" value="Save"')

        for name, args in (
            ("admin:literev_researchaccesslog_add", []),
            ("admin:literev_researchaccesslog_delete", [entry.pk]),
        ):
            response = self.browser.get(reverse(name, args=args))
            self.assertIn(response.status_code, (302, 403))
        self.assertTrue(ResearchAccessLog.objects.filter(pk=entry.pk).exists())

    def test_search_by_text_does_not_fail(self) -> None:
        response = self.browser.get(
            reverse("admin:literev_researchaccesslog_changelist"),
            {"q": "lawyer"},
        )
        self.assertEqual(response.status_code, 200)


class PurgeTests(AccessLogTestCase):
    NOW = datetime.datetime(2026, 12, 4, 3, 0, tzinfo=datetime.timezone.utc)

    def _aged(self, days: int, **fields: Any) -> LegalResearch:
        research = self._research(**fields)
        LegalResearch.objects.filter(pk=research.pk).update(
            created_at=self.NOW - datetime.timedelta(days=days)
        )
        return research

    def _log(self, days: int, research_id: int = 1) -> ResearchAccessLog:
        return ResearchAccessLog.objects.create(
            user=self.user,
            username="lawyer",
            research_id=research_id,
            action=ResearchAccessLog.ACTION_VIEW,
            created_at=self.NOW - datetime.timedelta(days=days),
        )

    def test_research_past_retention_are_deleted_and_logged(self) -> None:
        old = self._aged(91)
        recent = self._aged(89)
        follow_up = self._aged(10, parent=old)

        result = access_log.purge_expired(
            research_days=90, access_log_days=0, now=self.NOW
        )

        self.assertEqual(result.research, 1)
        self.assertEqual(
            list(
                LegalResearch.objects.order_by("pk").values_list(
                    "pk", flat=True
                )
            ),
            [recent.pk, follow_up.pk],
        )
        follow_up.refresh_from_db()
        self.assertIsNone(follow_up.parent)
        purge = ResearchAccessLog.objects.get()
        self.assertEqual(
            (purge.research_id, purge.action, purge.user, purge.username),
            (old.pk, ResearchAccessLog.ACTION_PURGE, None, ""),
        )

    def test_retention_unset_keeps_research_forever(self) -> None:
        self._aged(5000)

        for days in (None, 0):
            result = access_log.purge_expired(
                research_days=days, access_log_days=None, now=self.NOW
            )
            self.assertEqual(result.research, 0)
            self.assertIsNone(result.research_cutoff)
        self.assertEqual(LegalResearch.objects.count(), 1)

    def test_access_log_has_its_own_horizon(self) -> None:
        self._log(731)
        kept = self._log(729)
        old = self._aged(100)

        result = access_log.purge_expired(
            research_days=30, access_log_days=730, now=self.NOW
        )

        self.assertEqual(result.access_logs, 1)
        self.assertEqual(
            sorted(
                ResearchAccessLog.objects.values_list("research_id", "action")
            ),
            sorted([(kept.research_id, "view"), (old.pk, "purge")]),
        )

    def test_dry_run_deletes_nothing(self) -> None:
        self._aged(91)
        self._log(800)

        result = access_log.purge_expired(
            research_days=90, access_log_days=730, now=self.NOW, dry_run=True
        )

        self.assertEqual((result.research, result.access_logs), (1, 1))
        self.assertEqual(LegalResearch.objects.count(), 1)
        self.assertEqual(ResearchAccessLog.objects.count(), 1)

    def test_purge_runs_in_batches_and_is_idempotent(self) -> None:
        for _ in range(3):
            self._aged(200)

        with patch.object(access_log, "PURGE_BATCH_SIZE", 2):
            first = access_log.purge_expired(
                research_days=90, access_log_days=None, now=self.NOW
            )
        second = access_log.purge_expired(
            research_days=90, access_log_days=None, now=self.NOW
        )

        self.assertEqual((first.research, second.research), (3, 0))
        self.assertEqual(
            ResearchAccessLog.objects.filter(
                action=ResearchAccessLog.ACTION_PURGE
            ).count(),
            3,
        )

    @override_settings(
        RESEARCH_RETENTION_DAYS=90, RESEARCH_ACCESS_LOG_RETENTION_DAYS=730
    )
    def test_command_reports_what_it_deleted(self) -> None:
        old = self._research()
        LegalResearch.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - datetime.timedelta(days=120)
        )
        self._research()
        out = StringIO()

        call_command("purge_research", "--dry-run", stdout=out)
        self.assertIn("Would delete 1 research", out.getvalue())
        self.assertEqual(LegalResearch.objects.count(), 2)

        out = StringIO()
        call_command("purge_research", stdout=out)
        self.assertIn("Deleted 1 research", out.getvalue())
        self.assertIn("Deleted 0 access-log entries", out.getvalue())
        self.assertEqual(LegalResearch.objects.count(), 1)

    @override_settings(
        RESEARCH_RETENTION_DAYS=0, RESEARCH_ACCESS_LOG_RETENTION_DAYS=0
    )
    def test_command_keeps_everything_when_retention_is_off(self) -> None:
        self._aged(5000)
        out = StringIO()

        call_command("purge_research", stdout=out)

        self.assertIn("Research are kept forever", out.getvalue())
        self.assertIn("Access-log entries are kept forever", out.getvalue())
        self.assertEqual(LegalResearch.objects.count(), 1)
