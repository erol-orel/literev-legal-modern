"""Account pages: React pages on django-allauth's headless API.

Django serves the React shell at the account paths (``literev/urls.py``)
and allauth answers the pages' requests at ``/_allauth/browser/v1/``, on the
session cookie and the CSRF token of the shell, like the rest of the API.
These tests follow the requests a browser sends.
"""

from __future__ import annotations

import json
import re
import tempfile

from pathlib import Path
from urllib.parse import unquote

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import (
    TOTP,
    format_hotp_value,
    generate_totp_secret,
    hotp_value,
    yield_hotp_counters_from_time,
)
from django.contrib.auth.models import User
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import NoReverseMatch, reverse

PASSWORD = "correct-horse-battery-9"
SIGNUP_CODE = "test-signup-code"
API = "/_allauth/browser/v1/"

SIGNED_OUT_PAGES = [
    "/accounts/login/",
    "/accounts/signup/",
    "/accounts/password/reset/",
    "/accounts/password/reset/key/6-dj98lw-6b454807ed67bde0f30f339e7f36cc25/",
    "/accounts/confirm-email/Ng:1xaofj:gHSxJ84Dzj/",
]


def csrf_token(client: Client, page: str = "/accounts/login/") -> str:
    """Load a page of the app and read the CSRF token its shell carries."""
    html = client.get(page).content.decode()
    match = re.search(r'<meta name="csrf-token"\s+content="([^"]+)"', html)
    assert match, "the React shell has no CSRF token"
    return match.group(1)


class BrowserTestCase(TestCase):
    """A browser: CSRF enforced, the token taken from the React shell."""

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

    def setUp(self) -> None:
        self.browser = Client(enforce_csrf_checks=True)
        self.token = ""

    def open(self, page: str) -> None:
        """Open a page of the app, as the browser does before its requests."""
        self.token = csrf_token(self.browser, page)

    def call(
        self, method: str, path: str, body: dict[str, object] | None = None
    ) -> tuple[int, dict[str, object]]:
        """Send an allauth API request as the React pages do."""
        response = self.browser.generic(
            method,
            API + path,
            data=json.dumps(body) if body is not None else "",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=self.token,
        )
        return response.status_code, response.json()

    def make_user(self, *, verified: bool = True) -> User:
        user = User.objects.create_user(
            username="lawyer", email="lawyer@example.com", password=PASSWORD
        )
        EmailAddress.objects.create(
            user=user, email=user.email, verified=verified, primary=True
        )
        return user

    def signed_in_user_id(self) -> str | None:
        return self.browser.session.get("_auth_user_id")


