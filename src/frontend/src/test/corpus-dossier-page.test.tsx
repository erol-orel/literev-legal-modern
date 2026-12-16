import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  ClusterSummaryItem,
  ProjectOverview,
} from "@/api/project-overview";
import { __setAppContextForTests } from "@/lib/context";
import { CorpusDossierPage } from "@/pages/corpus-dossier-page";
import { fetchBody, fetchCalls, mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

const KEYWORDS =
  "bail, congé, locataire, bailleur, résiliation, loyer, abusif, motif, prolongation, délai";

function cluster(overrides: Partial<ClusterSummaryItem>): ClusterSummaryItem {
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

function overview(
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
    plot: null,
  };
}

function renderProject() {
  return render(
    <TestProviders
      initialEntry="/dossiers/corpus/7/"
      path="/dossiers/corpus/:projectId/"
    >
      <CorpusDossierPage />
    </TestProviders>,
  );
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("CorpusDossierPage cluster cards", () => {
  it("leads with the label and keeps the keywords as secondary text", async () => {
    mockFetch(() => ({
      body: overview([
        cluster({
          label: "Congé abusif du bailleur",
          topic_label: "Congé abusif du bailleur",
          summary_text: "Les décisions examinent la validité du congé.",
        }),
      ]),
    }));

    renderProject();

    expect(
      await screen.findByText("Congé abusif du bailleur"),
    ).toBeInTheDocument();
    expect(screen.getByText(KEYWORDS)).toHaveTextContent(
      `Mots-clés : ${KEYWORDS}`,
    );
    expect(
      screen.getByText("Les décisions examinent la validité du congé."),
    ).toBeInTheDocument();
  });

  it("shows the keywords as the title of a cluster without a label", async () => {
    mockFetch(() => ({ body: overview([cluster({})]) }));

    renderProject();

    expect(await screen.findByText(KEYWORDS)).toBeInTheDocument();
    expect(screen.getAllByText(KEYWORDS)).toHaveLength(1);
    expect(screen.queryByText("Mots-clés :")).not.toBeInTheDocument();
  });

  it("shows the label generated with the summary", async () => {
    const fetchMock = mockFetch((_url, init) => {
      if (init?.method === "POST") {
        return {
          body: {
            detail: "Summary generated.",
            cluster: cluster({
              label: "Kündigung des Mietvertrags",
              topic_label: "Kündigung des Mietvertrags",
              summary_text: "Die Entscheide betreffen Kündigungen.",
            }),
          },
        };
      }
      return { body: overview([cluster({})]) };
    });
    const user = userEvent.setup();

    renderProject();
    await user.click(
      await screen.findByRole("button", { name: /Générer le résumé/ }),
    );

    expect(
      await screen.findByText("Kündigung des Mietvertrags"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Die Entscheide betreffen Kündigungen."),
    ).toBeInTheDocument();
    expect(screen.getByText(KEYWORDS)).toBeInTheDocument();
    expect(fetchCalls(fetchMock)).toContain(
      "POST /api/project/projects/7/clusters/1/summary/",
    );
  });
});

describe("CorpusDossierPage topic filter", () => {
  it("shows the cluster label and sends the keyword value", async () => {
    const value = `1: ${KEYWORDS}`;
    const types: ProjectOverview["filters"]["types"] = [
      {
        input_kind: "select",
        label: "Topic",
        value: "Topic",
        placeholder: "Select a topic",
        options: [
          { label: "1: Congé abusif du bailleur", value, tooltip: KEYWORDS },
        ],
      },
    ];
    const fetchMock = mockFetch((url) => {
      if (url.endsWith("/filters/preview/")) {
        return {
          body: { can_continue: true, filters: {}, number_documents: 4 },
        };
      }
      return { body: overview([cluster({})], types) };
    });
    const user = userEvent.setup();

    renderProject();
    const valueSelect = (await screen.findAllByRole("combobox"))[2];
    await user.click(valueSelect);
    await user.click(
      await screen.findByRole("option", { name: "1: Congé abusif du bailleur" }),
    );
    await user.click(screen.getByRole("button", { name: /Ajouter au groupe/ }));

    expect(
      screen.getByText("Topic: 1: Congé abusif du bailleur"),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Aperçu" }));
    expect(await screen.findByText("4")).toBeInTheDocument();
    const previewIndex = fetchCalls(fetchMock).findIndex((call) =>
      call.endsWith("/filters/preview/"),
    );
    expect(fetchBody(fetchMock, previewIndex)).toEqual({
      filters: { "filter-union-0": { Topic: [value] } },
    });
  });
});

describe("CorpusDossierPage header", () => {
  it("links back to the projects and to the representative decision", async () => {
    mockFetch(() => ({
      body: overview([
        cluster({
          representative_document: {
            id: 41,
            decision_type: "Arrêt",
            procedure_type: "ACJC/12/2024",
            result: "Rejeté",
          },
        }),
      ]),
    }));

    renderProject();

    expect(
      await screen.findByRole("link", { name: /Retour aux dossiers/ }),
    ).toHaveAttribute("href", "/dossiers/");
    expect(screen.getByText("Finished")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /ACJC\/12\/2024/ })).toHaveAttribute(
      "href",
      "/document/41/",
    );
    expect(document.title).toBe("Résiliation de bail · LiteRev Legal");
  });

  it("selects the top documents and opens the « Analyse » tab", async () => {
    mockFetch((_url, init) =>
      init?.method === "POST"
        ? { body: { detail: "ok", urls: { rag: "/project/7/ask/" } } }
        : {
            body: {
              ...overview([cluster({})]),
              project: {
                ...overview([]).project,
                can_ask_top_docs: true,
              },
            },
          },
    );
    const user = userEvent.setup();

    renderProject();
    await user.click(
      await screen.findByRole("button", { name: /Interroger les meilleurs documents/ }),
    );

    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent("/dossiers/corpus/7/?tab=analysis"),
    );
  });

  it("opens the research dossier of a project analysing a research", async () => {
    mockFetch(() => ({
      body: {
        ...overview([cluster({})]),
        project: { ...overview([]).project, research_id: 12 },
      },
    }));

    renderProject();

    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent("/dossiers/12/?tab=caselaw"),
    );
  });

  it("shows the two tabs of a corpus dossier", async () => {
    mockFetch(() => ({ body: overview([cluster({})]) }));

    renderProject();

    expect(
      await screen.findByRole("tab", { name: "Jurisprudence" }),
    ).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Analyse" })).toBeInTheDocument();
  });
});

