import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { TableSelectionState } from "@/api/table-selection";
import { __setAppContextForTests } from "@/lib/context";
import { createQueryClient } from "@/lib/query";
import { routes } from "@/lib/routes";
import { SelectionPage } from "@/pages/selection-page";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

function state(overrides: Partial<TableSelectionState> = {}): TableSelectionState {
  return {
    canonical_url: routes.selection(3, 5, {
      iteration: 9,
      page: 1,
      sort: "-decision_date",
    }),
    processing_filters: false,
    project: {
      name: "Résiliation de bail",
      creation_date: "2026-11-01",
      query: "bail and congé",
      range_begin_date: "2020-01-01",
      range_end_date: "2026-01-01",
      processed_documents: 24,
      can_iterate: true,
    },
    counts: { initial: 24, neighbour: 0, chosen: 0 },
    filters: {
      groups: [
        [
          { label: "Topic", value: "2", hint: "bail, congé, loyer" },
          { label: "Decision number", value: "ACJC/12/2024" },
        ],
        [{ label: "Topic", value: "Unclassified décisions" }],
      ],
      excluded: [{ label: "Decision year", value: "2019" }],
    },
    current_iteration_id: 9,
    iterations: [
      {
        id: 9,
        step: 1,
        documents: 24,
        is_active: true,
        is_parent: false,
        is_root: true,
      },
    ],
    table: {
      rows: [
        {
          id: 70,
          is_check: null,
          is_initial: true,
          procedure_type: "ACJC/12/2024",
          content_url: "/document/41/",
          decision_type: "Arrêt",
          decision_date: "2024-02-01",
          result: "Rejeté",
          standards: "CO.271",
          sample_document: "Le bailleur a résilié le bail",
        },
      ],
      sort_by: "-decision_date",
      sort_options: [{ value: "-decision_date", label: "Plus récentes d’abord" }],
      current_page: 1,
      total_pages: 1,
      has_es_scores: false,
      has_hdbscan_scores: false,
    },
    ...overrides,
  };
}

