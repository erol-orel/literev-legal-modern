from __future__ import annotations

import json
import logging
import tempfile

from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import resolve, reverse

from literev.views_public import (
    AuthenticatedFrontendView,
    authenticated_frontend_app,
)


class ResearchFrontendRouteTests(TestCase):
    """Page routes of the dossiers are served by the React shell."""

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
            reverse("dossiers-page"),
            reverse("new-dossier-page"),
            reverse("dossier-page", args=[12]),
            reverse(
                "decision-page",
                args=["bundesgericht", "CH_BGer_006_6B-1234-2020_2021-03-01"],
            ),
            # Record keys may contain slashes (``<path:record_key>``).
            reverse("decision-page", args=["echr", "001-12345/fr"]),
            reverse("statute-page", args=["CPP", "429"]),
            # A Geneva act's abbreviation holds a slash (``<path:act>``).
            reverse("statute-page", args=["LPA/GE", "4"]),
            reverse("coverage-page"),
        ]

    def test_dossier_routes_use_the_authenticated_frontend_view(
        self,
    ) -> None:
        """Every research page resolves to the shared React entry view."""
        for route in self.routes:
            match = resolve(route)
            self.assertIs(match.func, authenticated_frontend_app)
            self.assertIs(match.func.view_class, AuthenticatedFrontendView)

    def test_dossier_route_paths(self) -> None:
        """Paths follow the slash-terminated convention of the other pages."""
        self.assertEqual(
            self.routes,
            [
                "/dossiers/",
                "/dossiers/new/",
                "/dossiers/12/",
                "/decision/bundesgericht/CH_BGer_006_6B-1234-2020_2021-03-01/",
                "/decision/echr/001-12345/fr/",
                "/statute/CPP/429/",
                "/statute/LPA/GE/4/",
                "/coverage/",
            ],
        )

    def test_dossier_routes_redirect_guests_to_login(self) -> None:
        """Guests are sent to login and come back to the same deep link."""
        for route in self.routes:
            response = self.client.get(route)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/accounts/login/", response["Location"])
            self.assertIn(f"next={route}", response["Location"])

    def test_dossier_routes_render_the_frontend_shell_on_reload(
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
            response = self.client.get(reverse("dossiers-page"))

        api = response.context["context"]["api"]
        self.assertEqual(api["researchBase"], "/api/project/research/")
        self.assertEqual(api["decisionsBase"], "/api/project/decisions/")
        self.assertEqual(api["statutesBase"], "/api/project/statutes/")

    def test_statute_page_takes_the_last_part_as_the_article(self) -> None:
        """An act with a slash, or encoded, still names the right article."""
        match = resolve("/statute/LPA/GE/4/")
        self.assertEqual(match.url_name, "statute-page")
        self.assertEqual(match.kwargs, {"act": "LPA/GE", "article": "4"})

        self.client.force_login(self.user)
        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get("/statute/E%205%2010/4A/?lang=fr")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "generic.html")

    def test_detail_routes_without_trailing_slash_redirect(self) -> None:
        """Links typed without the trailing slash still land on the page."""
        self.client.force_login(self.user)

        response = self.client.get("/dossiers/12")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "/dossiers/12/")

        response = self.client.get("/decision/atf/147-IV-73")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], "/decision/atf/147-IV-73/")

    def test_dossiers_are_the_landing_page_after_login(self) -> None:
        """Login and the home page both land a signed-in lawyer on dossiers."""
        self.assertEqual(settings.LOGIN_REDIRECT_URL, reverse("dossiers-page"))

        self.client.force_login(self.user)
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("dossiers-page"))

    def test_pages_of_before_the_dossiers_redirect(self) -> None:
        """Bookmarks and e-mailed links to the old pages still open."""
        cases = [
            ("/research/", "/dossiers/"),
            ("/research/12/", "/dossiers/12/"),
            ("/research/12/?tab=sources", "/dossiers/12/?tab=sources"),
            ("/running/", "/dossiers/"),
            ("/projects/", "/dossiers/"),
            # A question to start opens the new dossier page, pre-filled.
            (
                "/research/?q=D%C3%A9lai+de+recours",
                "/dossiers/new/?q=D%C3%A9lai+de+recours",
            ),
        ]
        for signed_in in (False, True):
            if signed_in:
                self.client.force_login(self.user)
            for old, new in cases:
                with self.subTest(old=old, signed_in=signed_in):
                    response = self.client.get(old)
                    self.assertEqual(response.status_code, 302)
                    self.assertEqual(response["Location"], new)

    def test_old_research_link_without_slash_ends_on_the_dossier(self) -> None:
        """``/research/12`` gains its slash, then goes to the dossier."""
        self.client.force_login(self.user)
        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get("/research/12", follow=True)
        self.assertEqual(
            response.redirect_chain,
            [("/research/12/", 301), ("/dossiers/12/", 302)],
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "generic.html")

    def test_question_in_a_page_url_is_not_logged(self) -> None:
        """Page URLs can carry the question; no app log line records them.

        The composer is prefilled from ``/dossiers/new/?q=…`` (edit,
        follow-up) and, when the session ran out, the login page brings the
        lawyer back there through ``next=``; ``/research/?q=…`` of older
        links redirects there.
        """
        question = urlencode(
            {"q": "Ma cliente QX7 a fait 4,5 mois de détention"}
        )
        records: list[logging.LogRecord] = []
        handler = logging.Handler(level=logging.DEBUG)
        handler.emit = records.append  # type: ignore[method-assign]
        root = logging.getLogger()
        level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        try:
            login = self.client.get(
                "/accounts/login/?"
                + urlencode(
                    {"next": f"{reverse('new-dossier-page')}?{question}"}
                )
            )
            self.client.force_login(self.user)
            with override_settings(
                FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
            ):
                page = self.client.get(f"/research/?{question}", follow=True)
        finally:
            root.removeHandler(handler)
            root.setLevel(level)

        self.assertEqual(login.status_code, 200)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(
            page.redirect_chain, [(f"/dossiers/new/?{question}", 302)]
        )
        logged = "\n".join(record.getMessage() for record in records)
        self.assertNotIn("QX7", logged)
