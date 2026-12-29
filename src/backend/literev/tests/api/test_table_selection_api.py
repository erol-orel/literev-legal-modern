from __future__ import annotations

import contextlib
import threading

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from literev.libs.table_choice import (
    ITERATE_STEP_NUMBER,
    IterationUnavailable,
    back_process_iterate,
    iterate_check_list,
    neighbour_documents,
)
from literev.libs.table_selection import (
    build_selection_url,
    describe_refinement_filters,
)
from literev.models import (
    Cluster,
    ClusterElement,
    Document,
    DossierShare,
    Project,
    ProjectRefinement,
    RefinementIteration,
    TableChoice,
)


class TableSelectionFixture(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="tableselect-user",
            email="tableselect@example.com",
            password="secure-password",
        )
        self.client.force_authenticate(user=self.user)

        self.project = Project.objects.create(
            user=self.user,
            name="Table Selection Project",
            query='"housing"',
            range_begin_date="2020-01-01",
            range_end_date="2020-12-31",
            total_documents=2,
            selected_indices=["chambre_administrative"],
            step="plotting",
            step_number=0,
            is_finish=True,
        )
        self.refinement = ProjectRefinement.objects.create(
            project=self.project,
            owner=self.user,
            name="Selection refinement",
            filters={"filter-union-0": {"Keyword": ["housing"]}},
        )
        self.document_1 = Document.objects.create(
            project=self.project,
            decision_type="Decision 1",
            procedure_type="Appeal",
            raw_document_text="Housing contract sample one.",
            decision_date="2020-01-03",
        )
        self.document_2 = Document.objects.create(
            project=self.project,
            decision_type="Decision 2",
            procedure_type="Appeal",
            raw_document_text="Housing contract sample two.",
            decision_date="2020-01-05",
        )
        self.iteration_1 = RefinementIteration.objects.create(
            refinement=self.refinement,
            number_documents=2,
            checked_documents_ids=[self.document_1.id],
            excluded_documents_ids=[],
            new_neighbors_ids=[],
            result_documents_ids=[self.document_1.id, self.document_2.id],
        )
        self.iteration_2 = RefinementIteration.objects.create(
            refinement=self.refinement,
            parent_iteration=self.iteration_1,
            number_documents=2,
            checked_documents_ids=[self.document_2.id],
            excluded_documents_ids=[],
            new_neighbors_ids=[],
            result_documents_ids=[self.document_1.id, self.document_2.id],
        )
        self.table_choice_1 = TableChoice.objects.create(
            user=self.user,
            project=self.project,
            document=self.document_1,
            iteration=self.iteration_1,
            is_check=True,
        )
        self.table_choice_2 = TableChoice.objects.create(
            user=self.user,
            project=self.project,
            document=self.document_2,
            iteration=self.iteration_1,
            is_check=None,
        )


