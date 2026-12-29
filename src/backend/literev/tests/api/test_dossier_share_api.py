"""Dossiers shared with another user (``DossierShare``).

The viewer lists, opens and works on the owner's research and corpus
projects, the owner's later ones too; deleting stays the owner's, and a user
nobody shares with sees nothing of theirs.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from literev.libs.table_choice import get_iteration
from literev.models import (
    Document,
    DossierShare,
    LegalResearch,
    Project,
    ProjectRAG,
    ProjectRefinement,
    RefinementIteration,
    ResearchAccessLog,
    TableChoice,
)


class SharedDossierBase(APITestCase):
    def setUp(self) -> None:
        themes = patch("literev.api.research.ensure_themes")
        themes.start()
        self.addCleanup(themes.stop)
        users = get_user_model().objects
        self.owner = users.create_user(username="sebastien", password="pw")
        self.viewer = users.create_user(username="literev", password="pw")
        self.stranger = users.create_user(username="nicolas", password="pw")
        DossierShare.objects.create(owner=self.owner, viewer=self.viewer)
        self.research = self._research(self.owner)
        self.project = Project.objects.create(
            user=self.owner,
            name="Owner corpus",
            query="bail",
            is_finish=True,
            total_documents=3,
            selected_indices=["chambre_civile"],
        )

    def _research(self, user: Any) -> LegalResearch:
        return LegalResearch.objects.create(
            user=user,
            question="Résiliation du bail pour usage commercial",
            title="Bail",
            status=LegalResearch.STATUS_FAILED,
            options={"sources": [], "languages": []},
        )


class DossierShareTestCase(SharedDossierBase):
    def test_viewer_lists_and_opens_the_owners_research(self) -> None:
        own = self._research(self.viewer)
        self.client.force_authenticate(user=self.viewer)
        rows = self.client.get(reverse("api-research")).json()["results"]
        self.assertEqual(
            [(row["id"], row["shared_by"]) for row in rows],
            [(own.pk, None), (self.research.pk, "sebastien")],
        )
        detail = self.client.get(
            reverse("api-research-detail", args=[self.research.pk])
        )
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.json()["shared_by"], "sebastien")

    def test_viewer_sees_research_the_owner_makes_later(self) -> None:
        later = self._research(self.owner)
        self.client.force_authenticate(user=self.viewer)
        response = self.client.get(
            reverse("api-research-detail", args=[later.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_only_the_owner_deletes(self) -> None:
        self.client.force_authenticate(user=self.viewer)
        response = self.client.delete(
            reverse("api-research-detail", args=[self.research.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertTrue(
            LegalResearch.objects.filter(pk=self.research.pk).exists()
        )
        response = self.client.delete(
            reverse("api-project-delete", args=[self.project.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Project.objects.filter(pk=self.project.pk).exists())

    def test_the_share_goes_one_way(self) -> None:
        mine = self._research(self.viewer)
        self.client.force_authenticate(user=self.owner)
        response = self.client.get(
            reverse("api-research-detail", args=[mine.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        rows = self.client.get(reverse("api-research")).json()["results"]
        self.assertEqual([row["shared_by"] for row in rows], [None])

    def test_a_user_nobody_shares_with_sees_nothing(self) -> None:
        self.client.force_authenticate(user=self.stranger)
        response = self.client.get(
            reverse("api-research-detail", args=[self.research.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        projects = self.client.get(reverse("api-historical-projects")).json()
        self.assertEqual(projects["projects"], [])
        response = self.client.get(
            reverse("projectrag-by-project", args=[self.project.pk])
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_viewer_lists_the_owners_corpus_projects(self) -> None:
        self.client.force_authenticate(user=self.viewer)
        projects = self.client.get(reverse("api-historical-projects")).json()
        row = next(
            p for p in projects["projects"] if p["id"] == self.project.pk
        )
        self.assertEqual(row["shared_by"], "sebastien")
        self.assertFalse(row["can_delete"])
        response = self.client.get(
            reverse("projectrag-by-project", args=[self.project.pk])
        )
        self.assertNotEqual(response.status_code, status.HTTP_403_FORBIDDEN)


@patch("literev.libs.project_cleanup.revoke_rag_task")
class SharedRagDeletionTestCase(SharedDossierBase):
    """A question asked on a project is deleted by its asker or by the
    project's owner, nobody else (ADR 0011)."""

    def _run(self, project: Project, user: Any) -> ProjectRAG:
        return ProjectRAG.objects.create(
            project=project, user=user, query="Délai?", status="completed"
        )

    def _delete(self, user: Any, run: ProjectRAG) -> int:
        self.client.force_authenticate(user=user)
        return self.client.delete(
            reverse("api-rag-delete", args=[run.project_id, run.pk])
        ).status_code

    def test_viewer_cannot_delete_the_owners_question(self, _revoke) -> None:
        run = self._run(self.project, self.owner)
        self.assertEqual(
            self._delete(self.viewer, run), status.HTTP_404_NOT_FOUND
        )
        self.assertTrue(ProjectRAG.objects.filter(pk=run.pk).exists())
        _revoke.assert_not_called()

    def test_viewer_deletes_their_own_question(self, _revoke) -> None:
        run = self._run(self.project, self.viewer)
        self.assertEqual(self._delete(self.viewer, run), status.HTTP_200_OK)
        self.assertFalse(ProjectRAG.objects.filter(pk=run.pk).exists())

    def test_owner_deletes_every_question(self, _revoke) -> None:
        for asker in (self.owner, self.viewer, None):
            run = self._run(self.project, asker)
            self.assertEqual(self._delete(self.owner, run), status.HTTP_200_OK)
        self.assertFalse(ProjectRAG.objects.exists())

    def test_history_says_which_questions_the_user_may_delete(
        self, _revoke
    ) -> None:
        owners = self._run(self.project, self.owner)
        viewers = self._run(self.project, self.viewer)
        self.client.force_authenticate(user=self.viewer)
        history = self.client.get(
            reverse("api-rag-context", args=[self.project.pk])
        ).json()["history"]
        self.assertEqual(
            {entry["id"]: entry["can_delete"] for entry in history},
            {owners.pk: False, viewers.pk: True},
        )

    def test_corpus_user_cannot_delete_another_users_question(
        self, _revoke
    ) -> None:
        staff = get_user_model().objects.create_user(
            username="staff", password="pw", is_staff=True
        )
        corpus = Project.objects.create(
            user=staff,
            name="Corpus",
            query=settings.PROCESS_ALL_CORPUS_QUERY,
            selected_indices=["chambre_civile"],
        )
        run = self._run(corpus, self.owner)
        self.assertEqual(
            self._delete(self.stranger, run), status.HTTP_404_NOT_FOUND
        )
        self.assertTrue(ProjectRAG.objects.filter(pk=run.pk).exists())


