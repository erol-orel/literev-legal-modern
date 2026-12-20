"""Dossiers shared with another user (``DossierShare``).

The viewer lists, opens and works on the owner's research and corpus
projects, the owner's later ones too; deleting stays the owner's, and a user
nobody shares with sees nothing of theirs.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from literev.models import DossierShare, LegalResearch, Project


class DossierShareTestCase(APITestCase):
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
