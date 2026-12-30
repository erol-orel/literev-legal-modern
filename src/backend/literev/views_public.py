from __future__ import annotations

from typing import Any

from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import RedirectView, TemplateView

from config import __version__
from literev.libs.billing.credits import excluded_sources, is_billed
from literev.libs.search import get_search_source_options
from literev.signup_forms import signup_open
from literev.templatetags.frontend import frontend_bundle_available


def research_api_urls() -> dict[str, str]:
    """Return the research API bases for the React bootstrap context.

    Returns
    -------
    dict[str, str]
        ``researchBase``, ``decisionsBase`` and ``statutesBase``; every value
        is a prefix ending with ``/``.
    """
    return {
        "researchBase": reverse("api-research"),
        "decisionsBase": reverse("api-decision", args=["0", "0"]).removesuffix(
            "0/0/"
        ),
        "statutesBase": reverse(
            "api-statute-article", kwargs={"act": "0", "article": "0"}
        ).removesuffix("0/0/"),
    }


def build_frontend_context(request: HttpRequest) -> dict[str, Any]:
    """Build the bootstrap context Django passes to the React app.

    Page paths are not part of it: the app lists them itself
    (``src/frontend/src/lib/routes.ts``), the account pages included.

    Parameters
    ----------
    request : HttpRequest
        The request the React shell answers.

    Returns
    -------
    dict[str, Any]
        ``appVersion``, ``messages`` (the pending Django messages, each
        ``{"level", "text"}`` with ``level`` the message's level tag, read
        once), ``user``, ``auth`` (whether sign-up is open), ``api`` (the API
        endpoints and bases, allauth's headless API among them) and
        ``search`` (the case-law sources).
    """
    user = request.user
    billed = isinstance(user, User) and is_billed(user)
    left_out = excluded_sources(user) if isinstance(user, User) else ()
    return {
        "appVersion": __version__,
        "messages": [
            {"level": message.level_tag, "text": str(message)}
            for message in get_messages(request)
        ],
        "user": {
            "isAuthenticated": bool(request.user.is_authenticated),
            "email": getattr(request.user, "email", ""),
        },
        "auth": {
            "signupOpen": signup_open(),
            # Without billing, only a code opens an account.
            "signupCodeRequired": not settings.BILLING_ENABLED,
        },
        "billing": {
            "billed": billed,
            "trialResearches": (
                settings.BILLING_TRIAL_RESEARCHES
                if settings.BILLING_ENABLED
                else 0
            ),
        },
        # Who answers for the site, on the terms and the privacy notice.
        "legal": {
            "name": settings.LEGAL_NAME,
            "address": settings.LEGAL_ADDRESS,
            "email": settings.LEGAL_EMAIL,
            "uid": settings.LEGAL_UID,
        },
        "api": {
            # allauth's headless API for browsers (session and CSRF).
            "authBase": reverse("headless:browser:account:login").removesuffix(
                "auth/login"
            ),
            "searchConvertQuery": reverse("api-search-convert-query"),
            "searchPreview": reverse("api-search-preview"),
            "searchSources": reverse("api-search-sources"),
            "runningProjects": reverse("api-running-projects"),
            "historicalProjects": reverse("api-historical-projects"),
            "historicalDeleteAll": reverse("api-historical-delete-all"),
            "projectApiBase": reverse(
                "api-project-delete", args=[0]
            ).removesuffix("0/"),
            "tableSelectionBase": reverse(
                "api-tableselect-state", args=[0, 0]
            ).removesuffix("0/0/state/"),
            "documentContentBase": reverse(
                "api-document-content", args=[0]
            ).removesuffix("0/"),
            "documentHighlightedBase": reverse(
                "api-document-content-highlighted", args=[0]
            ).removesuffix("0/highlighted/"),
            "ragContextBase": reverse(
                "api-rag-context", args=[0]
            ).removesuffix("0/context/"),
            "ragDeleteBase": reverse(
                "api-rag-delete", args=[0, 0]
            ).removesuffix("0/0/"),
            "ragStatusBase": reverse(
                "projectrag-by-project-rag-id", args=[0, 0]
            ).removesuffix("0/0/"),
            "ragCreateBase": reverse(
                "projectrag-by-project", args=[0]
            ).removesuffix("0/"),
            "ragReportBase": reverse(
                "api-rag-report-docx", args=[0, 0]
            ).removesuffix("0/0/report.docx/"),
            "ragDocumentsBase": reverse("projectdocumentsrag-list"),
            "billing": reverse("api-billing"),
            **research_api_urls(),
        },
        "search": {
            # Only signed-in users can search; public pages must not wait on
            # Elasticsearch to render.
            "sources": [
                source
                for source in get_search_source_options(
                    check_availability=bool(request.user.is_authenticated)
                )
                if source["value"] not in left_out
            ],
        },
    }


