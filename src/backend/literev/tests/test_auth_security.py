"""Sign-in hardening: second factor, sessions, admin and API login.

Two-factor authentication (allauth MFA, TOTP and recovery codes) is optional
per user; its sign-in and set-up flows through allauth's headless API are
tested in ``test_auth_pages.py``.
"""

from __future__ import annotations

import base64
import os

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

PASSWORD = "correct-horse-battery-9"


class MfaSettingsTests(TestCase):
    def test_only_totp_and_recovery_codes_are_offered(self) -> None:
        self.assertEqual(
            sorted(settings.MFA_SUPPORTED_TYPES), ["recovery_codes", "totp"]
        )


class SessionSettingsTests(TestCase):
    def test_sessions_last_a_working_day_by_default(self) -> None:
        if "SESSION_COOKIE_AGE" in os.environ:
            self.skipTest("SESSION_COOKIE_AGE is set in the environment.")
        self.assertEqual(settings.SESSION_COOKIE_AGE, 8 * 60 * 60)
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)

    def test_sessions_end_when_the_browser_closes(self) -> None:
        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)


class AdminLoginTests(TestCase):
    def test_admin_login_goes_through_the_account_login(self) -> None:
        response = self.client.get(reverse("admin:index"), follow=True)
        self.assertEqual(
            response.redirect_chain[-1],
            ("/accounts/login/?next=%2Fadmin%2F", 302),
        )
        self.assertTemplateUsed(response, "generic.html")

    def test_password_post_to_admin_login_does_not_sign_in(self) -> None:
        User.objects.create_superuser(
            username="admin", email="admin@example.com", password=PASSWORD
        )
        self.client.post(
            reverse("admin:login"),
            {"username": "admin", "password": PASSWORD},
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_signed_in_non_staff_are_sent_home(self) -> None:
        user = User.objects.create_user(
            username="lawyer", email="lawyer@example.com", password=PASSWORD
        )
        self.client.force_login(user)

        for url in (reverse("admin:login"), reverse("admin:index")):
            response = self.client.get(url, follow=True)
            self.assertEqual(
                response.redirect_chain[-1],
                (settings.LOGIN_REDIRECT_URL, 302),
            )

    def test_signed_in_staff_reach_the_admin(self) -> None:
        admin = User.objects.create_superuser(
            username="admin", email="admin@example.com", password=PASSWORD
        )
        self.client.force_login(admin)

        self.assertEqual(
            self.client.get(reverse("admin:index")).status_code, 200
        )
        response = self.client.get(reverse("admin:login"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("admin:index"))


class ApiAuthenticationTests(APITestCase):
    def test_http_basic_credentials_are_not_accepted(self) -> None:
        """Basic auth would skip the second factor; only sessions count."""
        User.objects.create_user(username="lawyer", password=PASSWORD)
        token = base64.b64encode(f"lawyer:{PASSWORD}".encode()).decode()
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Basic {token}")

        response = client.get(reverse("api-research"))

        self.assertIn(response.status_code, {401, 403})
