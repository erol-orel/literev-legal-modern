import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { __setAppContextForTests } from "@/lib/context";
import { createQueryClient } from "@/lib/query";
import { CorpusDossierPage } from "@/pages/corpus-dossier-page";
import { fetchBody, fetchCalls, mockFetch } from "@/test/mock-fetch";
import { cluster, KEYWORDS, mapped, overview } from "@/test/fixtures/overview";
import type { ProjectOverview } from "@/api/project-overview";
import { TestProviders } from "@/test/research-test-utils";

/** The questions context of project 7 (none asked), for « Interroger ». */
const RAG_CONTEXT = {
  project: { id: 7, name: "Résiliation de bail", natural_language_query: "" },
  current: null,
  history: [],
  documents_ids: [],
  number_documents: 0,
  refinement: { id: null, iteration_id: null },
};

function renderProject(initialEntry = "/dossiers/corpus/7/") {
  return render(
    <TestProviders
      initialEntry={initialEntry}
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

const ragContext = (over = {}) => ({ ...RAG_CONTEXT, ...over });

describe("CorpusDossierPage questions and failures", () => {
  it("hands the best documents to the composer it opens", async () => {
    let selected = false;
    const user = userEvent.setup();
    const overview = { ...mapped(), project: { ...mapped().project, can_ask_top_docs: true } };
    const fetch = mockFetch((url, init) => {
      if (init?.method === "POST") { selected = true; return { body: { detail: "", urls: { rag: "/project/7/ask/" } } }; }
      if (url.includes("/context/")) return { body: selected ? ragContext({ documents_ids: [11, 12], number_documents: 2 }) : ragContext() };
      return { body: overview };
    });
    render(<TestProviders client={createQueryClient()} initialEntry="/dossiers/corpus/7/" path="/dossiers/corpus/:projectId/"><CorpusDossierPage /></TestProviders>);
    await waitFor(() => expect(fetchCalls(fetch).some((c) => c.includes("/context/"))).toBe(true));
    await user.click(screen.getAllByRole("button").find((b) => /meilleurs documents/i.test(b.textContent ?? ""))!);
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("tab=ask"));
    await new Promise((r) => setTimeout(r, 500));
    expect(screen.queryByText(/Aucun(e)? (document|décision) sélectionnée?/)).not.toBeInTheDocument();
  });

  it("keeps the project on screen when a refresh fails, and says so", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const base = overview([]);
    let calls = 0;
    mockFetch((url) => {
      if (url.includes("/context/")) return { body: RAG_CONTEXT };
      calls += 1;
      return calls === 1
        ? {
            body: {
              ...base,
              project: { ...base.project, is_finish: false, step: "themes" },
            },
          }
        : { status: 404, body: { detail: "Not found." } };
    });
    renderProject();
    await screen.findByRole("heading", { level: 1, name: "Résiliation de bail" });
    await act(() => vi.advanceTimersByTimeAsync(9_000));
    expect(
      await screen.findByText("Les données ci-dessous ne sont peut-être plus à jour"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "Résiliation de bail" }),
    ).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("says a failed project failed, without a spinner that never ends", async () => {
    const base = overview([]);
    mockFetch(() => ({
      body: {
        ...base,
        project: { ...base.project, is_finish: false, step: "failed" },
      },
    }));
    renderProject();
    expect(
      await screen.findByText("La préparation de ce projet a échoué", {
        selector: "p",
      }),
    ).toBeInTheDocument();
    expect(screen.queryByText("En préparation")).toBeNull();
  });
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
      await screen.findByRole("option", {
        name: "1: Congé abusif du bailleur",
      }),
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
    // The step is worded in the user's language, not the server's.
    expect(screen.getByText("Terminé")).toBeInTheDocument();
    expect(screen.queryByText("Finished")).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /ACJC\/12\/2024/ }),
    ).toHaveAttribute("href", "/document/41/");
    expect(document.title).toBe("Résiliation de bail · LiteRev Legal");
  });

  it("selects the top documents and opens « Interroger »", async () => {
    mockFetch((url, init) =>
      init?.method === "POST"
        ? { body: { detail: "ok", urls: { rag: "/project/7/ask/" } } }
        : url.includes("/context/")
        ? { body: RAG_CONTEXT }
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
      await screen.findByRole("button", {
        name: /Interroger les meilleurs documents/,
      }),
    );

    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent(
        "/dossiers/corpus/7/?tab=ask",
      ),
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
      expect(screen.getByTestId("location")).toHaveTextContent(
        "/dossiers/12/?tab=themes",
      ),
    );
  });

  it("shows the two steps of a corpus dossier and their state", async () => {
    mockFetch(() => ({ body: overview([cluster({})]) }));

    renderProject();

    const steps = await screen.findByRole("navigation", {
      name: "Étapes du dossier",
    });
    const themes = within(steps).getByRole("button", { name: /Thèmes/ });
    expect(themes).toHaveAttribute("aria-current", "step");
    expect(themes).toHaveTextContent("1 thème");
    const ask = within(steps).getByRole("button", { name: /Interroger/ });
    expect(ask).not.toHaveAttribute("aria-disabled");
    expect(within(steps).getAllByRole("button")).toHaveLength(2);
  });

  it("says the themes are being prepared and keeps « Interroger » closed", async () => {
    const running = overview([]);
    mockFetch(() => ({
      body: {
        ...running,
        project: { ...running.project, is_finish: false, is_running: true },
      },
    }));
    const user = userEvent.setup();

    renderProject();

    const steps = await screen.findByRole("navigation", {
      name: "Étapes du dossier",
    });
    expect(
      within(steps).getByRole("button", { name: /Thèmes/ }),
    ).toHaveTextContent("En préparation");
    const ask = within(steps).getByRole("button", { name: /Interroger/ });
    expect(ask).toHaveAttribute("aria-disabled", "true");
    expect(ask).toHaveAccessibleDescription(
      "Disponible quand les thèmes sont prêts.",
    );
    await user.click(ask);
    expect(screen.getByTestId("location")).toHaveTextContent(
      /^\/dossiers\/corpus\/7\/$/,
    );
  });

  it("opens « Interroger » from a link of before (?tab=analysis)", async () => {
    mockFetch((url) => ({
      body: url.includes("/context/") ? RAG_CONTEXT : overview([cluster({})]),
    }));

    renderProject("/dossiers/corpus/7/?tab=analysis");

    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent(
        "/dossiers/corpus/7/?tab=ask",
      ),
    );
    expect(
      within(
        await screen.findByRole("navigation", { name: "Étapes du dossier" }),
      ).getByRole("button", { name: /Interroger/ }),
    ).toHaveAttribute("aria-current", "step");
  });

  it("goes from the themes to « Interroger » by the hint under them", async () => {
    mockFetch((url) => ({
      body: url.includes("/context/") ? RAG_CONTEXT : overview([cluster({})]),
    }));
    const user = userEvent.setup();

    renderProject();
    await user.click(
      await screen.findByRole("button", { name: /Interroger les décisions/ }),
    );
    expect(screen.getByTestId("location")).toHaveTextContent(
      "/dossiers/corpus/7/?tab=ask",
    );
  });
});

