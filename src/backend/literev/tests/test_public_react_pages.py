from __future__ import annotations

import json
import re
import tempfile

from pathlib import Path

from django.contrib import messages
from django.contrib.messages.storage.base import BaseStorage, Message
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import resolve, reverse

from config import __version__
from literev.views_public import (
    HomeFrontendView,
    build_frontend_context,
    home_frontend_app,
)


class ListMessageStorage(BaseStorage):
    """In-memory message storage for RequestFactory-only tests."""

    def _get(
        self, *args: object, **kwargs: object
    ) -> tuple[list[Message], bool]:
        """Return no loaded messages.

        Returns
        -------
        tuple[list, bool]
            Empty loaded message list and all-retrieved flag.
        """
        return [], True

    def _store(
        self,
        messages: list[Message],
        response: object,
        *args: object,
        **kwargs: object,
    ) -> list[Message]:
        """Store no messages because tests only inspect immediate iteration.

        Parameters
        ----------
        messages
            Messages that would be persisted.
        response
            Response object, unused.

        Returns
        -------
        list
            Empty unstored message list.
        """
        return []


class PublicReactPageRouteTests(SimpleTestCase):
    def test_only_the_react_shell_template_remains(self) -> None:
        """Every page is a React page: Django renders only the shell.

        The account pages (sign-in, sign-up, password reset, two-factor)
        are React pages too, on allauth's headless API.
        """
        templates = Path(__file__).resolve().parents[1] / "templates"
        template_names = sorted(
            str(path.relative_to(templates))
            for path in templates.rglob("*.html")
        )

        self.assertEqual(template_names, ["generic.html", "head.html"])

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

    def test_former_marketing_pages_are_gone(self) -> None:
        """The team, product, company and blog pages no longer exist."""
        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            for path in ["/team/", "/product/", "/company/", "/blog/"]:
                self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_the_legal_pages_are_public_and_name_the_seller(self) -> None:
        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path,
            LEGAL_NAME="Exemple Droit",
        ):
            for name in ("terms-page", "privacy-page"):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.context["context"]["legal"]["name"],
                    "Exemple Droit",
                )

    def test_home_route_uses_authenticated_redirect_entry_view(self) -> None:
        """The home route should redirect authenticated users to the dossiers."""
        match = resolve(reverse("home"))

        self.assertIs(match.func, home_frontend_app)
        self.assertIs(match.func.view_class, HomeFrontendView)

    def test_home_route_renders_generic_frontend_template(self) -> None:
        """The home route should render the generic React entry template."""
        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "generic.html")
        self.assertNotIn("urls", response.context["context"])
        self.assertEqual(
            response.context["context"]["api"]["authBase"],
            "/_allauth/browser/v1/",
        )
        self.assertEqual(
            response.context["context"]["appVersion"], __version__
        )
        self.assertContains(response, 'id="root"')
        self.assertContains(response, 'id="context-data"')
        self.assertContains(response, "/static/css/main.test.css")
        self.assertContains(response, "/static/js/main.test.js")

    def test_frontend_entry_is_loaded_as_an_es_module(self) -> None:
        """Vite builds an ES module whose entry exports what the lazy route
        chunks import; a classic ``<script>`` stops at the first ``export``
        and leaves every React page blank."""
        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get(reverse("home"))

        self.assertRegex(
            response.content.decode(),
            r'<script type="module"\s+src="/static/js/main\.test\.js">',
        )

    def test_authenticated_home_route_redirects_to_the_dossiers(self) -> None:
        """Authenticated direct visits to home should land on the dossiers."""
        request = RequestFactory().get(reverse("home"))
        request.user = type("User", (), {"is_authenticated": True})()
        response = home_frontend_app(request)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("dossiers-page"))

    def test_frontend_context_consumes_django_messages(self) -> None:
        """React-owned pages should consume Django messages exactly once."""
        request = RequestFactory().get(reverse("home"))
        request.session = {}
        request._messages = ListMessageStorage(request)
        request.user = type(
            "User",
            (),
            {"email": "", "is_authenticated": False},
        )()
        messages.success(request, "Successfully signed out.")

        storage = request._messages
        context = build_frontend_context(request)

        self.assertEqual(
            context["messages"],
            [{"level": "success", "text": "Successfully signed out."}],
        )
        self.assertTrue(storage.used)

    def test_missing_bundle_shows_build_warning(self) -> None:
        """The generic template should expose a missing bundle warning."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            missing_manifest_path = Path(tmp_dir) / "asset-manifest.json"
            with override_settings(
                FRONTEND_ASSET_MANIFEST_PATH=missing_manifest_path
            ):
                response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "generic.html")
        self.assertFalse(response.context["frontend_bundle_available"])
        self.assertContains(response, "makim reactjs.build")
        # The notice carries its own style: there is no stylesheet to load.
        self.assertContains(response, 'role="alert"')
        self.assertNotContains(response, 'rel="stylesheet"')

    def test_react_shell_loads_only_the_frontend_stylesheet(self) -> None:
        """Only the Vite stylesheet styles the SPA.

        The legacy Bootstrap and Font Awesome sheets are gone; Bootstrap's
        `!important` utilities (`.px-3`, `.bg-primary`, …) shared their names
        with Tailwind's and won over them.
        """
        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "/static/css/main.test.css")
        for legacy_sheet in [
            "/static/css/bootstrap.min.css",
            "/static/css/main.css",
            "/static/css/fontawesome.min.css",
            "/static/css/brands.min.css",
            "/static/css/solid.min.css",
        ]:
            self.assertNotContains(response, legacy_sheet)

    def test_react_shell_head(self) -> None:
        """Language, favicon and the theme picked before the first paint."""
        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get(reverse("home"))

        html = response.content.decode()
        head = html.split("</head>")[0]
        self.assertIn('<html lang="en">', html)
        self.assertIn("/static/favicon.svg", head)
        self.assertIn('<script src="/static/theme-init.js"></script>', head)
        self.assertNotIn("X-UA-Compatible", head)

    def test_react_shell_has_no_inline_script(self) -> None:
        """Every executable script is a same-origin file (the CSP allows no
        inline script); only the JSON bootstrap context is inline."""
        with override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=self.manifest_path
        ):
            response = self.client.get(reverse("home"))

        html = response.content.decode()
        for tag in re.findall(r"<script\b[^>]*>", html):
            self.assertTrue(
                "src=" in tag or 'type="application/json"' in tag, tag
            )
