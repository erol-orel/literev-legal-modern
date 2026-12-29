from __future__ import annotations

import json
import tempfile

from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import resolve, reverse

from literev.models import Project, ProjectRefinement
from literev.views_public import (
    AuthenticatedFrontendView,
    authenticated_frontend_app,
)


class AuthenticatedFrontendRouteTests(TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._temp_dir = tempfile.TemporaryDirectory()
        cls.manifest_path = Path(cls._temp_dir.name) / "asset-manifest.json"
        cls.manifest_path.write_text(
            json.dumps(
                {
                    "files": {
                        "main.css": "/static/css/main.test.css",
                        "main.js": "/static/js/main.test.js",
                    }
                }
            )
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._temp_dir.cleanup()
        super().tearDownClass()

    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="search-view-user",
            email="search-view@example.com",
            password="secure-password",
        )
        self.project = Project.objects.create(
            user=self.user,
            name="Frontend Project",
            query='"housing"',
            range_begin_date="2020-01-01",
            range_end_date="2020-12-31",
            total_documents=3,
            selected_indices=["chambre_administrative"],
            step="plotting",
            is_finish=True,
        )
        self.refinement = ProjectRefinement.objects.create(
            project=self.project,
            owner=self.user,
            name="Frontend Refinement",
        )

    def _page_paths(self) -> list[str]:
        return [
            reverse("corpus-dossier-page", args=[self.project.id]),
            reverse(
                "selection-page",
                args=[self.project.id, self.refinement.id],
            ),
            reverse("ask-page", args=[self.project.id]),
            reverse("ask-detail-page", args=[self.project.id, 1]),
            reverse("document-page", args=[1]),
        ]

    def test_corpus_pages_have_the_paths_of_the_frontend_routes(
        self,
    ) -> None:
        # The same paths as src/frontend/src/lib/routes.ts.
        self.assertEqual(
            self._page_paths(),
            [
                f"/dossiers/corpus/{self.project.id}/",
                f"/project/{self.project.id}/selection/{self.refinement.id}/",
                f"/project/{self.project.id}/ask/",
                f"/project/{self.project.id}/ask/1/",
                "/document/1/",
            ],
        )

    def test_authenticated_routes_share_the_same_frontend_entry_view(
        self,
    ) -> None:
        for route in self._page_paths():
            match = resolve(route)
            self.assertIs(match.func, authenticated_frontend_app)
            self.assertIs(match.func.view_class, AuthenticatedFrontendView)

    def test_authenticated_routes_redirect_guests_to_login(self) -> None:
        for route in self._page_paths():
            response = self.client.get(route)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/accounts/login/", response["Location"])
            self.assertIn(f"next={route}", response["Location"])

    def test_selection_query_string_is_kept_through_login(self) -> None:
        path = reverse(
            "selection-page", args=[self.project.id, self.refinement.id]
        )
        response = self.client.get(
            path, {"iteration": 1, "page": 2, "sort": "decision_date"}
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn(
            f"next={path}%3Fiteration%3D1%26page%3D2%26sort%3Ddecision_date",
            response["Location"],
        )

    def test_former_page_paths_are_gone(self) -> None:
        self.client.force_login(self.user)
        project, refinement = self.project.id, self.refinement.id
        for path in [
            "/historicalpage/",
            f"/tableselect/{project}/{refinement}/",
            f"/rag/{project}/",
            f"/rag/{project}/1",
            "/contentdocument/1",
            "/contentdocument_highlighted/1/",
        ]:
            with override_settings(
                FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
            ):
                response = self.client.get(path)
            self.assertEqual(response.status_code, 404, path)

    def test_the_keyword_search_page_opens_a_new_dossier(self) -> None:
        # The expert search moved into the dossier's keyword analysis.
        self.client.force_login(self.user)

        response = self.client.get("/search/?q=bail")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/dossiers/new/?q=bail")

    def test_authenticated_search_route_renders_generic_frontend_template(
        self,
    ) -> None:
        self.client.force_login(self.user)

        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get(reverse("new-dossier-page"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "generic.html")
        self.assertContains(response, 'id="root"')
        self.assertContains(response, "/static/css/main.test.css")
        self.assertContains(response, "/static/js/main.test.js")
        self.assertEqual(
            response.context["context"]["api"]["searchPreview"],
            "/api/project/search/preview/",
        )
        self.assertEqual(
            response.context["context"]["search"]["sources"][0]["value"],
            "chambre_administrative",
        )

    def test_generic_frontend_template_skips_legacy_jquery_assets(
        self,
    ) -> None:
        self.client.force_login(self.user)

        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get(reverse("new-dossier-page"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            "ajax.googleapis.com/ajax/libs/jquery/3.4.1/jquery.min.js",
        )
        self.assertNotContains(
            response,
            "cdnjs.cloudflare.com/ajax/libs/bootstrap-datepicker/1.9.0/js/bootstrap-datepicker.min.js",
        )
        self.assertNotContains(
            response, "cdn.jsdelivr.net/npm/axios/dist/axios.min.js"
        )

    def test_corpus_pages_get_the_api_map(self) -> None:
        self.client.force_login(self.user)

        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get(
                reverse(
                    "selection-page",
                    args=[self.project.id, self.refinement.id],
                )
            )

        self.assertEqual(response.status_code, 200)
        api = response.context["context"]["api"]
        self.assertEqual(
            {
                key: api[key]
                for key in [
                    "runningProjects",
                    "historicalProjects",
                    "historicalDeleteAll",
                    "projectApiBase",
                    "tableSelectionBase",
                    "documentContentBase",
                    "documentHighlightedBase",
                    "ragContextBase",
                    "ragDeleteBase",
                    "ragStatusBase",
                    "ragCreateBase",
                    "ragReportBase",
                    "ragDocumentsBase",
                ]
            },
            {
                "runningProjects": "/api/project/running/",
                "historicalProjects": "/api/project/historical/",
                "historicalDeleteAll": "/api/project/historical/delete-all/",
                "projectApiBase": "/api/project/projects/",
                "tableSelectionBase": "/api/project/tableselect/",
                "documentContentBase": "/api/project/documents/",
                "documentHighlightedBase": "/api/project/documents/rag/",
                "ragContextBase": "/api/project/rag/",
                "ragDeleteBase": "/api/project/rag/",
                "ragStatusBase": "/api/project-rags-by-project/",
                "ragCreateBase": "/api/project-rags-by-project/",
                "ragReportBase": "/api/project/rag/",
                "ragDocumentsBase": "/api/project/project-documents-rag/",
            },
        )
        self.assertEqual(
            response.context["context"]["api"]["authBase"],
            "/_allauth/browser/v1/",
        )
        self.assertNotIn("urls", response.context["context"])


class UnknownAddressTests(TestCase):
    def test_a_page_that_does_not_exist_is_the_app_s_own_404(self) -> None:
        response = self.client.get("/nimporte/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'id="root"', status_code=404)

    def test_an_unknown_api_address_answers_json(self) -> None:
        response = self.client.get("/api/project/nimporte/")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Not found."})
