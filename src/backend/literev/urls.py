from django.http import HttpResponse
from django.urls import URLPattern, URLResolver, include, path, re_path
from rest_framework.routers import DefaultRouter

from literev.api import billing as billing_api
from literev.api import decisions as decisions_api
from literev.api import project_lists as project_lists_api
from literev.api import document_content as document_content_api
from literev.api import project_overview as project_overview_api
from literev.api import rag_workspace as rag_workspace_api
from literev.api import research as research_api
from literev.api import search as search_api
from literev.api import statutes as statutes_api
from literev.api import table_selection as table_selection_api
from literev.api import views as views_api
from literev.views_public import (
    authenticated_frontend_app,
    home_frontend_app,
    legacy_dossiers_redirect,
    legacy_project_redirect,
    legacy_search_redirect,
    legacy_research_detail_redirect,
    legacy_research_redirect,
    public_frontend_app,
)

URL = URLPattern | URLResolver

router = DefaultRouter()
router.register(
    r"project-rags", views_api.ProjectRAGViewSet, basename="projectrag"
)
router.register(
    r"project-documents-rag",
    views_api.ProjectDocumentRAGViewSet,
    basename="projectdocumentsrag",
)

api_urlpatterns: list[URL] = [
    path(r"", include(router.urls)),
    path("billing/", billing_api.BillingAPIView.as_view(), name="api-billing"),
    path(
        "billing/checkout/",
        billing_api.BillingCheckoutAPIView.as_view(),
        name="api-billing-checkout",
    ),
    path(
        "billing/portal/",
        billing_api.BillingPortalAPIView.as_view(),
        name="api-billing-portal",
    ),
    path("billing/stripe/", billing_api.stripe_webhook, name="stripe-webhook"),
    path(
        "search/convert-query/",
        search_api.ConvertToBooleanQueryAPIView.as_view(),
        name="api-search-convert-query",
    ),
    path(
        "search/preview/",
        search_api.SearchPreviewAPIView.as_view(),
        name="api-search-preview",
    ),
    path(
        "search/sources/",
        search_api.SearchSourcesAPIView.as_view(),
        name="api-search-sources",
    ),
    path(
        "running/",
        project_lists_api.RunningProjectsAPIView.as_view(),
        name="api-running-projects",
    ),
    path(
        "running/<int:project_id>/restart/",
        project_lists_api.RunningProjectRestartAPIView.as_view(),
        name="api-running-project-restart",
    ),
    path(
        "projects/<int:project_id>/",
        project_lists_api.ProjectDeleteAPIView.as_view(),
        name="api-project-delete",
    ),
    path(
        "projects/<int:project_id>/overview/",
        project_overview_api.ProjectOverviewAPIView.as_view(),
        name="api-project-overview",
    ),
    path(
        "projects/<int:project_id>/filters/preview/",
        project_overview_api.ProjectFilterPreviewAPIView.as_view(),
        name="api-project-filter-preview",
    ),
    path(
        "projects/<int:project_id>/refinements/",
        project_overview_api.ProjectRefinementsAPIView.as_view(),
        name="api-project-refinements",
    ),
    path(
        "projects/<int:project_id>/refinements/<int:refinement_id>/",
        project_overview_api.ProjectRefinementDetailAPIView.as_view(),
        name="api-project-refinement-detail",
    ),
    path(
        "projects/<int:project_id>/clusters/<int:cluster_id>/summary/",
        project_overview_api.ProjectClusterSummaryAPIView.as_view(),
        name="api-project-cluster-summary",
    ),
    path(
        "projects/<int:project_id>/ask-top-docs/",
        project_overview_api.ProjectAskTopDocumentsAPIView.as_view(),
        name="api-project-ask-top-docs",
    ),
    path(
        "projects/<int:project_id>/neighbours/<int:document_id>/",
        project_overview_api.ProjectNeighboursAPIView.as_view(),
        name="api-project-neighbours",
    ),
    path(
        "projects/<int:project_id>/neighbours/<int:document_id>/outside/",
        project_overview_api.ProjectOutsideNeighboursAPIView.as_view(),
        name="api-project-outside-neighbours",
    ),
    path(
        "rag/<int:project_id>/context/",
        rag_workspace_api.RagContextAPIView.as_view(),
        name="api-rag-context",
    ),
    path(
        "rag/<int:project_id>/context/<int:rag_id>/",
        rag_workspace_api.RagContextAPIView.as_view(),
        name="api-rag-context-detail",
    ),
    path(
        "rag/<int:project_id>/<int:rag_id>/report.docx/",
        rag_workspace_api.RagReportDocxAPIView.as_view(),
        name="api-rag-report-docx",
    ),
    path(
        "rag/<int:project_id>/<int:rag_id>/",
        rag_workspace_api.RagDeleteAPIView.as_view(),
        name="api-rag-delete",
    ),
    path(
        "documents/<int:document_id>/",
        document_content_api.DocumentContentAPIView.as_view(),
        name="api-document-content",
    ),
    path(
        "documents/rag/<int:document_rag_id>/highlighted/",
        document_content_api.HighlightedDocumentContentAPIView.as_view(),
        name="api-document-content-highlighted",
    ),
    path(
        "tableselect/<int:project_id>/<int:refinement_id>/state/",
        table_selection_api.TableSelectionStateAPIView.as_view(),
        name="api-tableselect-state",
    ),
    path(
        "tableselect/<int:project_id>/<int:refinement_id>/selection/",
        table_selection_api.TableSelectionUpdateAPIView.as_view(),
        name="api-tableselect-selection",
    ),
    path(
        "tableselect/<int:project_id>/<int:refinement_id>/iterations/<int:iteration_id>/activate/",
        table_selection_api.TableSelectionIterationActivateAPIView.as_view(),
        name="api-tableselect-iteration-activate",
    ),
    path(
        "tableselect/<int:project_id>/<int:refinement_id>/iterations/<int:iteration_id>/",
        table_selection_api.TableSelectionIterationDetailAPIView.as_view(),
        name="api-tableselect-iteration-detail",
    ),
    path(
        "tableselect/<int:project_id>/<int:refinement_id>/iterate/",
        table_selection_api.TableSelectionIterateAPIView.as_view(),
        name="api-tableselect-iterate",
    ),
    path(
        "tableselect/<int:project_id>/<int:refinement_id>/reset/",
        table_selection_api.TableSelectionResetAPIView.as_view(),
        name="api-tableselect-reset",
    ),
    path(
        "tableselect/<int:project_id>/<int:refinement_id>/check-all/",
        table_selection_api.TableSelectionCheckAllAPIView.as_view(),
        name="api-tableselect-check-all",
    ),
    path(
        "tableselect/<int:project_id>/<int:refinement_id>/export/",
        table_selection_api.TableSelectionExportAPIView.as_view(),
        name="api-tableselect-export",
    ),
    path(
        "tableselect/<int:project_id>/<int:refinement_id>/ask-selected/",
        table_selection_api.TableSelectionAskSelectedAPIView.as_view(),
        name="api-tableselect-ask-selected",
    ),
    path(
        "historical/",
        project_lists_api.HistoricalProjectsAPIView.as_view(),
        name="api-historical-projects",
    ),
    path(
        "historical/delete-all/",
        project_lists_api.HistoricalProjectsDeleteAllAPIView.as_view(),
        name="api-historical-delete-all",
    ),
    # Legal research assistant (docs/legal-research.md)
    path(
        "research/",
        research_api.ResearchListCreateAPIView.as_view(),
        name="api-research",
    ),
    path(
        "research/intake/",
        research_api.ResearchIntakeAPIView.as_view(),
        name="api-research-intake",
    ),
    path(
        "research/<int:research_id>/",
        research_api.ResearchDetailAPIView.as_view(),
        name="api-research-detail",
    ),
    path(
        "research/<int:research_id>/rerun/",
        research_api.ResearchRerunAPIView.as_view(),
        name="api-research-rerun",
    ),
    path(
        "research/<int:research_id>/analysis/",
        research_api.ResearchAnalysisAPIView.as_view(),
        name="api-research-analysis",
    ),
    path(
        "research/<int:research_id>/feedback/",
        research_api.ResearchFeedbackAPIView.as_view(),
        name="api-research-feedback",
    ),
    path(
        "research/<int:research_id>/report.docx/",
        research_api.ResearchReportDocxAPIView.as_view(),
        name="api-research-report-docx",
    ),
    path(
        "research/<int:research_id>/report.pdf/",
        research_api.ResearchReportPdfAPIView.as_view(),
        name="api-research-report-pdf",
    ),
    path(
        "decisions/lookup/",
        decisions_api.DecisionLookupAPIView.as_view(),
        name="api-decision-lookup",
    ),
    # Before api-decision, whose <path:record_key> would take "/cited-by"
    # and "/history".
    path(
        "decisions/<str:source>/<path:record_key>/cited-by/",
        decisions_api.DecisionCitedByAPIView.as_view(),
        name="api-decision-cited-by",
    ),
    path(
        "decisions/<str:source>/<path:record_key>/history/",
        decisions_api.DecisionHistoryAPIView.as_view(),
        name="api-decision-history",
    ),
    path(
        "decisions/<str:source>/<path:record_key>/",
        research_api.DecisionAPIView.as_view(),
        name="api-decision",
    ),
    path(
        "statutes/coverage/",
        statutes_api.StatuteCoverageAPIView.as_view(),
        name="api-statute-coverage",
    ),
    # The act may contain a slash ("LPA/GE"): it then gets a JSON 404.
    # Before api-statute-article, whose act would take "<act>/<article>".
    re_path(
        r"^statutes/(?P<act>.+)/(?P<article>[^/]+)/cited-by/$",
        statutes_api.StatuteCitedByAPIView.as_view(),
        name="api-statute-cited-by",
    ),
    re_path(
        r"^statutes/(?P<act>.+)/(?P<article>[^/]+)/$",
        statutes_api.StatuteArticleAPIView.as_view(),
        name="api-statute-article",
    ),
]


