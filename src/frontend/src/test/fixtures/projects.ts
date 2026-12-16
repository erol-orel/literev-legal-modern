/*
 * TEST FIXTURE — corpus analyses (projects) as the running and historical
 * project lists return them, and a fetch handler wrapper that answers those
 * two lists, for the pages that merge them with the research (the dossiers).
 */
import type { ProjectListItem } from "@/api/projects";
import type { MockHandler } from "@/test/mock-fetch";

function project(
  overrides: Partial<ProjectListItem> & Pick<ProjectListItem, "id" | "name">,
): ProjectListItem {
  return {
    query: "détention ET indemnité",
    step: "finished",
    step_label: "Finished",
    is_finish: true,
    is_shared: false,
    can_delete: true,
    can_restart: false,
    can_open_project: true,
    project_url: `/project/${overrides.id}/`,
    progress: { kind: "status", label: "", message: "" },
    processed_documents: 42,
    total_documents: 42,
    creation_date: "2026-11-01T08:00:00Z",
    range_begin_date: "2010-01-01",
    range_end_date: "2026-01-01",
    selected_indices: ["chambre_penale"],
    ...overrides,
  };
}

/** A finished analysis, older than the research fixtures. */
export const finishedProjectFixture = project({
  id: 7,
  name: "Détention provisoire GE 2020-2025",
  creation_date: "2026-11-01T08:00:00Z",
});

/** A running analysis, between the two research fixtures in time. */
export const runningProjectFixture = project({
  id: 8,
  name: "Bail commercial, résiliation",
  query: "bail ET résiliation",
  step: "clustering",
  step_label: "Clustering",
  is_finish: false,
  can_restart: true,
  progress: {
    kind: "progress",
    current: 30,
    max: 100,
    percentage: 30,
    label: "30 %",
    message: "Regroupement des décisions",
  },
  processed_documents: 30,
  total_documents: 100,
  creation_date: "2026-11-30T09:30:00Z",
});

/**
 * Answer the running and historical project lists (with `running` and
 * `finished`, none by default), and hand every other request to `handler`.
 */
export function withProjectLists(
  handler: MockHandler,
  {
    running = [],
    finished = [],
  }: { running?: ProjectListItem[]; finished?: ProjectListItem[] } = {},
): MockHandler {
  return (url, init) => {
    const path = url.split("?")[0];
    if (path === "/api/project/running/") {
      return { body: { projects: running } };
    }
    if (path === "/api/project/historical/") {
      return {
        body: {
          projects: finished,
          query_filter: "",
          sort_type: "more_documents_first",
        },
      };
    }
    return handler(url, init);
  };
}
