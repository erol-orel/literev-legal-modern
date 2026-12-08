import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router";

import { ServerMessages } from "@/components/common/server-messages";
import { AppShell } from "@/components/layout/app-shell";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { routes } from "@/lib/routes";

/**
 * Route-level code splitting: each page is its own async chunk so the initial
 * load ships only the shell + the landing/search entry point. React Router
 * treats trailing slashes as optional, matching Django's slash-terminated URLs.
 * Pages use named exports, so we map them onto the default export `lazy` wants.
 */
const LandingPage = lazy(() =>
  import("@/pages/landing-page").then((m) => ({ default: m.LandingPage })),
);
const SearchPage = lazy(() =>
  import("@/pages/search-page").then((m) => ({ default: m.SearchPage })),
);
const RunningPage = lazy(() =>
  import("@/pages/running-page").then((m) => ({ default: m.RunningPage })),
);
const ProjectsPage = lazy(() =>
  import("@/pages/projects-page").then((m) => ({ default: m.ProjectsPage })),
);
const ProjectPage = lazy(() =>
  import("@/pages/project-page").then((m) => ({ default: m.ProjectPage })),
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
const ResearchPage = lazy(() =>
  import("@/pages/research-page").then((m) => ({ default: m.ResearchPage })),
);
const ResearchDetailPage = lazy(() =>
  import("@/pages/research-detail-page").then((m) => ({
    default: m.ResearchDetailPage,
  })),
);
const DecisionPage = lazy(() =>
  import("@/pages/decision-page").then((m) => ({ default: m.DecisionPage })),
);

/** Centered fallback while a route chunk is fetched. */
function RouteFallback() {
  return (
    <div
      className="flex min-h-[40vh] items-center justify-center"
      role="status"
      aria-live="polite"
    >
      <Spinner className="size-6 text-muted-foreground" />
      <span className="sr-only">Loading…</span>
    </div>
  );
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
                <Navigate to={routes.research} replace />
              ) : (
                <LandingPage />
              )
            }
          />

          {/* Authenticated application shell */}
          <Route element={<AppShell />}>
            <Route path="/research" element={<ResearchPage />} />
            <Route
              path="/research/:researchId"
              element={<ResearchDetailPage />}
            />
            <Route path="/decision/:source/*" element={<DecisionPage />} />
            <Route path="/search" element={<SearchPage />} />
            <Route path="/running" element={<RunningPage />} />
            <Route path="/projects" element={<ProjectsPage />} />
            <Route path="/project/:projectId" element={<ProjectPage />} />
            <Route
              path="/project/:projectId/selection/:refinementId"
              element={<SelectionPage />}
            />
            <Route path="/project/:projectId/ask" element={<AskPage />} />
            <Route path="/project/:projectId/ask/:ragId" element={<AskPage />} />
            <Route path="/document/:documentId" element={<DocumentPage />} />
          </Route>

          <Route path="*" element={<Navigate to={routes.home} replace />} />
        </Routes>
      </Suspense>
    </>
  );
}