class AccountPageRouteTests(BrowserTestCase):
    def test_signed_out_pages_serve_the_react_shell_to_everyone(self) -> None:
        for page in SIGNED_OUT_PAGES:
            with self.subTest(page=page):
                response = self.browser.get(page)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, "generic.html")
                self.assertContains(response, "/static/js/main.test.js")

    def test_account_page_needs_sign_in(self) -> None:
        response = self.browser.get("/accounts/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"], "/accounts/login/?next=/accounts/"
        )

        self.browser.force_login(self.make_user())
        response = self.browser.get("/accounts/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "generic.html")

    def test_allauth_server_rendered_pages_are_gone(self) -> None:
        for name in ("account_login", "account_logout", "mfa_index"):
            with self.subTest(name=name):
                with self.assertRaises(NoReverseMatch):
                    reverse(name)
        for page in (
            "/accounts/logout/",
            "/accounts/2fa/",
            "/accounts/email/",
        ):
            with self.subTest(page=page):
                self.assertEqual(self.browser.get(page).status_code, 404)

    @override_settings(SIGNUP_SECRET_CODE="")
    def test_context_says_sign_up_is_closed(self) -> None:
        response = self.browser.get("/accounts/signup/")
        context = response.context["context"]
        self.assertEqual(
            context["auth"], {"signupOpen": False, "signupCodeRequired": True}
        )
        self.assertEqual(context["api"]["authBase"], API)
        self.assertNotIn("urls", context)

    @override_settings(SIGNUP_SECRET_CODE=SIGNUP_CODE)
    def test_context_says_sign_up_is_open(self) -> None:
        response = self.browser.get("/accounts/signup/")
        self.assertEqual(
            response.context["context"]["auth"],
            {"signupOpen": True, "signupCodeRequired": True},
        )


class HeadlessSignInTests(BrowserTestCase):
    def test_requests_without_the_csrf_token_are_refused(self) -> None:
        self.make_user()
        self.open("/accounts/login/")
        response = self.browser.post(
            API + "auth/login",
            data=json.dumps({"username": "lawyer", "password": PASSWORD}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.signed_in_user_id())

    def test_sign_in_with_username_or_email_then_sign_out(self) -> None:
        user = self.make_user()
        for body in (
            {"username": "lawyer", "password": PASSWORD},
            {"email": "lawyer@example.com", "password": PASSWORD},
        ):
            with self.subTest(body=list(body)):
                self.open("/accounts/login/")
                status, _ = self.call("POST", "auth/login", body)
                self.assertEqual(status, 200)
                self.assertEqual(self.signed_in_user_id(), str(user.pk))
                # The app reloads after signing in: a fresh token.
                self.open("/dossiers/")
                status, _ = self.call("DELETE", "auth/session")
                self.assertEqual(status, 401)
                self.assertIsNone(self.signed_in_user_id())

    def test_sign_in_records_the_address_of_users_made_outside_allauth(
        self,
    ) -> None:
        """``createsuperuser`` and the admin set ``User.email`` only."""
        user = User.objects.create_user(
            username="lawyer", email="Lawyer@Example.com", password=PASSWORD
        )
        self.open("/accounts/login/")
        status, _ = self.call(
            "POST", "auth/login", {"username": "lawyer", "password": PASSWORD}
        )
        self.assertEqual(status, 200)

        self.open("/accounts/")
        status, reply = self.call("GET", "account/email")
        self.assertEqual(status, 200)
        self.assertEqual(
            reply["data"],
            [
                {
                    "email": "lawyer@example.com",
                    "primary": True,
                    "verified": False,
                }
            ],
        )
        # The next sign-in adds nothing.
        self.call("DELETE", "auth/session")
        self.open("/accounts/login/")
        self.call(
            "POST", "auth/login", {"username": "lawyer", "password": PASSWORD}
        )
        self.assertEqual(EmailAddress.objects.filter(user=user).count(), 1)

    def test_sign_in_keeps_the_addresses_of_allauth_users(self) -> None:
        user = self.make_user(verified=True)
        EmailAddress.objects.create(
            user=user, email="second@example.com", verified=False
        )
        self.open("/accounts/login/")
        self.call(
            "POST", "auth/login", {"username": "lawyer", "password": PASSWORD}
        )
        self.assertEqual(
            sorted(
                EmailAddress.objects.filter(user=user).values_list(
                    "email", "primary", "verified"
                )
            ),
            [
                ("lawyer@example.com", True, True),
                ("second@example.com", False, False),
            ],
        )

    def test_wrong_password_does_not_sign_in(self) -> None:
        self.make_user()
        self.open("/accounts/login/")
        status, reply = self.call(
            "POST", "auth/login", {"username": "lawyer", "password": "nope"}
        )
        self.assertEqual(status, 400)
        errors = reply["errors"]
        assert isinstance(errors, list)
        self.assertEqual(errors[0]["param"], "password")
        self.assertIsNone(self.signed_in_user_id())

    def test_config_offers_totp_and_recovery_codes_only(self) -> None:
        self.open("/accounts/login/")
        status, reply = self.call("GET", "config")
        self.assertEqual(status, 200)
        data = reply["data"]
        assert isinstance(data, dict)
        self.assertEqual(
            sorted(data["mfa"]["supported_types"]), ["recovery_codes", "totp"]
        )


class HeadlessSignUpTests(BrowserTestCase):
    def _sign_up(self, code: str) -> tuple[int, dict[str, object]]:
        self.open("/accounts/signup/")
        return self.call(
            "POST",
            "auth/signup",
            {
                "email": "new@example.com",
                "username": "newlawyer",
                "password": PASSWORD,
                "secret_code": code,
            },
        )

    @override_settings(SIGNUP_SECRET_CODE="")
    def test_sign_up_is_closed_without_a_code(self) -> None:
        for code in ("", "anything"):
            with self.subTest(code=code):
                status, _ = self._sign_up(code)
                self.assertIn(status, {400, 403})
        self.assertFalse(User.objects.filter(username="newlawyer").exists())

    @override_settings(SIGNUP_SECRET_CODE=SIGNUP_CODE)
    def test_wrong_code_creates_no_account(self) -> None:
        status, reply = self._sign_up("wrong-code")

        self.assertEqual(status, 400)
        errors = reply["errors"]
        assert isinstance(errors, list)
        self.assertEqual(
            [(error["param"], error["message"]) for error in errors],
            [("secret_code", "Ce code d'inscription n'est pas valable.")],
        )
        self.assertFalse(User.objects.filter(username="newlawyer").exists())

    @override_settings(SIGNUP_SECRET_CODE=SIGNUP_CODE)
    def test_right_code_creates_the_account_and_signs_in(self) -> None:
        status, _ = self._sign_up(SIGNUP_CODE)

        self.assertEqual(status, 200)
        user = User.objects.get(username="newlawyer")
        self.assertEqual(self.signed_in_user_id(), str(user.pk))

    @override_settings(SIGNUP_SECRET_CODE=SIGNUP_CODE)
    def test_confirmation_email_links_to_the_react_page(self) -> None:
        self._sign_up(SIGNUP_CODE)

        body = mail.outbox[-1].body
        match = re.search(
            r"http://testserver(/accounts/confirm-email/([^/\s]+)/)", body
        )
        assert match, body
        page, key = match.group(1), unquote(match.group(2))
        self.assertEqual(self.browser.get(page).status_code, 200)

        self.open(page)
        status, _ = self.call("POST", "auth/email/verify", {"key": key})
        self.assertEqual(status, 200)
        self.assertTrue(
            EmailAddress.objects.get(email="new@example.com").verified
        )


class HeadlessPasswordResetTests(BrowserTestCase):
    def test_reset_email_links_to_the_react_page(self) -> None:
        user = self.make_user()
        self.open("/accounts/password/reset/")
        status, _ = self.call(
            "POST", "auth/password/request", {"email": "lawyer@example.com"}
        )
        self.assertEqual(status, 200)

        match = re.search(
            r"http://testserver(/accounts/password/reset/key/([^/\s]+)/)",
            mail.outbox[-1].body,
        )
        assert match, mail.outbox[-1].body
        page, key = match.group(1), unquote(match.group(2))
        self.assertEqual(self.browser.get(page).status_code, 200)

        self.open(page)
        status, _ = self.call(
            "POST",
            "auth/password/reset",
            {"key": key, "password": "N3w-pass-4-law"},
        )
        # Changed, and nobody is signed in: the page asks to sign in.
        self.assertEqual(status, 401)
        user.refresh_from_db()
        self.assertTrue(user.check_password("N3w-pass-4-law"))

    def test_unknown_address_gets_the_same_answer(self) -> None:
        self.open("/accounts/password/reset/")
        status, _ = self.call(
            "POST", "auth/password/request", {"email": "nobody@example.com"}
        )
        self.assertEqual(status, 200)


class HeadlessAccountTests(BrowserTestCase):
    def _sign_in(self) -> None:
        self.open("/accounts/login/")
        status, _ = self.call(
            "POST", "auth/login", {"username": "lawyer", "password": PASSWORD}
        )
        self.assertEqual(status, 200)
        self.open("/accounts/")

    def test_account_api_needs_sign_in(self) -> None:
        self.open("/accounts/login/")
        status, reply = self.call("GET", "account/email")
        self.assertEqual(status, 401)
        meta = reply["meta"]
        assert isinstance(meta, dict)
        self.assertFalse(meta["is_authenticated"])

    def test_password_change_keeps_the_session_and_the_token(self) -> None:
        user = self.make_user()
        self._sign_in()

        status, _ = self.call(
            "POST",
            "account/password/change",
            {"current_password": PASSWORD, "new_password": "N3w-pass-4-law"},
        )
        self.assertEqual(status, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("N3w-pass-4-law"))
        # Still signed in, and the page's token still works.
        status, _ = self.call("GET", "account/email")
        self.assertEqual(status, 200)
        status, _ = self.call(
            "POST", "auth/reauthenticate", {"password": "N3w-pass-4-law"}
        )
        self.assertEqual(status, 200)


def _current_code(secret: str) -> str:
    """The authenticator app's code for now."""
    counters = list(yield_hotp_counters_from_time())
    return format_hotp_value(hotp_value(secret, counters[len(counters) // 2]))


class HeadlessTwoFactorTests(BrowserTestCase):
    def _sign_in(self) -> tuple[int, dict[str, object]]:
        self.open("/accounts/login/")
        return self.call(
            "POST", "auth/login", {"username": "lawyer", "password": PASSWORD}
        )

    def test_set_up_needs_a_confirmed_email_address(self) -> None:
        self.make_user(verified=False)
        self._sign_in()
        self.open("/accounts/")

        status, reply = self.call("GET", "account/authenticators/totp")

        self.assertEqual(status, 409)
        errors = reply["errors"]
        assert isinstance(errors, list)
        self.assertEqual(errors[0]["code"], "unverified_email")

    def test_set_up_asks_for_the_password_again_then_signs_in_with_a_code(
        self,
    ) -> None:
        user = self.make_user()
        self._sign_in()
        self.open("/accounts/")

        status, reply = self.call("GET", "account/authenticators/totp")
        self.assertEqual(status, 404)
        meta = reply["meta"]
        assert isinstance(meta, dict)
        secret = str(meta["secret"])
        self.assertTrue(str(meta["totp_url"]).startswith("otpauth://totp/"))

        # A sensitive change: the password first, with the same page token.
        status, reply = self.call(
            "POST",
            "account/authenticators/totp",
            {"code": _current_code(secret)},
        )
        self.assertEqual(status, 401)
        data = reply["data"]
        assert isinstance(data, dict)
        self.assertIn({"id": "reauthenticate"}, data["flows"])
        status, _ = self.call(
            "POST", "auth/reauthenticate", {"password": PASSWORD}
        )
        self.assertEqual(status, 200)
        status, _ = self.call(
            "POST",
            "account/authenticators/totp",
            {"code": _current_code(secret)},
        )
        self.assertEqual(status, 200)

        status, reply = self.call(
            "GET", "account/authenticators/recovery-codes"
        )
        self.assertEqual(status, 200)
        data = reply["data"]
        assert isinstance(data, dict)
        recovery_code = data["unused_codes"][0]

        # Signing in now stops at the second step until a code is given.
        self.open("/dossiers/")
        self.call("DELETE", "auth/session")
        status, reply = self._sign_in()
        self.assertEqual(status, 401)
        data = reply["data"]
        assert isinstance(data, dict)
        self.assertIn(
            {
                "id": "mfa_authenticate",
                "is_pending": True,
                "types": ["recovery_codes", "totp"],
            },
            data["flows"],
        )
        self.assertIsNone(self.signed_in_user_id())
        status, _ = self.call(
            "POST", "auth/2fa/authenticate", {"code": "000000"}
        )
        self.assertEqual(status, 400)
        self.assertIsNone(self.signed_in_user_id())
        status, _ = self.call(
            "POST", "auth/2fa/authenticate", {"code": recovery_code}
        )
        self.assertEqual(status, 200)
        self.assertEqual(self.signed_in_user_id(), str(user.pk))
        # The session ends with the browser (no « remember me »).
        self.assertTrue(self.browser.session.get_expire_at_browser_close())

    def test_turning_off_asks_for_the_password_again(self) -> None:
        user = self.make_user()
        TOTP.activate(user, generate_totp_secret())
        self.browser.force_login(user)
        self.open("/accounts/")

        status, _ = self.call("DELETE", "account/authenticators/totp")
        self.assertEqual(status, 401)
        self.assertTrue(
            Authenticator.objects.filter(
                user=user, type=Authenticator.Type.TOTP
            ).exists()
        )
