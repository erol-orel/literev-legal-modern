import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { TableSelectionState } from "@/api/table-selection";
import { __setAppContextForTests } from "@/lib/context";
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
