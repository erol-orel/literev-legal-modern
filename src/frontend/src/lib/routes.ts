/**
 * Every page of the single-page app, in one place. Django serves the same
 * paths (`literev/urls.py`) so a reload or a shared link opens the page;
 * keep both lists in step. The account pages are among them; django-allauth
 * e-mails links to the password-reset and e-mail confirmation pages
 * (`HEADLESS_FRONTEND_URLS` in the Django settings).
 */

/** Options of the corpus table-selection page, kept in its query string. */
export interface SelectionQuery {
  iteration?: number | string;
  page?: number;
  sort?: string;
}

/** The tabs of a dossier page, in the `?tab=` of its URL. */
export const DOSSIER_TABS = ["answer", "sources", "caselaw", "analysis"] as const;
export type DossierTab = (typeof DOSSIER_TABS)[number];

/** The tab a `?tab=` value names; the answer for anything else. */
export function dossierTab(value: string | null): DossierTab {
  return DOSSIER_TABS.find((tab) => tab === value) ?? "answer";
}

/** The tabs of a corpus dossier (a keyword-search project, no memo). */
export const CORPUS_TABS = ["caselaw", "analysis"] as const;
export type CorpusTab = (typeof CORPUS_TABS)[number];

/** The tab a `?tab=` value names in a corpus dossier; the case law else. */
export function corpusTab(value: string | null): CorpusTab {
  return CORPUS_TABS.find((tab) => tab === value) ?? "caselaw";
}

function withQuery(path: string, query: Record<string, unknown>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

export const routes = {
  home: "/",

  // Account pages (django-allauth's headless API, `api/auth.ts`).
  /** Sign-in; `next` is the page to open afterwards. */
  login: (next?: string) => withQuery("/accounts/login/", { next }),
  signup: "/accounts/signup/",
  passwordReset: "/accounts/password/reset/",
  passwordResetKey: (key: string) =>
    `/accounts/password/reset/key/${encodeURIComponent(key)}/`,
  confirmEmail: (key: string) =>
    `/accounts/confirm-email/${encodeURIComponent(key)}/`,
  /** E-mail addresses, password and two-factor authentication. */
  account: "/accounts/",

  // Dossiers: one object for a research question (its memo, sources, case
  // law and analysis) or a corpus review of the keyword search.
  dossiers: "/dossiers/",
  /** Start a dossier; `q` pre-fills the question. */
  newDossier: (q?: string) => withQuery("/dossiers/new/", { q }),
  /**
   * A dossier; `tab` is the open tab (the answer when absent), `rag` the
   * question of its analysis to show (« Analyse »).
   */
  dossier: (id: number | string, tab?: DossierTab, rag?: number | string) =>
    withQuery(`/dossiers/${id}/`, {
      tab: tab === "answer" ? undefined : tab,
      rag,
    }),
  /** A corpus dossier: a keyword-search project (case law, analysis). */
  corpusDossier: (id: number | string, tab?: CorpusTab, rag?: number | string) =>
    withQuery(`/dossiers/corpus/${id}/`, {
      tab: tab === "caselaw" ? undefined : tab,
      rag,
    }),
  // A case-law decision: `decisionPath` in `api/research.ts`.
  /** The courts, dates and statutes the search covers. */
  coverage: "/coverage/",

  // Corpus review: Boolean search (the expert keyword search), clustering,
  // questions over a selection. Projects are listed among the dossiers.
  newProject: "/search/",
  /** A project's dossier (the corpus dossier, or its research's). */
  project: (id: number | string) => `/dossiers/corpus/${id}/`,
  selection: (
    projectId: number | string,
    refinementId: number | string,
    query: SelectionQuery = {},
  ) =>
    withQuery(`/project/${projectId}/selection/${refinementId}/`, {
      iteration: query.iteration,
      page: query.page,
      sort: query.sort,
    }),
  ask: (projectId: number | string, ragId?: number | string) =>
    ragId === undefined
      ? `/project/${projectId}/ask/`
      : `/project/${projectId}/ask/${ragId}/`,
  /** A decision of a project; `answer` highlights one RAG answer's passages. */
  document: (id: number | string, answer?: number | string) =>
    withQuery(`/document/${id}/`, { answer }),
} as const;
