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

/**
 * The steps of a dossier page (ADR 0010), in the `?tab=` of its URL; the
 * answer when absent. A question to the decisions is asked under the memo
 * (`?ask=decisions`, with `scope=` and `rag=`).
 */
export const DOSSIER_STEPS = [
  "question",
  "decisions",
  "themes",
  "answer",
] as const;
export type DossierStep = (typeof DOSSIER_STEPS)[number];

/** The `?tab=` values of the dossier's tabs before the steps, and their step. */
const OLD_DOSSIER_TABS: Record<string, DossierStep> = {
  sources: "answer",
  caselaw: "decisions",
  analysis: "answer",
  ask: "answer",
};

/** The step a `?tab=` value names (an old tab's too); the answer for anything else. */
export function dossierStep(value: string | null): DossierStep {
  if (value && value in OLD_DOSSIER_TABS) return OLD_DOSSIER_TABS[value];
  return DOSSIER_STEPS.find((step) => step === value) ?? "answer";
}

/**
 * The query string of a dossier link of before the steps, written with the
 * steps (`?tab=sources` is the answer's « Sources » view, `?view=sources`;
 * `?tab=ask` and `analysis` the question to the decisions under the memo,
 * `?ask=decisions`); null when it has no old tab.
 */
export function currentDossierQuery(
  params: URLSearchParams,
): URLSearchParams | null {
  const tab = params.get("tab");
  if (!tab || !(tab in OLD_DOSSIER_TABS)) return null;
  const next = new URLSearchParams(params);
  const step = OLD_DOSSIER_TABS[tab];
  if (step === "answer") next.delete("tab");
  else next.set("tab", step);
  if (tab === "sources") next.set("view", "sources");
  if (tab === "ask" || tab === "analysis") next.set("ask", "decisions");
  return next;
}

/** The steps of a corpus dossier (a keyword-search project, no memo). */
export const CORPUS_STEPS = ["themes", "ask"] as const;
export type CorpusStep = (typeof CORPUS_STEPS)[number];

/** The step a `?tab=` value names in a corpus dossier (`analysis` of before: ask); the themes else. */
export function corpusStep(value: string | null): CorpusStep {
  return value === "ask" || value === "analysis" ? "ask" : "themes";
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
  /** The user's researches left, subscription and offers. */
  billing: "/billing/",
  /** Terms of sale and privacy notice, readable without an account. */
  terms: "/legal/terms/",
  privacy: "/legal/privacy/",

  // Dossiers: one object for a research question (its memo, sources, case
  // law and analysis) or a corpus review of the keyword search.
  dossiers: "/dossiers/",
  /** Start a dossier; `q` pre-fills the question. */
  newDossier: (q?: string) => withQuery("/dossiers/new/", { q }),
  /** A dossier; `step` is the open step (the answer when absent). */
  dossier: (id: number | string, step?: DossierStep) =>
    withQuery(`/dossiers/${id}/`, {
      tab: step === "answer" ? undefined : step,
    }),
  /** A dossier's question to its decisions, under the memo; `rag` the one shown. */
  dossierAsk: (id: number | string, rag?: number | string) =>
    withQuery(`/dossiers/${id}/`, { ask: "decisions", rag }),
  /** A corpus dossier: a keyword-search project (themes, questions). */
  corpusDossier: (
    id: number | string,
    step?: CorpusStep,
    rag?: number | string,
  ) =>
    withQuery(`/dossiers/corpus/${id}/`, {
      tab: step === "themes" ? undefined : step,
      rag,
    }),
  // A case-law decision: `decisionPath` in `api/research.ts`.
  /**
   * A statute article: its text, its commentaries and the decisions
   * applying it. `act` is an abbreviation (`CPP`), an SR number, or a Geneva
   * act's rsGE number; `lang` the article's language (fr, de, it).
   */
  statute: (act: string, article: string, lang?: string) =>
    withQuery(
      `/statute/${encodeURIComponent(act)}/${encodeURIComponent(article)}/`,
      { lang },
    ),
  /** The courts, dates and statutes the search covers. */
  coverage: "/coverage/",

  // Corpus review: Boolean search (the expert keyword search), clustering,
  // questions over a selection. Projects are listed among the dossiers.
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

function decodeSegment(segment: string): string | null {
  try {
    return decodeURIComponent(segment);
  } catch {
    return null;
  }
}

/**
 * Act and article of a statute page path (`/statute/<act>/<article>/`),
 * each segment decoded once: an act written with a plain slash (`LPA/GE`)
 * is accepted too, the article being the last segment.
 */
export function parseStatutePath(
  pathname: string,
): { act: string; article: string } | null {
  const segments = pathname.split("/");
  // ["", "statute", ...act segments, article, ""]
  if (segments[1] !== "statute") return null;
  const rest = segments.slice(2);
  if (rest[rest.length - 1] === "") rest.pop();
  if (rest.length < 2) return null;
  const parts = rest.map(decodeSegment);
  if (parts.some((part) => !part)) return null;
  const article = parts[parts.length - 1] as string;
  const act = parts.slice(0, -1).join("/");
  return { act, article };
}
