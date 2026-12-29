"""The corpus analysis of a research (ADR 0008): the decisions it seeds,
the endpoint (owner only, one analysis per research, 409 when it cannot
run), the research detail's ``analysis``, the seeded document collection,
the dossier lists leaving analyses out and the deletion with the research.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from literev.libs.historical_functions import sort_all_projects
from literev.libs.project_listing import get_running_projects
from literev.libs.research.analysis import (
    AnalysisUnavailable,
    seed_decisions,
    start_analysis,
)
from literev.libs.utils import SearchUnavailable
from literev.models import LegalResearch, Project, ResearchAccessLog
from literev.tasks import seeded_documents

LAUNCH = "literev.tasks.launch_process"
RUNNING_DELETE = "literev.tasks.running_delete"


def _found(source: str, key: str, rank: int) -> dict[str, Any]:
    return {
        "citation": key,
        "source": source,
        "record_key": key,
        "level": "cantonal",
        "rank": rank,
        "read": False,
    }


MEMO: dict[str, Any] = {
    "language": "fr",
    "title": "Indemnisation",
    "case_law": [
        {"id": "S1", "source": "bundesgericht", "record_key": "BGER_1"},
        {"id": "S2", "source": "chambre_penale", "record_key": "ACPR_9"},
    ],
    "search_trace": {
        "found": [
            _found("bundesgericht", "BGER_1", 1),
            _found("chambre_penale", "ACPR_1", 2),
            _found("chambre_penale", "ACPR_1", 3),
            _found("", "NO_SOURCE", 4),
        ]
    },
}


KEYWORDS: dict[str, Any] = {
    "selected_indices": ["chambre_administrative"],
    "query": '"détention" AND "indemnité"',
    "range_begin_date": "2020-01-01",
    "range_end_date": "2024-12-31",
}


def analysis_launch() -> Any:
    """The real ``launch_process``, before a test patches it."""
    from literev.tasks import launch_process

    return launch_process


def _launch(project: Project) -> bool:
    project.is_running = True
    project.save()
    return True


class SeedDecisionsTests(APITestCase):
    def test_found_first_then_the_decisions_read_each_once(self) -> None:
        assert seed_decisions(MEMO) == [
            {"source": "bundesgericht", "record_key": "BGER_1", "rank": 1},
            {"source": "chambre_penale", "record_key": "ACPR_1", "rank": 2},
            {"source": "chambre_penale", "record_key": "ACPR_9", "rank": 3},
        ]

    def test_an_older_memo_seeds_its_first_candidates(self) -> None:
        memo = {
            "case_law": [],
            "search_trace": {
                "candidates": {"ranked": [_found("atf", "ATF_1", 1)]}
            },
        }
        assert seed_decisions(memo) == [
            {"source": "atf", "record_key": "ATF_1", "rank": 1}
        ]

    def test_a_memo_without_trace_seeds_its_reads(self) -> None:
        assert len(seed_decisions({"case_law": MEMO["case_law"]})) == 2


class ResearchAnalysisApiTests(APITestCase):
    def setUp(self) -> None:
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            username="avocate", password="pw-123456"
        )
        self.other = user_model.objects.create_user(
            username="autre", password="pw-123456"
        )
        self.client.force_authenticate(self.user)
        self.research = LegalResearch.objects.create(
            user=self.user,
            question="Indemnité pour détention ?",
            title="Indemnisation",
            status=LegalResearch.STATUS_COMPLETED,
            stage="done",
            progress=100,
            result=MEMO,
        )
        self.url = reverse("api-research-analysis", args=[self.research.pk])

    def test_opening_a_research_without_themes_starts_them(self) -> None:
        cache.clear()
        detail = reverse("api-research-detail", args=[self.research.pk])
        with patch(LAUNCH, side_effect=_launch) as launch:
            response = self.client.get(detail)
            self.client.get(detail)
        assert response.status_code == status.HTTP_200_OK
        assert response.json()["analysis"]["is_running"] is True
        launch.assert_called_once()
        assert Project.objects.filter(research=self.research).count() == 1

    def test_opening_tries_the_themes_once_an_hour(self) -> None:
        cache.clear()
        self.research.result = {**MEMO, "search_trace": {"found": []}}
        self.research.save()
        detail = reverse("api-research-detail", args=[self.research.pk])
        with (
            patch(LAUNCH, side_effect=_launch) as launch,
            patch(
                "literev.libs.research.analysis.start_analysis",
                side_effect=AnalysisUnavailable("too few"),
            ) as start,
        ):
            self.client.get(detail)
            response = self.client.get(detail)
        assert response.json()["analysis"] is None
        start.assert_called_once()
        launch.assert_not_called()

    def test_starts_one_analysis_of_the_decisions_found(self) -> None:
        with patch(LAUNCH, side_effect=_launch) as launch:
            response = self.client.post(self.url)
        assert response.status_code == status.HTTP_201_CREATED
        analysis = response.json()["analysis"]
        project = Project.objects.get(pk=analysis["project_id"])
        assert project.research_id == self.research.pk
        assert project.user == self.user
        assert project.query == ""
        assert project.natural_language_query == ""
        assert project.selected_indices == ["bundesgericht", "chambre_penale"]
        assert project.total_documents == 3
        assert [s["record_key"] for s in project.seed_decisions] == [
            "BGER_1",
            "ACPR_1",
            "ACPR_9",
        ]
        assert analysis["is_running"] is True
        launch.assert_called_once()
        assert ResearchAccessLog.objects.filter(
            research_id=self.research.pk,
            action=ResearchAccessLog.ACTION_ANALYSE,
        ).exists()

        with patch(LAUNCH, side_effect=_launch) as launch:
            again = self.client.post(self.url)
        assert again.status_code == status.HTTP_200_OK
        assert again.json()["analysis"]["project_id"] == project.pk
        launch.assert_not_called()
        assert Project.objects.filter(research=self.research).count() == 1

    def test_the_detail_and_the_get_report_the_analysis(self) -> None:
        detail = reverse("api-research-detail", args=[self.research.pk])
        assert self.client.get(self.url).json() == {"analysis": None}
        with patch(LAUNCH, side_effect=_launch):
            self.client.post(self.url)
        body = self.client.get(detail).json()["analysis"]
        assert set(body) == {
            "project_id",
            "mode",
            "query",
            "is_finish",
            "is_running",
            "step",
            "total_documents",
            "collected_documents",
        }
        assert body["collected_documents"] == 0
        assert body["mode"] == "found"

    def test_a_stalled_analysis_is_started_again(self) -> None:
        stalled = Project.objects.create(
            user=self.user,
            research=self.research,
            query="",
            seed_decisions=[{"source": "x", "record_key": "y", "rank": 1}],
        )
        with (
            patch(LAUNCH, side_effect=_launch),
            patch(RUNNING_DELETE) as running_delete,
        ):
            response = self.client.post(self.url)
        assert response.status_code == status.HTTP_201_CREATED
        running_delete.assert_called_once_with(stalled.pk)
        assert response.json()["analysis"]["project_id"] != stalled.pk

    def test_a_failed_keyword_analysis_is_started_again_as_it_was(
        self,
    ) -> None:
        cache.clear()
        failed = Project.objects.create(
            user=self.user,
            research=self.research,
            query='"détention" AND "indemnité"',
            natural_language_query=self.research.question,
            selected_indices=["chambre_administrative"],
            total_documents=40,
            step="failed",
        )
        detail = reverse("api-research-detail", args=[self.research.pk])
        with (
            patch(LAUNCH, side_effect=_launch) as launch,
            patch(
                RUNNING_DELETE,
                side_effect=lambda pk: Project.objects.filter(pk=pk).delete(),
            ),
        ):
            response = self.client.get(detail)
        launch.assert_called_once()
        analysis = response.json()["analysis"]
        assert analysis["project_id"] != failed.pk
        assert analysis["mode"] == "keywords"
        restarted = Project.objects.get(pk=analysis["project_id"])
        assert restarted.query == failed.query
        assert restarted.selected_indices == ["chambre_administrative"]
        assert restarted.seed_decisions == []

    @patch("literev.libs.search.get_number_documents", return_value=10_001)
    def test_a_query_matching_too_many_decisions_is_refused(
        self, count: MagicMock
    ) -> None:
        with (
            self.settings(PROJECT_MAX_DOCUMENTS=10_000),
            patch(LAUNCH) as launch,
        ):
            response = self.client.post(
                self.url, {"keywords": KEYWORDS}, format="json"
            )
        assert response.status_code == status.HTTP_409_CONFLICT
        assert "10000" in response.json()["detail"]
        launch.assert_not_called()

    def test_the_analysis_is_running_before_the_lock_is_released(
        self,
    ) -> None:
        # A second caller waiting on the research lock must not take the
        # new analysis for a stalled one (and delete it).
        from literev.libs.research import analysis

        seen: list[bool] = []
        real_launch = analysis_launch()

        def launch(project: Project) -> bool:
            started = real_launch(project)
            seen.append(
                Project.objects.get(pk=project.pk).is_running
                and not analysis._stalled(Project.objects.get(pk=project.pk))
            )
            return started

        with (
            patch(LAUNCH, side_effect=launch),
            patch("literev.tasks._queue_pipeline") as queue,
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.client.post(self.url)
        assert response.status_code == status.HTTP_201_CREATED
        assert seen == [True]
        queue.assert_called_once_with(
            response.json()["analysis"]["project_id"]
        )

    @patch("literev.libs.search.get_number_documents", return_value=40)
    def test_analyses_a_keyword_query_instead(self, count: MagicMock) -> None:
        with patch(LAUNCH, side_effect=_launch):
            response = self.client.post(
                self.url, {"keywords": KEYWORDS}, format="json"
            )
        assert response.status_code == status.HTTP_201_CREATED
        analysis = response.json()["analysis"]
        assert analysis["mode"] == "keywords"
        assert analysis["query"] == KEYWORDS["query"]
        project = Project.objects.get(pk=analysis["project_id"])
        assert project.research_id == self.research.pk
        assert project.name == "Indemnisation"
        assert project.selected_indices == ["chambre_administrative"]
        assert str(project.range_begin_date) == "2020-01-01"
        assert project.seed_decisions == []
        assert project.total_documents == 40

    def test_a_search_that_is_down_is_not_a_query_without_results(
        self,
    ) -> None:
        existing = Project.objects.create(
            user=self.user, research=self.research, is_running=True
        )
        with (
            patch(LAUNCH) as launch,
            patch(
                "literev.libs.search.get_number_documents",
                side_effect=SearchUnavailable("chambre_administrative"),
            ),
        ):
            response = self.client.post(
                self.url,
                {"keywords": KEYWORDS, "replace": True},
                format="json",
            )
        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        launch.assert_not_called()
        assert Project.objects.filter(pk=existing.pk).exists()

    def test_a_research_deleted_meanwhile_starts_nothing(self) -> None:
        research = LegalResearch.objects.get(pk=self.research.pk)
        LegalResearch.objects.filter(pk=research.pk).delete()
        with patch(LAUNCH) as launch, pytest.raises(AnalysisUnavailable):
            start_analysis(self.user, research)
        launch.assert_not_called()

    @patch("literev.libs.search.get_number_documents", return_value=0)
    def test_a_query_matching_nothing_is_refused(
        self, count: MagicMock
    ) -> None:
        with patch(LAUNCH) as launch:
            response = self.client.post(
                self.url, {"keywords": KEYWORDS}, format="json"
            )
        assert response.status_code == status.HTTP_409_CONFLICT
        launch.assert_not_called()
        assert not Project.objects.filter(research=self.research).exists()

    def test_an_invalid_keyword_search_is_a_bad_request(self) -> None:
        reserved = {**KEYWORDS, "query": "#PROCESS-ALL-CORPUS-LITEREV-00"}
        for keywords in ({**KEYWORDS, "selected_indices": []}, reserved):
            with patch(LAUNCH) as launch:
                response = self.client.post(
                    self.url, {"keywords": keywords}, format="json"
                )
            assert response.status_code == status.HTTP_400_BAD_REQUEST
            launch.assert_not_called()

    @patch("literev.libs.search.get_number_documents", return_value=40)
    def test_replace_deletes_the_analysis_there_is(
        self, count: MagicMock
    ) -> None:
        with patch(LAUNCH, side_effect=_launch):
            first = self.client.post(self.url).json()["analysis"]
        with (
            patch(LAUNCH, side_effect=_launch),
            patch(RUNNING_DELETE) as running_delete,
        ):
            response = self.client.post(
                self.url,
                {"keywords": KEYWORDS, "replace": True},
                format="json",
            )
        assert response.status_code == status.HTTP_201_CREATED
        running_delete.assert_called_once_with(first["project_id"])
        assert response.json()["analysis"]["mode"] == "keywords"

    def test_a_running_research_cannot_be_analysed(self) -> None:
        self.research.status = LegalResearch.STATUS_RUNNING
        self.research.save()
        with patch(LAUNCH) as launch:
            response = self.client.post(self.url)
        assert response.status_code == status.HTTP_409_CONFLICT
        launch.assert_not_called()

    def test_too_few_decisions_cannot_be_analysed(self) -> None:
        self.research.result = {
            "case_law": [MEMO["case_law"][0]],
            "search_trace": {},
        }
        self.research.save()
        with patch(LAUNCH) as launch:
            response = self.client.post(self.url)
        assert response.status_code == status.HTTP_409_CONFLICT
        launch.assert_not_called()

    def test_another_users_research_is_not_found(self) -> None:
        self.client.force_authenticate(self.other)
        with patch(LAUNCH) as launch:
            assert self.client.post(self.url).status_code == 404
            assert self.client.get(self.url).status_code == 404
        launch.assert_not_called()

    def test_signed_out_is_refused(self) -> None:
        self.client.force_authenticate(None)
        assert self.client.post(self.url).status_code in (401, 403)

    def test_the_lists_leave_the_analyses_out(self) -> None:
        keyword = Project.objects.create(user=self.user, query="bail")
        analysis = Project.objects.create(
            user=self.user, research=self.research, query=""
        )
        running = set(
            get_running_projects(self.user).values_list("pk", flat=True)
        )
        assert keyword.pk in running and analysis.pk not in running
        Project.objects.filter(pk__in=[keyword.pk, analysis.pk]).update(
            is_finish=True
        )
        finished = {
            p.pk for p in sort_all_projects(self.user, "more_documents_first")
        }
        assert keyword.pk in finished and analysis.pk not in finished

    def test_deleting_the_research_deletes_its_analysis(self) -> None:
        analysis = Project.objects.create(
            user=self.user, research=self.research, query=""
        )
        with patch(
            RUNNING_DELETE,
            side_effect=lambda pk: Project.objects.filter(pk=pk).delete(),
        ) as running_delete:
            response = self.client.delete(
                reverse("api-research-detail", args=[self.research.pk])
            )
        assert response.status_code == status.HTTP_204_NO_CONTENT
        running_delete.assert_called_once_with(analysis.pk)
        assert not Project.objects.filter(pk=analysis.pk).exists()

    def test_the_old_project_page_opens_its_corpus_dossier(self) -> None:
        self.client.force_login(self.user)
        response = self.client.get("/project/5/?tab=analysis")
        assert response.status_code == 302
        assert response["Location"] == "/dossiers/corpus/5/?tab=analysis"


class SeededDocumentsTests(APITestCase):
    def test_collects_the_index_keys_and_keeps_the_research_order(
        self,
    ) -> None:
        collector = MagicMock()
        collector.collect_by_record_keys.return_value = [
            SimpleNamespace(record_key="B", es_score=0.0),
            SimpleNamespace(record_key="A", es_score=0.0),
        ]
        seeds = [
            {"source": "idx", "record_key": "A", "rank": 1},
            {"source": "other", "record_key": "Z", "rank": 2},
            {"source": "idx", "record_key": "B", "rank": 3},
        ]
        with patch(
            "literev.tasks.dataclasses.replace",
            side_effect=lambda doc, es_score: SimpleNamespace(
                record_key=doc.record_key, es_score=es_score
            ),
        ):
            documents = seeded_documents(collector, "idx", seeds)
        collector.collect_by_record_keys.assert_called_once_with(["A", "B"])
        scores = {doc.record_key: doc.es_score for doc in documents}
        assert scores["A"] > scores["B"]
