"""Sign-up behind a code that the administrator hands out.

``SIGNUP_SECRET_CODE`` holds the code. While it is empty, sign-up is closed:
allauth's headless API refuses every sign-up, and the React sign-up page
(``auth.signupOpen`` in the bootstrap context) says so.
"""

from __future__ import annotations

from typing import Any

from allauth.account.adapter import DefaultAccountAdapter
from django import forms
from django.conf import settings
from django.http import HttpRequest
from django.utils.crypto import constant_time_compare
from django.utils.translation import get_language


def signup_open() -> bool:
    """Return whether new accounts can be created (a sign-up code is set)."""
    return bool(settings.SIGNUP_SECRET_CODE)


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
            True when ``SIGNUP_SECRET_CODE`` is set.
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

    secret_code = forms.CharField(max_length=100, label="Sign-up code")

    def clean_secret_code(self) -> str:
        """Accept only the configured sign-up code.

        Returns
        -------
        str
            The code entered.

        Raises
        ------
        forms.ValidationError
            When sign-up is closed or the code is wrong.
        """
        code: str = self.cleaned_data.get("secret_code", "")
        expected: str = settings.SIGNUP_SECRET_CODE
        if not expected or not constant_time_compare(code, expected):
            language = (get_language() or "").split("-")[0]
            raise forms.ValidationError(
                INVALID_CODE.get(language, INVALID_CODE["en"])
            )
        return code

    def signup(self, request: HttpRequest, user: Any) -> None:
        """Nothing to save: the code only gates the sign-up (allauth hook)."""
        del request, user