describe("CorpusDossierPage refinements", () => {
  it("stores the unfiltered refinement under its fixed name", async () => {
    const fetchMock = mockFetch((url, init) =>
      init?.method === "POST" && url.endsWith("/refinements/")
        ? { body: { url: "/project/7/selection/3/" } }
        : { body: overview([cluster({})]) },
    );
    const user = userEvent.setup();

    renderProject();
    await user.click(
      await screen.findByRole("button", { name: /Voir tous les documents/ }),
    );

    expect(await screen.findByTestId("location")).toHaveTextContent(
      "/project/7/selection/3/",
    );
    const postIndex = fetchCalls(fetchMock).findIndex((call) =>
      call.startsWith("POST"),
    );
    expect(fetchBody(fetchMock, postIndex)).toEqual({
      refinement_name: "All documents",
      filters: {},
    });
  });

  it("lists the unfiltered refinement in the viewer's language", async () => {
    mockFetch(() => ({
      body: {
        ...overview([cluster({})]),
        refinements: [
          {
            id: 3,
            name: "All documents",
            owner_name: "Me Rossi",
            can_delete: true,
            filters: {},
            open_url: "/project/7/selection/3/",
          },
          {
            id: 4,
            name: "Congés 2024",
            owner_name: "Me Rossi",
            can_delete: true,
            filters: { "filter-union-0": { Topic: ["1"] } },
            open_url: "/project/7/selection/4/",
          },
        ],
      },
    }));

    renderProject();

    expect(await screen.findByText("Tous les documents")).toBeInTheDocument();
    expect(screen.queryByText("All documents")).not.toBeInTheDocument();
    expect(screen.getByText("Congés 2024")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Supprimer Tous les documents" }),
    ).toBeInTheDocument();
  });
});
