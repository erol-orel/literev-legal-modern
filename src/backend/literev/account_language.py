"""The language of the account messages and e-mails.

The interface tells its language in ``Accept-Language`` when it calls
allauth's API: the errors it answers (a wrong password, a password too short)
and the e-mails it sends (password reset, address confirmation) are then in
that language, from Django's and allauth's own translations. Everything else
keeps the server's language.
"""

from __future__ import annotations

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils import translation
from django.utils.translation.trans_real import parse_accept_lang_header

ACCOUNT_API_PATH = "/_allauth/"
#: The interface's own default (``i18n/locale.ts``).
DEFAULT_LANGUAGE = "fr"


def requested_language(request: HttpRequest) -> str:
    """The first interface language ``request`` accepts, else French."""
    supported = {code for code, _ in settings.LANGUAGES}
    header = request.headers.get("Accept-Language", "")
    for wanted, _ in parse_accept_lang_header(header):
        base = wanted.split("-")[0]
        if base in supported:
            return base
    return DEFAULT_LANGUAGE


class AccountLanguageMiddleware:
    """Answer the account API in the language of the interface."""

    def __init__(
        self, get_response: Callable[[HttpRequest], HttpResponse]
    ) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not request.path.startswith(ACCOUNT_API_PATH):
            return self.get_response(request)
        with translation.override(requested_language(request)):
            return self.get_response(request)
