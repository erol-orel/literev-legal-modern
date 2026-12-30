"""Sign-up, with the code that the administrator hands out.

``SIGNUP_SECRET_CODE`` holds a code for accounts that never pay; the admin's
access codes (``AccessCode``) each say what theirs may use. Without billing
(``BILLING_ENABLED``) a code is required, and sign-up is closed while
``SIGNUP_SECRET_CODE`` is empty: allauth's headless API refuses every sign-up,
and the React sign-up page (``auth.signupOpen`` in the bootstrap context) says
so. With billing anyone may sign up, and a user without a code pays
(docs/billing.md).
"""

from __future__ import annotations

from typing import Any

from allauth.account.adapter import DefaultAccountAdapter
from django import forms
from django.conf import settings
from django.http import HttpRequest
from django.utils.crypto import constant_time_compare
from django.utils.translation import get_language

from literev.libs.billing.credits import find_code, open_account


def signup_open() -> bool:
    """Return whether new accounts can be created: a sign-up code is set, or
    billing is on."""
    return bool(settings.SIGNUP_SECRET_CODE or settings.BILLING_ENABLED)


class SignupCodeAccountAdapter(DefaultAccountAdapter):
    """allauth adapter that closes sign-up while no sign-up code is set."""

    def is_open_for_signup(self, request: HttpRequest) -> bool:
        """Return whether the sign-up page accepts new accounts.

        Parameters
        ----------
        request
            The sign-up request (unused).

        Returns
        -------
        bool
            Whether sign-up is open (:func:`signup_open`).
        """
        del request
        return signup_open()


INVALID_CODE = {
    "fr": "Ce code d'inscription n'est pas valable.",
    "de": "Dieser Registrierungscode ist ungültig.",
    "it": "Questo codice di registrazione non è valido.",
    "en": "This sign-up code is not valid.",
}


class LegalSignupForm(forms.Form):
    """Extra sign-up field: the code from the administrator."""

    secret_code = forms.CharField(
        max_length=100, label="Sign-up code", required=False
    )

    def clean_secret_code(self) -> str:
        """Accept the configured sign-up code, an access code, or, with
        billing, none.

        Returns
        -------
        str
            The code entered.

        Raises
        ------
        forms.ValidationError
            When sign-up is closed, or the code is missing or wrong.
        """
        code: str = (self.cleaned_data.get("secret_code") or "").strip()
        if signup_open() and (
            _is_configured_code(code)
            or (code and find_code(code) is not None)
            or (not code and settings.BILLING_ENABLED)
        ):
            return code
        language = (get_language() or "").split("-")[0]
        raise forms.ValidationError(
            INVALID_CODE.get(language, INVALID_CODE["en"])
        )

    def signup(self, request: HttpRequest, user: Any) -> None:
        """Open the user's billing account with what the code gives
        (allauth hook)."""
        del request
        code: str = self.cleaned_data.get("secret_code") or ""
        if _is_configured_code(code):
            open_account(user, unlimited=True)
        else:
            open_account(user, code=find_code(code) if code else None)


def _is_configured_code(code: str) -> bool:
    expected: str = settings.SIGNUP_SECRET_CODE
    return bool(expected) and constant_time_compare(code, expected)