class SharedAnalysisReplaceTestCase(SharedDossierBase):
    def setUp(self) -> None:
        super().setUp()
        LegalResearch.objects.filter(pk=self.research.pk).update(
            status=LegalResearch.STATUS_COMPLETED, result={"summary": ""}
        )
        self.analysis = Project.objects.create(
            user=self.owner,
            research=self.research,
            name="Analysis",
            selected_indices=["chambre_civile"],
        )

    def _replace(self, user: Any) -> Any:
        self.client.force_authenticate(user=user)
        return self.client.post(
            reverse("api-research-analysis", args=[self.research.pk]),
            {"replace": True},
            format="json",
        )

    def test_viewer_cannot_replace_the_owners_analysis(self) -> None:
        with patch("literev.api.research.start_analysis") as start:
            response = self._replace(self.viewer)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        start.assert_not_called()
        self.assertTrue(Project.objects.filter(pk=self.analysis.pk).exists())

    def test_owner_replaces_their_analysis(self) -> None:
        with patch(
            "literev.api.research.start_analysis", return_value=self.analysis
        ) as start:
            response = self._replace(self.owner)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(start.call_args.kwargs["replace"])


class SharedAccessLogTestCase(SharedDossierBase):
    def test_viewers_read_is_logged_under_the_owners_research(self) -> None:
        self.client.force_authenticate(user=self.viewer)
        self.client.get(
            reverse("api-research-detail", args=[self.research.pk])
        )
        entry = ResearchAccessLog.objects.get(
            research_id=self.research.pk,
            action=ResearchAccessLog.ACTION_VIEW,
        )
        self.assertEqual(
            (entry.username, entry.owner_user_id, entry.owner_username),
            ("literev", self.owner.pk, "sebastien"),
        )


class SharedSelectionTestCase(SharedDossierBase):
    """Each user's selection (``TableChoice``) of a shared project stays
    theirs when the other loads an iteration."""

    def test_loading_an_iteration_leaves_the_other_users_rows(self) -> None:
        documents = [
            Document.objects.create(project=self.project, raw_document_text=t)
            for t in ("a", "b", "c")
        ]
        ids = [document.pk for document in documents]
        refinement = ProjectRefinement.objects.create(
            project=self.project, owner=self.owner, name="r"
        )
        iteration = RefinementIteration.objects.create(
            refinement=refinement,
            result_documents_ids=ids,
            excluded_documents_ids=[ids[0]],
            new_neighbors_ids=[ids[1]],
            checked_documents_ids=[ids[2]],
        )
        for document in documents:
            TableChoice.objects.create(
                user=self.viewer, project=self.project, document=document
            )

        get_iteration(self.owner, self.project, refinement.pk, iteration.pk)

        self.assertEqual(
            list(
                TableChoice.objects.filter(user=self.viewer)
                .order_by("document_id")
                .values_list("to_display", "is_initial", "is_check")
            ),
            [(True, True, None)] * 3,
        )
        self.assertEqual(
            list(
                TableChoice.objects.filter(user=self.owner)
                .order_by("document_id")
                .values_list("to_display", "is_initial", "is_check")
            ),
            [(False, True, None), (True, False, None), (True, True, True)],
        )
