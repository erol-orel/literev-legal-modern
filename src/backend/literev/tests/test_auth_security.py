"""Sign-in hardening: second factor, sessions, admin and API login.

Two-factor authentication (allauth MFA, TOTP and recovery codes) is optional
per user; its sign-in and set-up flows through allauth's headless API are
tested in ``test_auth_pages.py``.
"""

from __future__ import annotations

import base64
import os
import time

from typing import Any

from allauth.mfa.totp.internal.auth import (
    format_hotp_value,
    generate_totp_secret,
    hotp_value,
    validate_totp_code,
)
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.translation import get_language
from rest_framework.test import APIClient, APITestCase

PASSWORD = "correct-horse-battery-9"


class MfaSettingsTests(TestCase):
    def test_only_totp_and_recovery_codes_are_offered(self) -> None:
        self.assertEqual(
            sorted(settings.MFA_SUPPORTED_TYPES), ["recovery_codes", "totp"]
        )

    def test_a_code_typed_across_the_change_is_accepted(self) -> None:
        secret = generate_totp_secret()
        now = int(time.time()) // 30
        for counter, valid in ((now, True), (now - 1, True), (now - 4, False)):
            code = format_hotp_value(hotp_value(secret, counter))
            self.assertIs(validate_totp_code(secret, code), valid)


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


class SignInLimitTests(TestCase):
    """Failed sign-ins are counted per visitor behind the reverse proxy."""

    PROXY = "172.18.0.2"

    def setUp(self) -> None:
        cache.clear()
        self.addCleanup(cache.clear)
        User.objects.create_user(username="lawyer", password=PASSWORD)

    def _sign_in(self, username: str, password: str, forwarded: str) -> int:
        return (
            self.client_class()
            .post(
                reverse("headless:browser:account:login"),
                {"username": username, "password": password},
                content_type="application/json",
                HTTP_X_FORWARDED_FOR=forwarded,
                REMOTE_ADDR=self.PROXY,
            )
            .status_code
        )

    @override_settings(ALLAUTH_TRUSTED_PROXY_COUNT=1)
    def test_one_visitors_failures_do_not_refuse_the_others(self) -> None:
        for number in range(11):
            self._sign_in(f"nobody{number}", "wrong", "203.0.113.9")
        self.assertEqual(self._sign_in("lawyer", PASSWORD, "203.0.113.9"), 400)
        self.assertEqual(
            self._sign_in("lawyer", PASSWORD, "198.51.100.7"), 200
        )

    @override_settings(ALLAUTH_TRUSTED_PROXY_COUNT=1)
    def test_a_made_up_address_does_not_escape_the_limit(self) -> None:
        # A proxy that appends (nginx) puts the real address last; Caddy
        # drops what the visitor sent.
        for number in range(11):
            self._sign_in(
                f"nobody{number}", "wrong", f"10.0.0.{number}, 203.0.113.9"
            )
        self.assertEqual(
            self._sign_in("lawyer", PASSWORD, "10.0.0.99, 203.0.113.9"), 400
        )


class AccountLanguageTests(TestCase):
    """The account API answers, and writes, in the interface's language."""

    API = "/_allauth/browser/v1/auth/"

    def _post(self, path: str, body: dict, language: str | None) -> Any:
        cache.clear()  # the sign-in limits count every test's attempts
        headers = {"Accept-Language": language} if language else {}
        return self.client.post(
            self.API + path,
            body,
            content_type="application/json",
            headers=headers,
        )

    def test_a_refused_sign_in_is_told_in_the_interface_language(self) -> None:
        body = {"username": "nobody", "password": "wrong-pass-1"}
        told = {
            language: self._post("login", body, language).json()["errors"][0][
                "message"
            ]
            for language in ("fr", "de", "it", "en")
        }
        self.assertEqual(len(set(told.values())), 4, told)
        self.assertIn("password", told["en"])
        # The browser's own header, and none at all.
        for header, language in (("de-CH,de;q=0.9", "de"), (None, "fr")):
            message = self._post("login", body, header).json()["errors"][0]
            self.assertEqual(message["message"], told[language])

    def test_the_reset_mail_is_in_the_interface_language(self) -> None:
        User.objects.create_user(
            "lawyer", email="lawyer@example.test", password="Old-pass-1234"
        )
        seen = set()
        for language in ("fr", "de", "it", "en"):
            mail.outbox.clear()
            self._post(
                "password/request", {"email": "lawyer@example.test"}, language
            )
            [message] = mail.outbox
            self.assertIn("/accounts/password/reset/key/", message.body)
            seen.add(message.body.split("http")[0])
        self.assertEqual(len(seen), 4)

    def test_other_pages_keep_the_server_language(self) -> None:
        self.client.get("/accounts/login/", headers={"Accept-Language": "de"})
        self.assertEqual(get_language(), settings.LANGUAGE_CODE)