describe("CorpusDossierPage questions to a theme or to neighbours", () => {
  it("asks a theme from its card, over that theme's decisions", async () => {
    const fetch = mockFetch((url, init) =>
      init?.method === "POST"
        ? { body: { id: 40, project: 7, query: "q", status: "in_progress" } }
        : url.includes("/context/")
        ? { body: RAG_CONTEXT }
        : { body: mapped() },
    );
    const user = userEvent.setup();

    renderProject();
    const askButtons = await screen.findAllByRole("button", {
      name: "Interroger ce thème",
    });
    await user.click(askButtons[0]);
    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent(
        "/dossiers/corpus/7/?tab=ask&scope=theme%3A1",
      ),
    );
    expect(
      await screen.findByText(/Thème « Résiliation abusive » \(2\)/),
    ).toBeInTheDocument();

    await user.type(
      screen.getByPlaceholderText(/Le bailleur peut-il/),
      "Le congé était-il abusif ?",
    );
    await user.click(
      screen.getByRole("button", { name: /^Interroger$|^Poser/ }),
    );
    await waitFor(() =>
      expect(fetch.mock.calls.some(([, init]) => init?.method === "POST")).toBe(
        true,
      ),
    );
    const index = fetch.mock.calls.findIndex(
      ([, init]) => init?.method === "POST",
    );
    expect(fetchBody(fetch, index)).toMatchObject({
      documents_ids: [11, 12],
    });
  });

  it("shows a decision's neighbours on the map and asks them", async () => {
    mockFetch((url) =>
      url.includes("/neighbours/11/")
        ? {
            body: {
              document_id: 11,
              neighbours: [
                {
                  document_id: 12,
                  source: "atf",
                  record_key: "k12",
                  citation: "ATF 146 IV 12",
                  year: 2020,
                  similarity: 0.9,
                },
              ],
            },
          }
        : url.includes("/context/")
        ? { body: RAG_CONTEXT }
        : { body: mapped() },
    );
    const user = userEvent.setup();

    renderProject();
    const map = await screen.findByRole("group", {
      name: "Carte de 3 décisions en 2 thèmes",
    });
    await user.click(map.querySelectorAll("circle")[0]);

    const region = await screen.findByRole("region", {
      name: "ATF 146 IV 11 · 2020",
    });
    expect(
      await within(region).findByRole("link", { name: "ATF 146 IV 12 · 2020" }),
    ).toHaveAttribute("href", "/document/12/");
    await user.click(
      within(region).getByRole("button", {
        name: "Interroger avec ses voisines",
      }),
    );
    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent(
        "scope=near%3A11",
      ),
    );
    expect(
      await screen.findByText(/ATF 146 IV 11 et ses voisines \(2\)/),
    ).toBeInTheDocument();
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

describe("CorpusDossierPage previous questions", () => {
  it("offers deletion only of the questions the user may delete", async () => {
    const entry = {
      status: "completed",
      status_display: "Completed",
      valid_answer_count: 3,
      num_documents: 3,
      created_at: "2026-12-20T10:00:00Z",
    };
    mockFetch((url) => ({
      body: url.includes("/context/")
        ? {
            ...RAG_CONTEXT,
            history: [
              {
                ...entry,
                id: 1,
                query: "Question du titulaire",
                can_delete: false,
              },
              { ...entry, id: 2, query: "Ma question", can_delete: true },
            ],
          }
        : overview([cluster({})]),
    }));

    renderProject("/dossiers/corpus/7/?tab=ask");

    expect(
      await screen.findByText("Question du titulaire"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Supprimer Ma question" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Supprimer Question du titulaire" }),
    ).not.toBeInTheDocument();
  });
});
