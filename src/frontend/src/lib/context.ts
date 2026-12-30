/**
 * Django-injected bootstrap context. The server renders a
 * `<script id="context-data" type="application/json">…</script>` block into the
 * shell; this module reads it once, fills in defaults for anything the server
 * omits, and hands the app a fully-typed, stable object.
 *
 * Keeping the defaults here means the SPA still runs (dev server, tests, or a
 * shell that predates a given key) without every consumer guarding for
 * `undefined`.
 */

/**
 * API endpoint bases. `*Base` values are prefixes callers append ids/paths
 * to. Page paths are not here: `routes.ts` lists them.
 */
export interface ApiUrls {
  /** django-allauth's headless API for browsers (`api/auth.ts`). */
  authBase: string;
  searchConvertQuery: string;
  searchPreview: string;
  /** Sources with their size and latest decision date. */
  searchSources: string;
  runningProjects: string;
  historicalProjects: string;
  historicalDeleteAll: string;
  projectApiBase: string;
  documentContentBase: string;
  documentHighlightedBase: string;
  tableSelectionBase: string;
  ragContextBase: string;
  ragDeleteBase: string;
  ragStatusBase: string;
  ragCreateBase: string;
  ragReportBase: string;
  ragDocumentsBase: string;
  researchBase: string;
  decisionsBase: string;
  statutesBase: string;
  /** The user's credits; `checkout/` and `portal/` under it. */
  billing: string;
}

/**
 * Level of a source (`literev.libs.sources.SourceLevel`): a court level, or
 * `administrative` (governments and administrative authorities) and
 * `arbitration` (private tribunals), whose decisions are practice, not
 * case law.
 */
export type SourceLevel =
  | "federal"
  | "cantonal"
  | "international"
  | "administrative"
  | "arbitration";

/** A selectable source: one court or authority, i.e. one Elasticsearch index. */
export interface Source {
  value: string;
  label: string;
  level: SourceLevel;
  /** Two-letter canton code; `CH` when federal, empty when international or arbitral. */
  canton: string;
  /** Languages of its decisions (`fr`, `de`, `it`): a Boolean query must cover them. */
  languages: string[];
  /** Whether the source's index exists in this deployment. */
  available: boolean;
}

export interface SearchConfig {
  sources: Source[];
}

export interface User {
  email: string;
  isAuthenticated: boolean;
}

/** Account settings of the deployment. */
export interface AuthConfig {
  /** Whether new accounts can be created. */
  signupOpen: boolean;
  /** Whether a code is needed to; without one, the new user pays. */
  signupCodeRequired: boolean;
}

/** Paid access (`docs/billing.md`). */
export interface BillingConfig {
  /** Whether this user pays: the « Abonnement » page is theirs alone. */
  billed: boolean;
  /** Free researches a new user gets; 0 when there are none. */
  trialResearches: number;
}

/** Who answers for the site; empty lines are left out. */
export interface LegalIdentity {
  name: string;
  address: string;
  email: string;
  uid: string;
}

/** A Django message (sign-in, sign-out, …) to show once as a toast. */
export interface ServerMessage {
  /** Django's level tag: `debug`, `info`, `success`, `warning` or `error`. */
  level: string;
  text: string;
}

export interface AppContext {
  appVersion: string;
  /** Messages Django queued for this page load; shown once. */
  messages: ServerMessage[];
  auth: AuthConfig;
  billing: BillingConfig;
  legal: LegalIdentity;
  api: ApiUrls;
  search: SearchConfig;
  user: User;
}

const DEFAULT_CONTEXT: AppContext = {
  appVersion: "",
  messages: [],
  auth: {
    signupOpen: false,
    signupCodeRequired: true,
  },
  billing: {
    billed: false,
    trialResearches: 0,
  },
  legal: { name: "", address: "", email: "info@literev.com", uid: "" },
  api: {
    authBase: "/_allauth/browser/v1/",
    searchConvertQuery: "/api/project/search/convert-query/",
    searchPreview: "/api/project/search/preview/",
    searchSources: "/api/project/search/sources/",
    runningProjects: "/api/project/running/",
    historicalProjects: "/api/project/historical/",
    historicalDeleteAll: "/api/project/historical/delete-all/",
    projectApiBase: "/api/project/projects/",
    documentContentBase: "/api/project/documents/",
    documentHighlightedBase: "/api/project/documents/rag/",
    tableSelectionBase: "/api/project/tableselect/",
    ragContextBase: "/api/project/rag/",
    ragDeleteBase: "/api/project/rag/",
    ragStatusBase: "/api/project-rags-by-project/",
    ragCreateBase: "/api/project-rags-by-project/",
    ragReportBase: "/api/project/rag/",
    ragDocumentsBase: "/api/project/project-documents-rag/",
    researchBase: "/api/project/research/",
    decisionsBase: "/api/project/decisions/",
    statutesBase: "/api/project/statutes/",
    billing: "/api/project/billing/",
  },
  search: {
    sources: [],
  },
  user: {
    email: "",
    isAuthenticated: false,
  },
};

/** A partial context (e.g. what the server injects, or a test override). */
type PartialContext = {
  [K in keyof AppContext]?: AppContext[K] extends unknown[]
    ? AppContext[K]
    : Partial<AppContext[K]>;
};

/** Deep-merge a partial over the defaults, one nested level per top-level key. */
function normalizeContext(
  partial: PartialContext | null | undefined,
): AppContext {
  const source = partial ?? {};
  return {
    ...DEFAULT_CONTEXT,
    ...source,
    messages: source.messages ?? DEFAULT_CONTEXT.messages,
    auth: { ...DEFAULT_CONTEXT.auth, ...source.auth },
    billing: { ...DEFAULT_CONTEXT.billing, ...source.billing },
    legal: { ...DEFAULT_CONTEXT.legal, ...source.legal },
    api: { ...DEFAULT_CONTEXT.api, ...source.api },
    search: { ...DEFAULT_CONTEXT.search, ...source.search },
    user: { ...DEFAULT_CONTEXT.user, ...source.user },
  };
}

function readFromDom(): AppContext {
  const element = document.getElementById("context-data");
  if (!element?.textContent) {
    return normalizeContext(null);
  }
  try {
    return normalizeContext(JSON.parse(element.textContent) as PartialContext);
  } catch {
    return normalizeContext(null);
  }
}

let cached: AppContext | null = null;
let testOverride: AppContext | null = null;

/**
 * The resolved bootstrap context. Read once from the DOM and memoized, so every
 * `useAppContext()` call across the tree sees the same object.
 */
export function getAppContext(): AppContext {
  if (testOverride) {
    return testOverride;
  }
  if (!cached) {
    cached = readFromDom();
  }
  return cached;
}

/**
 * Test hook: install a partial context (merged over defaults) or pass `null` to
 * clear the override and the DOM cache. Not used by production code.
 */
export function __setAppContextForTests(partial: PartialContext | null): void {
  cached = null;
  testOverride = partial ? normalizeContext(partial) : null;
}
