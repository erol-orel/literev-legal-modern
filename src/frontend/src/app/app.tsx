import { lazy, Suspense } from "react";
import {
  Navigate,
  Route,
  Routes,
  useLocation,
  useParams,
  useSearchParams,
} from "react-router";

import { ServerMessages } from "@/components/common/server-messages";
import { AppShell } from "@/components/layout/app-shell";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";
import { NotFoundPage } from "@/pages/not-found-page";

/**
 * Route-level code splitting: each page is its own async chunk so the initial
 * load ships only the shell + the landing/search entry point. React Router
 * treats trailing slashes as optional, matching Django's slash-terminated URLs.
 * Pages use named exports, so we map them onto the default export `lazy` wants.
 */
const LandingPage = lazy(() =>
  import("@/pages/landing-page").then((m) => ({ default: m.LandingPage })),
);
const CorpusDossierPage = lazy(() =>
  import("@/pages/corpus-dossier-page").then((m) => ({
    default: m.CorpusDossierPage,
  })),
);
const SelectionPage = lazy(() =>
  import("@/pages/selection-page").then((m) => ({
    default: m.SelectionPage,
  })),
);
const DocumentPage = lazy(() =>
  import("@/pages/document-page").then((m) => ({ default: m.DocumentPage })),
);
const AskPage = lazy(() =>
  import("@/pages/ask-page").then((m) => ({ default: m.AskPage })),
);
const DossiersPage = lazy(() =>
  import("@/pages/dossiers-page").then((m) => ({ default: m.DossiersPage })),
);
const NewDossierPage = lazy(() =>
  import("@/pages/new-dossier-page").then((m) => ({
    default: m.NewDossierPage,
  })),
);
const DossierPage = lazy(() =>
  import("@/pages/dossier-page").then((m) => ({ default: m.DossierPage })),
);
const DecisionPage = lazy(() =>
  import("@/pages/decision-page").then((m) => ({ default: m.DecisionPage })),
);
const StatutePage = lazy(() =>
  import("@/pages/statute-page").then((m) => ({ default: m.StatutePage })),
);
const CoveragePage = lazy(() =>
  import("@/pages/coverage-page").then((m) => ({ default: m.CoveragePage })),
);
const BillingPage = lazy(() =>
  import("@/pages/billing-page").then((m) => ({ default: m.BillingPage })),
);
const LegalPage = lazy(() =>
  import("@/pages/legal-page").then((m) => ({ default: m.LegalPage })),
);
const LoginPage = lazy(() =>
  import("@/pages/login-page").then((m) => ({ default: m.LoginPage })),
);
const SignupPage = lazy(() =>
  import("@/pages/signup-page").then((m) => ({ default: m.SignupPage })),
);
const PasswordResetPage = lazy(() =>
  import("@/pages/password-reset-page").then((m) => ({
    default: m.PasswordResetPage,
  })),
);
const PasswordResetKeyPage = lazy(() =>
  import("@/pages/password-reset-key-page").then((m) => ({
    default: m.PasswordResetKeyPage,
  })),
);
const ConfirmEmailPage = lazy(() =>
  import("@/pages/confirm-email-page").then((m) => ({
    default: m.ConfirmEmailPage,
  })),
);
const AccountPage = lazy(() =>
  import("@/pages/account-page").then((m) => ({ default: m.AccountPage })),
);

/** Centered fallback while a route chunk is fetched. */
function RouteFallback() {
  const t = useT();
  return (
    <div
      className="flex min-h-[40vh] items-center justify-center"
      role="status"
      aria-live="polite"
    >
      <Spinner className="size-6 text-muted-foreground" />
      <span className="sr-only">{t("loading")}</span>
    </div>
  );
}

/**
 * `/research/` before the dossiers: with `?q=` (a question to start) the new
 * dossier page, else the dossier list. Django redirects the same way; this
 * covers in-app navigation to an old link.
 */
