"""Sign-in hardening: two-factor authentication, sessions, admin and API login.

Two-factor authentication (allauth MFA, TOTP and recovery codes) is optional
per user: a user without an authenticator signs in with a password, a user
with one is asked for a code before the session is authenticated.
"""

from __future__ import annotations

import base64
import os

from allauth.mfa.totp.internal.auth import (
    TOTP,
    format_hotp_value,
    generate_totp_secret,
    hotp_value,
    yield_hotp_counters_from_time,
)
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

PASSWORD = "correct-horse-battery-9"


def _current_code(secret: str) -> str:
    counters = list(yield_hotp_counters_from_time())
    return format_hotp_value(hotp_value(secret, counters[len(counters) // 2]))


class MfaUrlTests(TestCase):
    def test_mfa_urls_resolve(self) -> None:
        for name, path in {
            "mfa_index": "/accounts/2fa/",
            "mfa_authenticate": "/accounts/2fa/authenticate/",
            "mfa_activate_totp": "/accounts/2fa/totp/activate/",
            "mfa_deactivate_totp": "/accounts/2fa/totp/deactivate/",
            "mfa_view_recovery_codes": "/accounts/2fa/recovery-codes/",
            "mfa_generate_recovery_codes": (
                "/accounts/2fa/recovery-codes/generate/"
            ),
        }.items():
            with self.subTest(name=name):
                self.assertEqual(reverse(name), path)

    def test_only_totp_and_recovery_codes_are_offered(self) -> None:
        self.assertEqual(
            sorted(settings.MFA_SUPPORTED_TYPES), ["recovery_codes", "totp"]
        )


class LoginTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(
            username="lawyer", email="lawyer@example.com", password=PASSWORD
        )

    def _sign_in(self) -> str:
        response = self.client.post(
            reverse("account_login"),
            {"login": "lawyer", "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 302)
        return str(response["Location"])

    def test_password_login_without_mfa_lands_on_research(self) -> None:
        self.assertEqual(self._sign_in(), "/research/")
        self.assertEqual(
            self.client.session["_auth_user_id"], str(self.user.pk)
        )

    def test_wrong_password_does_not_sign_in(self) -> None:
        response = self.client.post(
            reverse("account_login"), {"login": "lawyer", "password": "nope"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_with_totp_asks_for_a_code_first(self) -> None:
        secret = generate_totp_secret()
        TOTP.activate(self.user, secret)

        self.assertEqual(self._sign_in(), reverse("mfa_authenticate"))
        self.assertNotIn("_auth_user_id", self.client.session)

        wrong = self.client.post(
            reverse("mfa_authenticate"), {"code": "000000"}
        )
        self.assertEqual(wrong.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        response = self.client.post(
            reverse("mfa_authenticate"), {"code": _current_code(secret)}
        )
        self.assertRedirects(
            response, "/research/", fetch_redirect_response=False
        )
        self.assertEqual(
            self.client.session["_auth_user_id"], str(self.user.pk)
        )

    def test_signed_in_user_reaches_the_two_factor_page(self) -> None:
        self.client.force_login(self.user)

        response = self.client.get(reverse("mfa_index"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "allauth/layouts/base.html")
        self.assertContains(response, reverse("mfa_activate_totp"))
        self.assertContains(response, 'href="/research/"')

    def test_two_factor_page_needs_sign_in(self) -> None:
        response = self.client.get(reverse("mfa_index"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response["Location"])


class SessionSettingsTests(TestCase):
    def test_sessions_last_a_working_day_by_default(self) -> None:
        if "SESSION_COOKIE_AGE" in os.environ:
            self.skipTest("SESSION_COOKIE_AGE is set in the environment.")
        self.assertEqual(settings.SESSION_COOKIE_AGE, 8 * 60 * 60)
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)


class AdminLoginTests(TestCase):
    def test_admin_login_goes_through_the_account_login(self) -> None:
        response = self.client.get(reverse("admin:login"))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response["Location"].startswith(reverse("account_login"))
        )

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
