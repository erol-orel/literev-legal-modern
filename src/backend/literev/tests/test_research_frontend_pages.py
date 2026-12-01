from __future__ import annotations

import json
import tempfile

from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, resolve, reverse

from literev.views_public import (
    AuthenticatedFrontendView,
    authenticated_frontend_app,
    research_api_urls,
)


def _raise_no_reverse_match() -> str:
    """Stand in for ``reverse`` of a route that is not registered."""
    raise NoReverseMatch("api-statute-article")


class ResearchFrontendRouteTests(TestCase):
    """Page routes of the research assistant are served by the React shell."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create a temporary frontend manifest for route tests."""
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
        """Clean up the temporary manifest."""
        cls._temp_dir.cleanup()
        super().tearDownClass()

    def setUp(self) -> None:
        """Create a user who can open the authenticated pages."""
        self.user = get_user_model().objects.create_user(
            username="research-page-user",
            email="research-page@example.com",
            password="secure-password",
        )
        self.routes = [
            reverse("research"),
            reverse("research-detail-page", args=[12]),
            reverse(
                "decision-page",
                args=["bundesgericht", "CH_BGer_006_6B-1234-2020_2021-03-01"],
            ),
            # Record keys may contain slashes (``<path:record_key>``).
            reverse("decision-page", args=["echr", "001-12345/fr"]),
        ]

    def test_research_routes_use_the_authenticated_frontend_view(
        self,
    ) -> None:
        """Every research page resolves to the shared React entry view."""
        for route in self.routes:
            match = resolve(route)
            self.assertIs(match.func, authenticated_frontend_app)
            self.assertIs(match.func.view_class, AuthenticatedFrontendView)

    def test_research_route_paths(self) -> None:
        """Paths follow the slash-terminated convention of the other pages."""
        self.assertEqual(
            self.routes,
            [
                "/research/",
                "/research/12/",
                "/decision/bundesgericht/CH_BGer_006_6B-1234-2020_2021-03-01/",
                "/decision/echr/001-12345/fr/",
            ],
        )

    def test_research_routes_redirect_guests_to_login(self) -> None:
        """Guests are sent to login and come back to the same deep link."""
        for route in self.routes:
            response = self.client.get(route)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/accounts/login/", response["Location"])
            self.assertIn(f"next={route}", response["Location"])

    def test_research_routes_render_the_frontend_shell_on_reload(
        self,
    ) -> None:
        """A reload on any research deep link serves the React shell."""
        self.client.force_login(self.user)

        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            for route in self.routes:
                response = self.client.get(route)
                self.assertEqual(response.status_code, 200, route)
                self.assertTemplateUsed(response, "generic.html")
                self.assertContains(response, 'id="root"')
                self.assertContains(response, "/static/js/main.test.js")
                sources = response.context["context"]["search"]["sources"]
                self.assertTrue(all("level" in source for source in sources))

    def test_bootstrap_context_carries_the_research_api_urls(self) -> None:
        """The SPA gets the research API bases from Django, not defaults."""
        self.client.force_login(self.user)

        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get(reverse("research"))

        api = response.context["context"]["api"]
        self.assertEqual(api["researchBase"], "/api/project/research/")
        self.assertEqual(api["decisionsBase"], "/api/project/decisions/")
        # The statutes route arrives with the statutes piece; until then the
        # key is omitted and the frontend default applies.
        if "statutesBase" in api:
            self.assertEqual(api["statutesBase"], "/api/project/statutes/")

    def test_research_api_urls_omit_an_unrouted_statutes_endpoint(
        self,
    ) -> None:
        """A missing statutes route never breaks the page shell."""
        with patch(
            "literev.views_public.reverse",
            side_effect=lambda name, *args, **kwargs: (
                _raise_no_reverse_match()
                if name == "api-statute-article"
                else reverse(name, *args, **kwargs)
            ),
        ):
            urls = research_api_urls()

        self.assertEqual(
            urls,
            {
                "researchBase": "/api/project/research/",
                "decisionsBase": "/api/project/decisions/",
            },
        )

    def test_detail_routes_without_trailing_slash_redirect(self) -> None:
        """Links typed without the trailing slash still land on the page."""
        self.client.force_login(self.user)

        response = self.client.get("/research/12")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "/research/12/")

        response = self.client.get("/decision/atf/147-IV-73")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "/decision/atf/147-IV-73/")

    def test_research_is_the_landing_page_after_login(self) -> None:
        """Login and the home page both land a signed-in lawyer on research."""
        self.assertEqual(settings.LOGIN_REDIRECT_URL, reverse("research"))

        self.client.force_login(self.user)
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("research"))
