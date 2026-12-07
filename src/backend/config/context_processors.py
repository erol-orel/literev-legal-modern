from typing import Any, Dict

from django.conf import settings
from django.http import HttpRequest

from config import __version__


def settings_context(request: HttpRequest) -> Dict[str, Any]:
    """Settings available by default to the templates context."""
    # Unused, and never logged: its URL can carry a client's question
    # (``/research/?q=…``, login ``next=``), see docs/legal-research.md.
    del request
    # Note: intentionally do NOT expose the entire settings
    # to prevent accidental leaking of sensitive information
    context = {
        "DEBUG": settings.DEBUG,
        "VERSION": __version__,
        "SIGNUP_SECRET_REQUIRED": bool(
            getattr(settings, "SIGNUP_SECRET_CODE", None)
        ),
    }

    return context
