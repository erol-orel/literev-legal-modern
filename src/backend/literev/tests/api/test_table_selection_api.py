from __future__ import annotations

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from literev.libs.table_choice import back_process_iterate
from literev.libs.table_selection import (
    build_selection_url,
    describe_refinement_filters,
)
from literev.models import (
    Document,
    Project,
    ProjectRefinement,
    RefinementIteration,
    TableChoice,
)


class TableSelectionApiTests(APITestCase):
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
            is_check=True,
        )
        self.table_choice_2 = TableChoice.objects.create(
            user=self.user,
            project=self.project,
            document=self.document_2,
            is_check=None,
        )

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
                "selected_documents": [self.table_choice_2.id],
                "deselected_documents": [self.table_choice_1.id],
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
                "selected_documents": [self.table_choice_1.id],
                "deselected_documents": [self.table_choice_2.id],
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
                "selected_documents": [self.table_choice_1.id],
                "deselected_documents": [self.table_choice_2.id],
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
                "deselected_documents": [self.table_choice_1.id],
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
        # The user's own selection is still saved.
        self.table_choice_1.refresh_from_db()
        self.assertFalse(self.table_choice_1.is_check)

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