class TableSelectionApiTests(TableSelectionFixture):
    def test_state_endpoint_returns_workspace_payload(self) -> None:
        response = self.client.get(
            reverse(
                "api-tableselect-state",
                args=[self.project.id, self.refinement.id],
            ),
            {
                "iteration_id": self.iteration_1.id,
                "page": 1,
                "order_by": "decision_date",
            },
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(payload["project"]["name"], "Table Selection Project")
        self.assertEqual(payload["current_iteration_id"], self.iteration_1.id)
        self.assertEqual(payload["table"]["current_page"], 1)
        self.assertEqual(len(payload["table"]["rows"]), 2)
        self.assertEqual(
            payload["filters"],
            {
                "groups": [[{"label": "Keyword", "value": "housing"}]],
                "excluded": [],
            },
        )
        self.assertEqual(
            payload["table"]["rows"][0]["content_url"],
            f"/document/{payload['table']['rows'][0]['document_pk']}/",
        )

    def test_selection_endpoint_updates_table_choices(self) -> None:
        response = self.client.put(
            reverse(
                "api-tableselect-selection",
                args=[self.project.id, self.refinement.id],
            ),
            {
                "iteration_id": self.iteration_1.id,
                "selected_documents": [self.document_2.id],
                "deselected_documents": [self.document_1.id],
                "maybe_documents": [],
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.table_choice_1.refresh_from_db()
        self.table_choice_2.refresh_from_db()
        self.iteration_1.refresh_from_db()
        self.assertFalse(self.table_choice_1.is_check)
        self.assertTrue(self.table_choice_2.is_check)
        self.assertEqual(
            self.iteration_1.checked_documents_ids, [self.document_2.id]
        )

    def test_activate_iteration_endpoint_reloads_tablechoice_state(
        self,
    ) -> None:
        response = self.client.post(
            reverse(
                "api-tableselect-iteration-activate",
                args=[
                    self.project.id,
                    self.refinement.id,
                    self.iteration_2.id,
                ],
            ),
            {"order_by": "decision_date"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        selected_document_ids = list(
            TableChoice.objects.filter(
                project=self.project, user=self.user, is_check=True
            ).values_list("document_id", flat=True)
        )
        self.assertEqual(selected_document_ids, [self.document_2.id])
        self.assertEqual(
            response.json()["url"],
            f"/project/{self.project.id}/selection/{self.refinement.id}/"
            f"?iteration={self.iteration_2.id}&page=1&sort=decision_date",
        )

    @patch("literev.libs.table_selection.iterate_check_list")
    def test_iterate_endpoint_starts_processing(
        self, mocked_iterate_check_list
    ) -> None:
        response = self.client.post(
            reverse(
                "api-tableselect-iterate",
                args=[self.project.id, self.refinement.id],
            ),
            {
                "iteration_id": self.iteration_1.id,
                "selected_documents": [self.document_1.id],
                "deselected_documents": [self.document_2.id],
                "maybe_documents": [],
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.json()["url"],
            f"/project/{self.project.id}/selection/{self.refinement.id}/",
        )
        mocked_iterate_check_list.assert_called_once_with(
            self.user,
            self.project,
            self.refinement.id,
            self.iteration_1.id,
        )

    def test_ask_selected_endpoint_returns_rag_url(self) -> None:
        response = self.client.post(
            reverse(
                "api-tableselect-ask-selected",
                args=[self.project.id, self.refinement.id],
            ),
            {
                "iteration_id": self.iteration_1.id,
                "selected_documents": [self.document_1.id],
                "deselected_documents": [self.document_2.id],
                "maybe_documents": [],
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.json()["url"],
            reverse("ask-page", args=[self.project.id]),
        )

    # Iteration ids come from the request: they only reach an iteration of
    # the user's own refinement.

    def _foreign_iteration(self) -> RefinementIteration:
        other_user = get_user_model().objects.create_user(
            username="other-tableselect-user",
            email="other-tableselect@example.com",
            password="secure-password",
        )
        other_project = Project.objects.create(
            user=other_user,
            name="Someone else's project",
            query='"bail"',
            range_begin_date="2020-01-01",
            range_end_date="2020-12-31",
            total_documents=3,
            selected_indices=["chambre_civile"],
            step="plotting",
            is_finish=True,
        )
        other_refinement = ProjectRefinement.objects.create(
            project=other_project,
            owner=other_user,
            name="Their refinement",
            filters={},
        )
        return RefinementIteration.objects.create(
            refinement=other_refinement,
            number_documents=3,
            checked_documents_ids=[11, 22, 33],
            excluded_documents_ids=[44],
            new_neighbors_ids=[],
            result_documents_ids=[11, 22, 33],
        )

    def _put_selection(self, iteration_id: int) -> int:
        response = self.client.put(
            reverse(
                "api-tableselect-selection",
                args=[self.project.id, self.refinement.id],
            ),
            {
                "iteration_id": iteration_id,
                "selected_documents": [],
                "deselected_documents": [self.document_1.id],
                "maybe_documents": [],
            },
            format="json",
        )
        return response.status_code

    def test_another_users_iteration_is_left_alone(self) -> None:
        foreign_iteration = self._foreign_iteration()

        self.assertEqual(
            self._put_selection(foreign_iteration.id),
            status.HTTP_200_OK,
        )

        foreign_iteration.refresh_from_db()
        self.assertEqual(foreign_iteration.checked_documents_ids, [11, 22, 33])
        # The user's own verdict is still saved, in their last iteration.
        self.iteration_2.refresh_from_db()
        self.assertEqual(
            self.iteration_2.refused_documents_ids, [self.document_1.id]
        )

    def test_unknown_iteration_is_not_an_error(self) -> None:
        self.assertEqual(self._put_selection(999_999), status.HTTP_200_OK)

    def test_iterate_does_not_start_from_another_users_iteration(
        self,
    ) -> None:
        back_process_iterate(
            self.user,
            self.project,
            self.refinement.id,
            self._foreign_iteration().id,
        )

        # Nothing pruned or added in the user's refinement, nothing read from
        # the other user's iteration.
        self.assertEqual(
            list(
                RefinementIteration.objects.filter(
                    refinement=self.refinement
                ).values_list("id", flat=True)
            ),
            [self.iteration_1.id, self.iteration_2.id],
        )
        self.project.refresh_from_db()
        self.assertEqual(self.project.step_number, 0)


class IterateTests(TableSelectionFixture):
    """The iterate work: a Celery task, never left "being prepared"."""

    def test_an_error_still_resets_the_project_and_keeps_iterations(
        self,
    ) -> None:
        with (
            patch(
                "literev.libs.table_choice.create_iteration",
                side_effect=RuntimeError("boom"),
            ),
            self.assertRaises(RuntimeError),
        ):
            back_process_iterate(
                self.user,
                self.project,
                self.refinement.id,
                self.iteration_1.id,
            )

        self.project.refresh_from_db()
        self.assertEqual(self.project.step_number, 0)
        # The child iteration deleted before the error is back.
        self.assertTrue(
            RefinementIteration.objects.filter(pk=self.iteration_2.pk).exists()
        )

    def test_iterate_runs_the_task_and_ends_ready(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            iterate_check_list(
                self.user,
                self.project,
                self.refinement.id,
                self.iteration_1.id,
            )

        self.project.refresh_from_db()
        self.assertEqual(self.project.step_number, 0)
        self.assertFalse(
            RefinementIteration.objects.filter(pk=self.iteration_2.pk).exists()
        )
        self.assertEqual(
            RefinementIteration.objects.filter(
                refinement=self.refinement
            ).count(),
            2,
        )

    def test_a_lost_task_no_longer_holds_the_page(self) -> None:
        Project.objects.filter(pk=self.project.pk).update(
            step_number=ITERATE_STEP_NUMBER
        )
        cache.delete(f"selection-iterate:{self.project.pk}")

        response = self.client.get(
            reverse(
                "api-tableselect-state",
                args=[self.project.id, self.refinement.id],
            ),
            {"iteration_id": self.iteration_1.id},
        )

        self.assertFalse(response.json()["processing_filters"])
        self.project.refresh_from_db()
        self.assertEqual(self.project.step_number, 0)

    def test_a_running_task_holds_the_page(self) -> None:
        Project.objects.filter(pk=self.project.pk).update(
            step_number=ITERATE_STEP_NUMBER
        )
        cache.set(f"selection-iterate:{self.project.pk}", 1, 60)
        self.addCleanup(cache.delete, f"selection-iterate:{self.project.pk}")

        response = self.client.get(
            reverse(
                "api-tableselect-state",
                args=[self.project.id, self.refinement.id],
            ),
            {"iteration_id": self.iteration_1.id},
        )

        self.assertTrue(response.json()["processing_filters"])


class OpenSelectionTests(TableSelectionFixture):
    """One open selection per user and project; every verdict stays in the
    iteration it was given in."""

    def setUp(self) -> None:
        super().setUp()
        self.other = ProjectRefinement.objects.create(
            project=self.project, owner=self.user, name="Other refinement"
        )
        self.document_3 = Document.objects.create(
            project=self.project, decision_type="Decision 3"
        )
        self.other_iteration = RefinementIteration.objects.create(
            refinement=self.other,
            number_documents=1,
            result_documents_ids=[self.document_3.id],
        )

    def _state(self, refinement: ProjectRefinement, **params) -> dict:
        response = self.client.get(
            reverse(
                "api-tableselect-state", args=[self.project.id, refinement.id]
            ),
            params,
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.json()

    def _save(self, refinement: ProjectRefinement, **data) -> None:
        response = self.client.put(
            reverse(
                "api-tableselect-selection",
                args=[self.project.id, refinement.id],
            ),
            data,
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_an_iteration_shows_its_own_decisions(self) -> None:
        self._state(self.other)
        rows = self._state(self.refinement, iteration_id=self.iteration_1.id)[
            "table"
        ]["rows"]
        self.assertEqual(
            {row["id"]: row["is_check"] for row in rows},
            {self.document_1.id: True, self.document_2.id: None},
        )

    def test_verdicts_go_to_the_iteration_they_were_given_in(self) -> None:
        # The page of the first refinement is still open in another tab.
        self._state(self.other)
        self._save(
            self.refinement,
            iteration_id=self.iteration_1.id,
            selected_documents=[self.document_2.id],
            deselected_documents=[self.document_1.id],
        )
        self.iteration_1.refresh_from_db()
        self.other_iteration.refresh_from_db()
        self.assertEqual(
            (
                self.iteration_1.checked_documents_ids,
                self.iteration_1.refused_documents_ids,
            ),
            ([self.document_2.id], [self.document_1.id]),
        )
        self.assertEqual(self.other_iteration.checked_documents_ids, [])
        # Refusals are still there when the selection is opened again.
        self._state(self.other)
        rows = self._state(self.refinement, iteration_id=self.iteration_1.id)[
            "table"
        ]["rows"]
        self.assertEqual(
            {row["id"]: row["is_check"] for row in rows},
            {self.document_1.id: False, self.document_2.id: True},
        )

    def test_questioning_the_best_decisions_loses_no_selection(self) -> None:
        self.client.post(
            reverse("api-project-ask-top-docs", args=[self.project.id])
        )
        self.assertEqual(
            TableChoice.objects.filter(user=self.user, is_check=True).count(),
            3,
        )
        counts = self._state(
            self.refinement, iteration_id=self.iteration_1.id
        )["counts"]
        self.assertEqual((counts["total_display"], counts["chosen"]), (2, 1))

    def test_check_all_changes_the_iteration_shown(self) -> None:
        self._state(self.other)
        self.client.post(
            reverse(
                "api-tableselect-check-all",
                args=[self.project.id, self.refinement.id],
            ),
            {"iteration_id": self.iteration_1.id, "mode": "yes"},
            format="json",
        )
        self.iteration_1.refresh_from_db()
        self.other_iteration.refresh_from_db()
        self.assertEqual(
            self.iteration_1.checked_documents_ids,
            [self.document_1.id, self.document_2.id],
        )
        self.assertEqual(self.other_iteration.checked_documents_ids, [])

    def test_a_refinement_without_decisions_shows_none(self) -> None:
        empty = ProjectRefinement.objects.create(
            project=self.project, owner=self.user, name="Empty"
        )
        self.assertEqual(self._state(empty)["table"]["rows"], [])

    def test_another_users_refinement_is_not_found(self) -> None:
        viewer = get_user_model().objects.create_user("viewer", password="pw")
        DossierShare.objects.create(owner=self.user, viewer=viewer)
        self.client.force_authenticate(user=viewer)
        response = self.client.get(
            reverse(
                "api-tableselect-state",
                args=[self.project.id, self.refinement.id],
            )
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_the_next_iteration_continues_its_parent(self) -> None:
        # Another selection was opened before the task ran.
        self._state(self.other)
        back_process_iterate(
            self.user, self.project, self.refinement.id, self.iteration_1.id
        )
        last = RefinementIteration.objects.order_by("id").last()
        self.assertEqual(last.parent_iteration, self.iteration_1)
        self.assertEqual(
            sorted(last.result_documents_ids),
            [self.document_1.id, self.document_2.id],
        )
        self.assertEqual(last.checked_documents_ids, [self.document_1.id])

    def test_an_iteration_that_cannot_start_is_refused(self) -> None:
        Project.objects.filter(pk=self.project.pk).update(
            step="themes", is_finish=False
        )
        state = self._state(self.refinement, iteration_id=self.iteration_1.id)
        self.assertFalse(state["project"]["can_iterate"])
        response = self.client.post(
            reverse(
                "api-tableselect-iterate",
                args=[self.project.id, self.refinement.id],
            ),
            {
                "iteration_id": self.iteration_1.id,
                "deselected_documents": [self.document_1.id],
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.project.refresh_from_db()
        self.assertEqual(self.project.step_number, 0)
        # The verdicts sent with it are saved all the same.
        self.iteration_1.refresh_from_db()
        self.assertEqual(
            self.iteration_1.refused_documents_ids, [self.document_1.id]
        )

    def test_a_second_iteration_waits_for_the_first(self) -> None:
        with patch("literev.tasks.task_iterate_selection.delay"):
            iterate_check_list(self.user, self.project, self.refinement.id, -1)
            self.addCleanup(
                cache.delete, f"selection-iterate:{self.project.pk}"
            )
            with self.assertRaises(IterationUnavailable):
                iterate_check_list(
                    self.user, self.project, self.refinement.id, -1
                )


class SelectionPagesTests(TableSelectionFixture):
    """Pages of a selection of decisions taken on the same day."""

    COUNT = 80

    def setUp(self) -> None:
        super().setUp()
        self.documents = [
            Document.objects.create(
                project=self.project, decision_date="2020-05-05"
            )
            for _ in range(self.COUNT)
        ]
        self.iteration = RefinementIteration.objects.create(
            refinement=self.refinement,
            parent_iteration=self.iteration_2,
            number_documents=self.COUNT,
            result_documents_ids=[document.id for document in self.documents],
        )

    def _page(self, page: int, order_by: str) -> dict:
        return self.client.get(
            reverse(
                "api-tableselect-state",
                args=[self.project.id, self.refinement.id],
            ),
            {
                "iteration_id": self.iteration.id,
                "page": page,
                "order_by": order_by,
            },
        ).json()["table"]

    def test_saving_a_page_moves_no_decision_to_another(self) -> None:
        for order_by in ("decision_date", "-decision_date"):
            seen: list[int] = []
            for page in range(1, self._page(1, order_by)["total_pages"] + 1):
                ids = [row["id"] for row in self._page(page, order_by)["rows"]]
                seen += ids
                self.client.put(
                    reverse(
                        "api-tableselect-selection",
                        args=[self.project.id, self.refinement.id],
                    ),
                    {
                        "iteration_id": self.iteration.id,
                        "selected_documents": ids,
                    },
                    format="json",
                )
            self.assertEqual(
                sorted(seen), [document.id for document in self.documents]
            )

    def test_undated_decisions_come_last(self) -> None:
        Document.objects.filter(pk=self.documents[3].pk).update(
            decision_date=None
        )
        for order_by in ("decision_date", "-decision_date"):
            rows = self._page(3, order_by)["rows"]
            self.assertEqual(rows[-1]["id"], self.documents[3].id)

    def test_sorting_by_relevance_reads_only_the_texts_shown(self) -> None:
        scores = {document.id: 1.0 for document in self.documents}
        with (
            patch(
                "literev.libs.table_selection.get_es_scores",
                return_value=scores,
            ),
            patch("literev.libs.scoring.get_es_scores", return_value=scores),
        ):
            self._page(1, "es_score")
            with CaptureQueriesContext(connection) as queries:
                self._page(1, "es_score")
        texts = [q for q in queries if "raw_document_text" in q["sql"]]
        self.assertEqual(len(texts), 1)
        # Not one query per decision (80 of them).
        self.assertLess(len(queries), 40)


class ConcurrentSelectionTests(TransactionTestCase):
    def test_opening_a_selection_twice_at_once(self) -> None:
        user = get_user_model().objects.create_user("twice", password="pw")
        project = Project.objects.create(user=user, name="P", is_finish=True)
        documents = [
            Document.objects.create(project=project) for _ in range(5)
        ]
        refinement = ProjectRefinement.objects.create(
            project=project, owner=user, name="r"
        )
        RefinementIteration.objects.create(
            refinement=refinement,
            result_documents_ids=[document.id for document in documents],
        )
        # Both requests reach the writing together, unless one waits.
        both = threading.Barrier(2, timeout=1)
        manager = type(TableChoice.objects)
        bulk_create = manager.bulk_create

        def slow(self, *args, **kwargs):
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait()
            return bulk_create(self, *args, **kwargs)

        codes: list[int] = []

        def get() -> None:
            try:
                client = APIClient()
                client.force_authenticate(user)
                codes.append(
                    client.get(
                        reverse(
                            "api-tableselect-state",
                            args=[project.id, refinement.id],
                        )
                    ).status_code
                )
            finally:
                connection.close()

        with patch.object(manager, "bulk_create", slow):
            threads = [threading.Thread(target=get) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(codes, [200, 200])
        self.assertEqual(TableChoice.objects.count(), 5)


class NeighbourTests(TableSelectionFixture):
    def test_neighbours_are_the_nearest_on_the_map_in_one_query(
        self,
    ) -> None:
        cluster = Cluster.objects.create(project=self.project, order=1)
        documents = [self.document_1, self.document_2] + [
            Document.objects.create(project=self.project) for _ in range(12)
        ]
        for x, document in enumerate(documents):
            ClusterElement.objects.create(
                cluster=cluster, document=document, pos_x=x, pos_y=0
            )

        with self.assertNumQueries(1):
            nearest = neighbour_documents(
                self.project, [self.document_1.id, documents[5].id]
            )

        self.assertEqual(
            nearest[self.document_1.id],
            [document.id for document in documents[1:11]],
        )
        self.assertEqual(
            nearest[documents[5].id][:2], [documents[4].id, documents[6].id]
        )
        self.assertNotIn(documents[5].id, nearest[documents[5].id])


class SelectionUrlAndFilterTests(SimpleTestCase):
    def test_selection_url_puts_iteration_page_and_sort_in_the_query(
        self,
    ) -> None:
        self.assertEqual(build_selection_url(3, 7), "/project/3/selection/7/")
        self.assertEqual(
            build_selection_url(3, 7, 11, 2, "-decision_date"),
            "/project/3/selection/7/?iteration=11&page=2&sort=-decision_date",
        )
        self.assertEqual(
            build_selection_url(3, 7, page=2),
            "/project/3/selection/7/?page=2",
        )

    def test_refinement_filters_are_described_for_display(self) -> None:
        refinement = ProjectRefinement(
            filters={
                "filter-union-0": {
                    "Topic": ["2: housing, rent, lease"],
                    "No_decis": ["ATA/12/2020"],
                },
                "filter-union-1": {"Topic": ["unclassified papers"]},
                "filter-exclude": {"year_range": ["2019"]},
            }
        )

        self.assertEqual(
            describe_refinement_filters(refinement),
            {
                "groups": [
                    [
                        {
                            "label": "Topic",
                            "value": "2",
                            "hint": "housing, rent, lease",
                        },
                        {"label": "Decision number", "value": "ATA/12/2020"},
                    ],
                    [{"label": "Topic", "value": "Unclassified decisions"}],
                ],
                "excluded": [{"label": "Decision year", "value": "2019"}],
            },
        )

    def test_refinement_without_filters_has_no_criteria(self) -> None:
        self.assertEqual(
            describe_refinement_filters(ProjectRefinement(filters="")),
            {"groups": [], "excluded": []},
        )