class FrontendView(TemplateView):
    """Serve the minimal Django shell used by the React frontend app."""

    template_name = "generic.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["context"] = build_frontend_context(self.request)
        context["frontend_bundle_available"] = frontend_bundle_available()
        return context


def page_not_found(request: HttpRequest, exception: Exception) -> HttpResponse:
    """Answer an unknown address: JSON under ``/api/``, else the app's own
    « Page introuvable » in the reader's language, with status 404."""
    if request.path.startswith(("/api/", "/_allauth/", "/static/")):
        return JsonResponse({"detail": "Not found."}, status=404)
    response = FrontendView.as_view()(request)
    response.status_code = 404
    return response


class HomeFrontendView(FrontendView):
    """Serve the public home, or send authenticated users to their dossiers."""

    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
        """Redirect authenticated users away from the public landing page."""
        if request.user.is_authenticated:
            return redirect("dossiers-page")

        return super().dispatch(request, *args, **kwargs)


class AuthenticatedFrontendView(LoginRequiredMixin, FrontendView):
    """Serve the generic frontend shell for authenticated routes.

    Signed-out visitors go to the sign-in page (``settings.LOGIN_URL``) with
    ``?next=`` set to the page they asked for.
    """


class LegacyResearchRedirectView(RedirectView):
    """Send ``/research/``, the page of before the dossiers, to its successor.

    With ``?q=`` (a question to start: a bookmark, the login ``next=`` of
    an expired session) the new dossier page, which pre-fills the question;
    otherwise the dossier list. The query string travels along. The
    redirect is temporary (302) while the dossier pages settle.
    """

    query_string = True

    def get_redirect_url(self, *args: Any, **kwargs: Any) -> str | None:
        """Return the new dossier page for a question, else the list."""
        self.url = reverse(
            "new-dossier-page"
            if self.request.GET.get("q")
            else "dossiers-page"
        )
        return super().get_redirect_url(*args, **kwargs)


home_frontend_app = HomeFrontendView.as_view()
public_frontend_app = FrontendView.as_view()
authenticated_frontend_app = AuthenticatedFrontendView.as_view()
legacy_research_redirect = LegacyResearchRedirectView.as_view()
# ``/research/<id>/`` keeps its query string (``?tab=``); ``/running/`` and
# ``/projects/`` are part of the dossier list.
legacy_research_detail_redirect = RedirectView.as_view(
    pattern_name="dossier-page", query_string=True
)
legacy_dossiers_redirect = RedirectView.as_view(pattern_name="dossiers-page")
# The expert keyword search moved into the dossier (« Jurisprudence »:
# analyse a keyword query): ``/search/`` opens a new dossier, with its ``?q=``.
legacy_search_redirect = RedirectView.as_view(
    pattern_name="new-dossier-page", query_string=True
)
legacy_project_redirect = RedirectView.as_view(
    pattern_name="corpus-dossier-page", query_string=True
)
