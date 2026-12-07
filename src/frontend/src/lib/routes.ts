/**
 * Every page of the single-page app, in one place. Django serves the same
 * paths (`literev/urls.py`) so a reload or a shared link opens the page;
 * keep both lists in step. Server-rendered pages (sign-in, sign-out,
 * account security) are not here: Django owns them and sends their URLs in
 * the bootstrap context.
 */

/** Options of the corpus table-selection page, kept in its query string. */
export interface SelectionQuery {
  iteration?: number | string;
  page?: number;
  sort?: string;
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

  // Legal research assistant.
  research: "/research/",
  researchDetail: (id: number | string) => `/research/${id}/`,
  // A case-law decision: `decisionPath` in `api/research.ts`.

  // Corpus review: Boolean search, clustering, questions over a selection.
  newProject: "/search/",
  running: "/running/",
  projects: "/projects/",
  project: (id: number | string) => `/project/${id}/`,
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
