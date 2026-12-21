"""HTTP security headers that Django's SecurityMiddleware does not send.

Production sends a Content-Security-Policy (``CONTENT_SECURITY_POLICY``,
read from ``DJANGO_CONTENT_SECURITY_POLICY``): the React shell loads only
same-origin scripts (the Vite bundle and ``theme-init.js``, no inline
script), so an injected ``<script>`` or a script from another origin does not
run, and no other site may frame the app. Styles allow ``'unsafe-inline'``:
the UI libraries set inline styles and inject ``<style>`` elements, and the
decision texts carry ``style`` attributes. An empty policy sends no header
(development: the Vite dev server serves scripts from another port).
"""

from __future__ import annotations

from typing import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

# The policy production sends unless DJANGO_CONTENT_SECURITY_POLICY replaces
# it. ``data:`` and ``blob:`` images cover the generated QR code and
# downloads; everything else is same-origin.
DEFAULT_CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)

# One year: the minimum the HSTS preload list accepts.
DEFAULT_HSTS_SECONDS = 31_536_000


class ContentSecurityPolicyMiddleware:
    """Add the configured Content-Security-Policy header to every response.

    Parameters
    ----------
    get_response : Callable[[HttpRequest], HttpResponse]
        The next middleware or view.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Return the response with the policy header set.

        Parameters
        ----------
        request : HttpRequest
            The incoming request.

        Returns
        -------
        HttpResponse
            The response, with ``Content-Security-Policy`` (or its
            ``-Report-Only`` form when ``CONTENT_SECURITY_POLICY_REPORT_ONLY``
            is true) unless the policy is empty or a view set one already.
        """
        response = self.get_response(request)
        policy = getattr(settings, "CONTENT_SECURITY_POLICY", "")
        if not policy:
            return response
        header = (
            "Content-Security-Policy-Report-Only"
            if getattr(settings, "CONTENT_SECURITY_POLICY_REPORT_ONLY", False)
            else "Content-Security-Policy"
        )
        if header not in response:
            response[header] = policy
        return response
