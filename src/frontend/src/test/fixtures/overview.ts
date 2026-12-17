import type {
  ClusterSummaryItem,
  ProjectOverview,
} from "@/api/project-overview";

/** Project overviews for the theme pages: a finished project 7, its
 * themes and, in `mapped`, three decisions on the map in two themes. */

export const KEYWORDS =
  "bail, congé, locataire, bailleur, résiliation, loyer, abusif, motif, prolongation, délai";

export function cluster(overrides: Partial<ClusterSummaryItem>): ClusterSummaryItem {
  return {
    cluster_id: 1,
    cluster_order: 1,
    topic: `${KEYWORDS}, logement`,
    label: "",
    keywords: KEYWORDS,
    topic_label: KEYWORDS,
    topic_color: "#ff00ff",
    summary_text: "",
    total_documents: 12,
    representative_document: null,
    ...overrides,
  };
}

export function overview(
  clusters: ClusterSummaryItem[],
  types: ProjectOverview["filters"]["types"] = [],
): ProjectOverview {
  return {
    project: {
      id: 7,
      name: "Résiliation de bail",
      query: "bail and congé",
      natural_language_query: "",
      step: "",
      step_label: "Finished",
      is_running: false,
      is_finish: true,
      is_shared: false,
      can_delete: true,
      can_ask_top_docs: false,
      progress: {} as ProjectOverview["project"]["progress"],
      processed_documents: 12,
      total_documents: 12,
      creation_date: "2026-11-01",
      range_begin_date: "2020-01-01",
      range_end_date: "2026-01-01",
      selected_indices: ["chambre_civile", "bundesgericht"],
      research_id: null,
    },
    cluster_summaries: clusters,
    refinements: [],
    filters: { refinement_limit: 5, refinement_count: 0, types },
    no_clusters: false,
    map: [],
  };
}

export function point(id: number, clusterId: number, x: number) {
  return {
    document_id: id,
    x,
    y: x,
    cluster_id: clusterId,
    source: "atf",
    record_key: `k${id}`,
    citation: `ATF 146 IV ${id}`,
    language: "fr",
    year: 2020,
  };
}

export function mapped(): ProjectOverview {
  return {
    ...overview([
      cluster({
        label: "Résiliation abusive",
        topic_label: "Résiliation abusive",
      }),
      cluster({
        cluster_id: 2,
        cluster_order: 2,
        label: "Loyer",
        topic_label: "Loyer",
      }),
    ]),
    map: [point(11, 1, 0), point(12, 1, 0.1), point(13, 2, 5)],
  };
}
