"""Account pages (allauth): the app's look, sign-in, two-factor.

The pages are server-rendered by the allauth templates under
``literev/templates/allauth`` and ``literev/templates/account``, styled by
the Vite stylesheet (Tailwind) of the React app.
"""

from __future__ import annotations

import json
import tempfile

from pathlib import Path

from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import TOTP, generate_totp_secret
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

PASSWORD = "correct-horse-battery-9"


class AccountPageTestCase(TestCase):
    """Serve the account pages with a stand-in frontend manifest."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._temp_dir = tempfile.TemporaryDirectory()
        manifest_path = Path(cls._temp_dir.name) / "asset-manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "files": {
                        "main.css": "/static/css/main.test.css",
                        "main.js": "/static/js/main.test.js",
                    }
                }
            )
        )
        cls._manifest = override_settings(
            FRONTEND_ASSET_MANIFEST_PATH=manifest_path
        )
        cls._manifest.enable()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._manifest.disable()
        cls._temp_dir.cleanup()
        super().tearDownClass()

    def make_user(self) -> User:
        return User.objects.create_user(
            username="lawyer", email="lawyer@example.com", password=PASSWORD
        )


class SignInPageTests(AccountPageTestCase):
    def test_uses_the_app_stylesheet_and_no_legacy_assets(self) -> None:
        response = self.client.get(reverse("account_login"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "allauth/layouts/entrance.html")
        html = response.content.decode()
        self.assertIn('<html lang="en">', html)
        self.assertIn('href="/static/css/main.test.css"', html)
        self.assertIn('rel="icon"', html)
        self.assertIn("/static/favicon.svg", html)
        for legacy in [
            "bootstrap",
            "/static/css/main.css",
            "fontawesome",
            "classList.add",
        ]:
            self.assertNotIn(legacy, html)

    def test_title_heading_and_visible_labels(self) -> None:
        response = self.client.get(reverse("account_login"))

        html = " ".join(response.content.decode().split())
        self.assertIn("<title> Sign in · LiteRev Legal</title>", html)
        self.assertIn("Sign in to LiteRev Legal", html)
        self.assertRegex(
            html, r'<label for="id_login"[^>]*> Email or username </label>'
        )
        self.assertRegex(html, r'<label for="id_password"[^>]*> Password')
        self.assertRegex(html, r'<label for="id_remember"[^>]*> Remember me')
        # Labels are shown, so the inputs carry no placeholder.
        self.assertNotIn("placeholder=", html)
        self.assertIn("Forgot your password?", html)
        self.assertIn(reverse("account_reset_password"), html)

    def test_theme_follows_the_saved_choice_then_the_system(self) -> None:
        html = self.client.get(reverse("account_login")).content.decode()

        head = html.split("</head>")[0]
        self.assertIn('localStorage.getItem("literev-theme")', head)
        self.assertIn("prefers-color-scheme: dark", head)

    def test_wrong_password_is_announced(self) -> None:
        self.make_user()

        response = self.client.post(
            reverse("account_login"), {"login": "lawyer", "password": "nope"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'role="alert"')
        self.assertContains(response, "not correct")


class PasswordResetPageTests(AccountPageTestCase):
    def test_reset_request_and_confirmation(self) -> None:
        response = self.client.get(reverse("account_reset_password"))
        self.assertContains(response, "Reset your password")
        self.assertContains(response, "Send reset link")

        response = self.client.post(
            reverse("account_reset_password"),
            {"email": "nobody@example.com"},
            follow=True,
        )
        self.assertTemplateUsed(response, "account/password_reset_done.html")
        self.assertContains(response, "Check your email")

    def test_invalid_reset_link(self) -> None:
        response = self.client.get(
            reverse(
                "account_reset_password_from_key",
                kwargs={"uidb36": "0", "key": "bad-key"},
            )
        )

        self.assertContains(response, "This link has expired")
        self.assertContains(response, "Send a new link")


class SignOutPageTests(AccountPageTestCase):
    def test_sign_out_is_a_post_form(self) -> None:
        self.client.force_login(self.make_user())

        response = self.client.get(reverse("account_logout"))

        self.assertEqual(response.status_code, 200)
        self.assertRegex(
            response.content.decode(),
            r'<form method="post"\s+action="{}"'.format(
                reverse("account_logout")
            ),
        )
        self.assertContains(response, "Sign out")
        self.assertIn("_auth_user_id", self.client.session)

        self.client.post(reverse("account_logout"))
        self.assertNotIn("_auth_user_id", self.client.session)


class TwoFactorPageTests(AccountPageTestCase):
    def test_settings_page_has_account_tabs_and_a_sign_out_button(
        self,
    ) -> None:
        self.client.force_login(self.make_user())

        response = self.client.get(reverse("mfa_index"))

        self.assertTemplateUsed(response, "allauth/layouts/manage.html")
        html = " ".join(response.content.decode().split())
        self.assertRegex(
            html,
            r'<a href="{}" aria-current="page"'.format(reverse("mfa_index")),
        )
        self.assertIn(
            f'<form method="post" action="{reverse("account_logout")}"', html
        )
        self.assertIn("Authenticator App", html)
        self.assertIn(reverse("mfa_activate_totp"), html)

    def _confirm_access(self, user: User) -> None:
        """Sign in and confirm the password, as the setup pages require."""
        self.client.force_login(user)
        response = self.client.get(reverse("account_reauthenticate"))
        self.assertTemplateUsed(response, "allauth/layouts/entrance.html")
        self.assertRegex(
            " ".join(response.content.decode().split()),
            r'<label for="id_password"[^>]*> Password </label>',
        )
        self.client.post(
            reverse("account_reauthenticate"), {"password": PASSWORD}
        )

    def test_authenticator_setup_shows_the_qr_code_and_secret(self) -> None:
        self._confirm_access(self.make_user())

        response = self.client.get(reverse("mfa_activate_totp"))

        self.assertEqual(response.status_code, 200)
        html = " ".join(response.content.decode().split())
        self.assertIn('src="data:image/svg+xml', html)
        # The secret can be selected and copied.
        self.assertRegex(html, r'id="authenticator_secret"[^>]* readonly')
        self.assertRegex(
            html, r'<label for="id_code"[^>]*> Authenticator code </label>'
        )

    def test_recovery_codes_page(self) -> None:
        user = self.make_user()
        TOTP.activate(user, generate_totp_secret())
        RecoveryCodes.activate(user)
        self._confirm_access(user)

        response = self.client.get(reverse("mfa_view_recovery_codes"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="recovery_codes"')
        self.assertContains(response, "Download codes")

    def test_code_page_after_the_password(self) -> None:
        user = self.make_user()
        TOTP.activate(user, generate_totp_secret())
        self.client.post(
            reverse("account_login"), {"login": "lawyer", "password": PASSWORD}
        )

        response = self.client.get(reverse("mfa_authenticate"))

        html = " ".join(response.content.decode().split())
        self.assertTemplateUsed(response, "allauth/layouts/entrance.html")
        self.assertIn(
            "<title> Two-factor authentication · LiteRev Legal</title>", html
        )
        self.assertRegex(
            html, r'<label for="id_code"[^>]*> Authentication code </label>'
        )
        self.assertIn('form="logout-from-stage"', html)