function renderSelection(entry: string) {
  return render(
    <TestProviders
      initialEntry={entry}
      path="/project/:projectId/selection/:refinementId/"
    >
      <SelectionPage />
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

describe("SelectionPage", () => {
  it("reads iteration, page and sort from the query string", async () => {
    const fetchMock = mockFetch(() => ({ body: state() }));

    renderSelection("/project/3/selection/5/?iteration=9&page=1&sort=-decision_date");

    expect(await screen.findByText("ACJC/12/2024", { selector: "a *, a" })).toBeInTheDocument();
    expect(fetchCalls(fetchMock)[0]).toBe(
      "GET /api/project/tableselect/3/5/state/?iteration_id=9&page=1&order_by=-decision_date",
    );
    // Already on the canonical page: no redirect.
    expect(screen.getByTestId("location")).toHaveTextContent(
      "/project/3/selection/5/?iteration=9&page=1&sort=-decision_date",
    );
    expect(screen.getByRole("link", { name: /ACJC\/12\/2024/ })).toHaveAttribute(
      "href",
      "/document/41/",
    );
    // The action bar is shown above and below the table.
    for (const link of screen.getAllByRole("link", { name: /Retour au dossier/ })) {
      expect(link).toHaveAttribute("href", "/dossiers/corpus/3/");
    }
    expect(screen.getByText("Normes :")).toBeInTheDocument();
    // The steps and the action are worded for a lawyer, not as iterations.
    expect(screen.getByText("Étape 1 · 24 décisions")).toBeInTheDocument();
    expect(
      screen.getAllByRole("button", { name: "Élargir aux décisions proches" }),
    ).not.toHaveLength(0);
    expect(screen.getByText("Extrait :")).toBeInTheDocument();
    expect(document.title).toBe(
      "Résiliation de bail · Sélection · LiteRev Legal",
    );
  });

  it("goes to the canonical page the server resolved", async () => {
    mockFetch(() => ({ body: state() }));

    renderSelection("/project/3/selection/5/");

    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent(
        "/project/3/selection/5/?iteration=9&page=1&sort=-decision_date",
      ),
    );
  });

  it("shows the refinement criteria as text", async () => {
    mockFetch(() => ({ body: state() }));

    renderSelection("/project/3/selection/5/?iteration=9&page=1&sort=-decision_date");

    expect(await screen.findByText("Critères d’affinage")).toBeInTheDocument();
    expect(screen.getByText("2")).toHaveAttribute("title", "bail, congé, loyer");
    expect(screen.getByText("ACJC/12/2024", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("Unclassified décisions")).toBeInTheDocument();
    expect(screen.getByText("Exclus")).toBeInTheDocument();
    expect(screen.getByText("2019")).toBeInTheDocument();
  });

  it("keeps the sort order in the query string when sorting", async () => {
    const fetchMock = mockFetch((_url, init) =>
      init?.method === "PUT" ? { body: { detail: "ok" } } : { body: state() },
    );
    const user = userEvent.setup();

    renderSelection("/project/3/selection/5/?iteration=9&page=1&sort=-decision_date");
    await user.click(await screen.findByRole("button", { name: "Appliquer" }));

    await waitFor(() =>
      expect(fetchCalls(fetchMock)).toContain(
        "PUT /api/project/tableselect/3/5/selection/",
      ),
    );
    expect(screen.getByTestId("location")).toHaveTextContent(
      "/project/3/selection/5/?iteration=9&page=1&sort=-decision_date",
    );
  });
});

describe("SelectionPage and the cache", () => {
  const row = (id: number, check: unknown) => ({ id, is_check: check, is_initial: true, procedure_type: `DOC/${id}`, content_url: `/document/${id}/`, decision_type: "", decision_date: "2024-02-01", result: "", standards: "", sample_document: "x" });
  const stateOf = (iteration: number, page: number, rows: unknown[], over = {}) => ({
    canonical_url: routes.selection(3, 5, { iteration, page, sort: "es_score" }), processing_filters: false,
    project: { name: "P", creation_date: "2026-11-01", query: "q", range_begin_date: "2020-01-01", range_end_date: "2026-01-01", processed_documents: 2, can_iterate: true },
    counts: { initial: 2, neighbour: 0, chosen: 0 }, filters: { groups: [], excluded: [] }, current_iteration_id: iteration,
    iterations: [{ id: iteration, step: iteration, documents: 2, is_active: true, is_parent: false, is_root: true }],
    table: { rows, sort_by: "es_score", sort_options: [{ value: "es_score", label: "Score" }], current_page: page, total_pages: 2, has_es_scores: false, has_hdbscan_scores: false }, ...over,
  });
  const selection = (entry: string) =>
    render(<TestProviders client={createQueryClient()} initialEntry={entry} path="/project/:projectId/selection/:refinementId/"><SelectionPage /></TestProviders>);

  it("keeps a verdict when the lawyer comes back to the page", async () => {
    const user = userEvent.setup();
    let saved: unknown = null;
    const bodies: string[] = [];
    mockFetch((url, init) => {
      if (init?.method && init.method !== "GET") {
        const body = String(init.body); bodies.push(body);
        const p = JSON.parse(body);
        if (JSON.stringify(p).includes("70")) saved = JSON.stringify(p.selected_documents ?? p.selection?.selected_documents ?? "").includes("70");
        return { body: { detail: "" } };
      }
      const page = Number(new URL(url, "http://x").searchParams.get("page"));
      return { body: stateOf(9, page, [page === 2 ? row(71, null) : row(70, saved)]) };
    });
    selection("/project/3/selection/5/?iteration=9&page=1&sort=es_score");
    await screen.findByText("DOC/70");
    await user.click(screen.getAllByRole("radio")[0]);
    expect(screen.getAllByRole("radio")[0]).toHaveAttribute("aria-checked", "true");
    await user.click(screen.getAllByRole("button", { name: /Suivant/ })[0]);
    await screen.findByText("DOC/71");
    expect(bodies.length).toBe(1);
    await user.click(screen.getAllByRole("button", { name: /Précédent/ })[0]);
    await screen.findByText("DOC/70");
    await new Promise((r) => setTimeout(r, 300));
    // Leaving again then writes the old verdict over the saved one.
    await user.click(screen.getAllByRole("button", { name: /Suivant/ })[0]);
    await screen.findByText("DOC/71");
    await user.click(screen.getAllByRole("button", { name: /Précédent/ })[0]);
    await screen.findByText("DOC/70");
    expect(screen.getAllByRole("radio")[0]).toHaveAttribute("aria-checked", "true");
  }, 15000);

  it("opens the new iteration after « Élargir »", async () => {
    const user = userEvent.setup();
    let iteration = 9;
    mockFetch((url, init) => {
      if (init?.method === "POST" && url.includes("iterate")) { iteration = 10; return { body: { detail: "", url: "/project/3/selection/5/" } }; }
      const asked = Number(new URL(url, "http://x").searchParams.get("iteration_id")) || iteration;
      return { body: stateOf(asked, 1, [row(asked === 10 ? 80 : 70, null)]) };
    });
    selection("/project/3/selection/5/");
    await screen.findByText("DOC/70");
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("iteration=9"));
    await user.click((await screen.findAllByRole("button", { name: /Élargir aux décisions proches/ }))[0]);
    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent("iteration=10"),
    );
    expect(await screen.findByText("DOC/80")).toBeInTheDocument();
  }, 15000);

  it("saves the verdicts before going back to the project", async () => {
    const user = userEvent.setup();
    const fetchMock = mockFetch((_url, init) =>
      init?.method && init.method !== "GET"
        ? { body: { detail: "" } }
        : { body: stateOf(9, 1, [row(70, null)]) },
    );
    selection("/project/3/selection/5/?iteration=9&page=1&sort=es_score");
    await screen.findByText("DOC/70");
    await user.click(screen.getAllByRole("radio")[0]);
    await user.click(screen.getAllByRole("link", { name: /Retour/ })[0]);
    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent(
        "/dossiers/corpus/3/",
      ),
    );
    expect(
      fetchCalls(fetchMock).filter((call) => !call.startsWith("GET")),
    ).toHaveLength(1);
  });
});
