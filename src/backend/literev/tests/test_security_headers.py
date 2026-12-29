"""Security headers: the Content-Security-Policy and production's HSTS.

The middleware is checked on a real response; the production settings are
imported in a subprocess (they start Sentry and read the environment), with
and without the variables that override the defaults.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

from pathlib import Path

from django.test import TestCase, override_settings

from config.security import (
    DEFAULT_CONTENT_SECURITY_POLICY,
    DEFAULT_HSTS_SECONDS,
)

LOGIN_PAGE = "/accounts/login/"
BACKEND_DIR = Path(__file__).resolve().parents[2]
PROD_PROBE = (
    "import json, config.settings.prod as s; print(json.dumps({"
    "'hsts': s.SECURE_HSTS_SECONDS, 'preload': s.SECURE_HSTS_PRELOAD, "
    "'csp': s.CONTENT_SECURITY_POLICY, "
    "'report_only': s.CONTENT_SECURITY_POLICY_REPORT_ONLY, "
    "'proxies': s.ALLAUTH_TRUSTED_PROXY_COUNT, "
    "'middleware': s.MIDDLEWARE}))"
)


def _prod_settings(**overrides: str) -> dict[str, object]:
    """Import ``config.settings.prod`` in a subprocess and return its values.

    Parameters
    ----------
    **overrides : str
        Environment variables set for the import.

    Returns
    -------
    dict[str, object]
        The security settings the module computed.
    """
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(
            ("DJANGO_SECURE_", "DJANGO_C", "SENTRY_DSN", "ALLAUTH_")
        )
    }
    env.update(overrides)
    result = subprocess.run(
        [sys.executable, "-c", PROD_PROBE],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


class TestContentSecurityPolicyMiddleware(TestCase):
    def test_policy_sent_when_configured(self) -> None:
        with override_settings(
            CONTENT_SECURITY_POLICY=DEFAULT_CONTENT_SECURITY_POLICY
        ):
            response = self.client.get(LOGIN_PAGE)
        self.assertEqual(
            response["Content-Security-Policy"],
            DEFAULT_CONTENT_SECURITY_POLICY,
        )
        self.assertNotIn("Content-Security-Policy-Report-Only", response)

    def test_report_only(self) -> None:
        with override_settings(
            CONTENT_SECURITY_POLICY="default-src 'self'",
            CONTENT_SECURITY_POLICY_REPORT_ONLY=True,
        ):
            response = self.client.get(LOGIN_PAGE)
        self.assertEqual(
            response["Content-Security-Policy-Report-Only"],
            "default-src 'self'",
        )
        self.assertNotIn("Content-Security-Policy", response)

    def test_no_header_without_policy(self) -> None:
        with override_settings(CONTENT_SECURITY_POLICY=""):
            response = self.client.get(LOGIN_PAGE)
        self.assertNotIn("Content-Security-Policy", response)

    def test_default_policy_allows_no_inline_or_foreign_script(self) -> None:
        directives = dict(
            part.split(" ", 1)
            for part in DEFAULT_CONTENT_SECURITY_POLICY.split("; ")
        )
        self.assertEqual(directives["script-src"], "'self'")
        self.assertEqual(directives["object-src"], "'none'")
        self.assertEqual(directives["frame-ancestors"], "'none'")


class TestProductionSecuritySettings(TestCase):
    def test_one_reverse_proxy_unless_told_otherwise(self) -> None:
        self.assertEqual(_prod_settings()["proxies"], 1)
        self.assertEqual(
            _prod_settings(ALLAUTH_TRUSTED_PROXY_COUNT="2")["proxies"], 2
        )

    def test_defaults(self) -> None:
        values = _prod_settings()
        self.assertEqual(values["hsts"], DEFAULT_HSTS_SECONDS)
        self.assertGreaterEqual(int(str(values["hsts"])), 31_536_000)
        self.assertFalse(values["preload"])
        self.assertEqual(values["csp"], DEFAULT_CONTENT_SECURITY_POLICY)
        self.assertFalse(values["report_only"])
        self.assertIn(
            "config.security.ContentSecurityPolicyMiddleware",
            values["middleware"],  # type: ignore[operator]
        )

    def test_environment_overrides(self) -> None:
        values = _prod_settings(
            DJANGO_SECURE_HSTS_SECONDS="600",
            DJANGO_CONTENT_SECURITY_POLICY="default-src 'none'",
            DJANGO_CSP_REPORT_ONLY="true",
        )
        self.assertEqual(values["hsts"], 600)
        self.assertEqual(values["csp"], "default-src 'none'")
        self.assertTrue(values["report_only"])

    def test_empty_values_keep_the_defaults(self) -> None:
        values = _prod_settings(
            DJANGO_SECURE_HSTS_SECONDS="", DJANGO_CONTENT_SECURITY_POLICY=""
        )
        self.assertEqual(values["hsts"], DEFAULT_HSTS_SECONDS)
        self.assertEqual(values["csp"], DEFAULT_CONTENT_SECURITY_POLICY)