# The pages of the single-page app (`src/frontend/src/lib/routes.ts` lists
# the same paths): Django serves the React shell on each, so a reload or a
# shared link opens the page.
urlpatterns: list[URL] = [
    path(
        "status/",
        lambda request: HttpResponse("OK", status=200),
        name="status-view",
    ),
    path("", home_frontend_app, name="home"),
    # Account pages, on allauth's headless API (/_allauth/browser/v1/). The
    # signed-out ones are open to everyone; allauth e-mails links to the
    # password-reset and e-mail confirmation pages
    # (settings.HEADLESS_FRONTEND_URLS).
    path("accounts/login/", public_frontend_app, name="login-page"),
    path("accounts/signup/", public_frontend_app, name="signup-page"),
    path(
        "accounts/password/reset/",
        public_frontend_app,
        name="password-reset-page",
    ),
    path(
        "accounts/password/reset/key/<str:key>/",
        public_frontend_app,
        name="password-reset-key-page",
    ),
    path(
        "accounts/confirm-email/<str:key>/",
        public_frontend_app,
        name="confirm-email-page",
    ),
    # E-mail addresses, password and two-factor authentication.
    path("accounts/", authenticated_frontend_app, name="account-page"),
    # Read before signing up: public.
    path("legal/terms/", public_frontend_app, name="terms-page"),
    path("legal/privacy/", public_frontend_app, name="privacy-page"),
    path("billing/", authenticated_frontend_app, name="billing-page"),
    # Dossiers: the list (research and corpus analyses), a new one, and one
    # dossier (a research; ``?tab=`` is the open tab).
    path("dossiers/", authenticated_frontend_app, name="dossiers-page"),
    path("dossiers/new/", authenticated_frontend_app, name="new-dossier-page"),
    path(
        "dossiers/<int:research_id>/",
        authenticated_frontend_app,
        name="dossier-page",
    ),
    # A corpus analysis of the keyword search (a project with no research):
    # its « Jurisprudence » and « Analyse » tabs.
    path(
        "dossiers/corpus/<int:project_id>/",
        authenticated_frontend_app,
        name="corpus-dossier-page",
    ),
    path(
        "decision/<str:source>/<path:record_key>/",
        authenticated_frontend_app,
        name="decision-page",
    ),
    # A statute article: its text, commentaries and the decisions applying
    # it. The act may hold a slash (``LPA/GE``): the article is the last part.
    path(
        "statute/<path:act>/<str:article>/",
        authenticated_frontend_app,
        name="statute-page",
    ),
    # The courts, authorities and statutes searched, and how far back.
    path("coverage/", authenticated_frontend_app, name="coverage-page"),
    # The expert keyword search of before: now a dossier's keyword analysis.
    path("search/", legacy_search_redirect, name="legacy-search"),
    # The project of before the dossiers opens its corpus dossier.
    path(
        "project/<int:project_id>/",
        legacy_project_redirect,
        name="legacy-project",
    ),
    # Iteration, page and sort order travel in the query string.
    path(
        "project/<int:project_id>/selection/<int:refinement_id>/",
        authenticated_frontend_app,
        name="selection-page",
    ),
    path(
        "project/<int:project_id>/ask/",
        authenticated_frontend_app,
        name="ask-page",
    ),
    path(
        "project/<int:project_id>/ask/<int:rag_id>/",
        authenticated_frontend_app,
        name="ask-detail-page",
    ),
    # ``?answer=<id>`` highlights the passages one answer cited.
    path(
        "document/<int:document_id>/",
        authenticated_frontend_app,
        name="document-page",
    ),
    # Pages of before the dossiers, for bookmarks and e-mailed links.
    path("research/", legacy_research_redirect, name="legacy-research"),
    path(
        "research/<int:research_id>/",
        legacy_research_detail_redirect,
        name="legacy-research-detail",
    ),
    path("running/", legacy_dossiers_redirect, name="legacy-running"),
    path("projects/", legacy_dossiers_redirect, name="legacy-projects"),
    path(
        "api/project-rags-by-project/<int:project_id>/<int:rag_id>/",
        views_api.ProjectRAGbyProjectIdAPIView.as_view(),
        name="projectrag-by-project-rag-id",
    ),
    path(
        "api/project-rags-by-project/<int:project_id>/",
        views_api.ProjectRAGbyProjectIdAPIView.as_view(),
        name="projectrag-by-project",
    ),
]