function LegacyResearchRedirect() {
  const [searchParams] = useSearchParams();
  const q = searchParams.get("q");
  return (
    <Navigate to={q ? routes.newDossier(q) : routes.dossiers} replace />
  );
}

/**
 * `/search/`, the expert keyword search of before: it is now a dossier's
 * keyword analysis (« Jurisprudence »), so a new dossier, same query string.
 */
function LegacySearchRedirect() {
  const { search } = useLocation();
  return <Navigate to={`${routes.newDossier()}${search}`} replace />;
}

/** `/research/<id>/` before the dossiers: the dossier, same query string. */
function LegacyResearchDetailRedirect() {
  const { researchId = "" } = useParams();
  const { search } = useLocation();
  return <Navigate to={`/dossiers/${researchId}/${search}`} replace />;
}

/** `/project/<id>/` before the dossiers: its corpus dossier, same query. */
function LegacyProjectRedirect() {
  const { projectId = "" } = useParams();
  const { search } = useLocation();
  return <Navigate to={`${routes.project(projectId)}${search}`} replace />;
}

/**
 * Client-side routes: the paths of `routes.ts`, which Django also serves
 * (`literev/urls.py`), so the app works whichever page rendered the shell.
 */
export function App() {
  const { user } = useAppContext();

  return (
    <>
      <ServerMessages />
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          <Route
            path={routes.home}
            element={
              user.isAuthenticated ? (
                <Navigate to={routes.dossiers} replace />
              ) : (
                <LandingPage />
              )
            }
          />

          <Route
            path="/legal/terms"
            element={<LegalPage document="terms" />}
          />
          <Route
            path="/legal/privacy"
            element={<LegalPage document="privacy" />}
          />

          {/* Signed-out account pages (no app shell) */}
          <Route path="/accounts/login" element={<LoginPage />} />
          <Route path="/accounts/signup" element={<SignupPage />} />
          <Route
            path="/accounts/password/reset"
            element={<PasswordResetPage />}
          />
          <Route
            path="/accounts/password/reset/key/:key"
            element={<PasswordResetKeyPage />}
          />
          <Route
            path="/accounts/confirm-email/:key"
            element={<ConfirmEmailPage />}
          />

          {/* Authenticated application shell */}
          <Route element={<AppShell />}>
            <Route path="/accounts" element={<AccountPage />} />
            <Route path="/dossiers" element={<DossiersPage />} />
            <Route path="/dossiers/new" element={<NewDossierPage />} />
            <Route path="/dossiers/:researchId" element={<DossierPage />} />
            <Route
              path="/dossiers/corpus/:projectId"
              element={<CorpusDossierPage />}
            />
            <Route path="/decision/:source/*" element={<DecisionPage />} />
            <Route path="/statute/*" element={<StatutePage />} />
            <Route path="/coverage" element={<CoveragePage />} />
            <Route path="/billing" element={<BillingPage />} />
            <Route path="/search" element={<LegacySearchRedirect />} />
            <Route
              path="/project/:projectId/selection/:refinementId"
              element={<SelectionPage />}
            />
            <Route path="/project/:projectId/ask" element={<AskPage />} />
            <Route path="/project/:projectId/ask/:ragId" element={<AskPage />} />
            <Route path="/document/:documentId" element={<DocumentPage />} />
          </Route>

          {/* Pages of before the dossiers (Django redirects them too) */}
          <Route path="/research" element={<LegacyResearchRedirect />} />
          <Route
            path="/research/:researchId"
            element={<LegacyResearchDetailRedirect />}
          />
          <Route path="/project/:projectId" element={<LegacyProjectRedirect />} />
          <Route
            path="/running"
            element={<Navigate to={routes.dossiers} replace />}
          />
          <Route
            path="/projects"
            element={<Navigate to={routes.dossiers} replace />}
          />

          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </Suspense>
    </>
  );
}
