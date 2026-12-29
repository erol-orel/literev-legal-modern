import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AskPanel } from "@/components/rag/ask-panel";
import { __setAppContextForTests } from "@/lib/context";
import { createQueryClient } from "@/lib/query";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

const RUNNING = {
  id: 5,
  query: "Le congé est-il abusif ?",
  status: "questioning_documents",
  status_display: "Questioning documents",
};

const CONTEXT = {
  project: { id: 7, name: "Bail", natural_language_query: "" },
  current: RUNNING,
  history: [
    {
      ...RUNNING,
      valid_answer_count: 0,
      num_documents: 3,
      created_at: "2026-12-01T08:00:00Z",
    },
  ],
  documents_ids: [1, 2, 3],
  number_documents: 3,
  refinement: { id: null, iteration_id: null },
};

const STATUS = "GET /api/project-rags-by-project/7/5/";

function renderPanel(onOpenRag = vi.fn()) {
  render(
    <TestProviders>
      <AskPanel
        projectId="7"
        ragId="5"
        ragHref={(id) => `/project/7/ask/${id}/`}
        onOpenRag={onOpenRag}
      />
    </TestProviders>,
  );
  return onOpenRag;
}

beforeEach(() => {
  __setAppContextForTests({});
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("AskPanel status polling", () => {
  it("stops polling a deleted question and says so instead of spinning", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let statusReads = 0;
    const fetch = mockFetch((url) => {
      if (url.includes("/context/")) return { body: CONTEXT };
      if (url.startsWith("/api/project-rags-by-project/7/5/")) {
        statusReads += 1;
        return statusReads === 1
          ? { body: RUNNING }
          : { status: 404, body: { detail: "Not found." } };
      }
      return { status: 404, body: {} };
    });
    const onOpenRag = renderPanel();

    expect(
      await screen.findByText("Cette question n’existe plus", undefined, {
        timeout: 4000,
      }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Analyse de/)).not.toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(fetchCalls(fetch).filter((call) => call === STATUS)).toHaveLength(2);

    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(
      screen.getByRole("button", { name: "Retour aux questions" }),
    );
    expect(onOpenRag).toHaveBeenCalledWith(undefined);
  });

  it("shows a readable message and a retry for any other failure", async () => {
    let statusReads = 0;
    mockFetch((url) => {
      if (url.includes("/context/")) return { body: CONTEXT };
      statusReads += 1;
      return statusReads === 1
        ? { status: 502, body: "<html><h1>Bad gateway</h1></html>" }
        : { body: RUNNING };
    });
    renderPanel();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "L’avancement de la question n’a pas pu être lu",
    );
    expect(alert).toHaveTextContent("erreur 502");
    expect(alert).not.toHaveTextContent("<h1>");

    await userEvent.click(screen.getByRole("button", { name: /Réessayer/ }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });
});

const current = (over = {}) => ({
  id: 5, query: "Congé abusif ?", status: "questioning_documents", status_display: "Questioning documents", summary_text: "",
  considerations: [], regle_droit: "", key_elements: [], law_articles: [], show_closed_stats: false,
  counts: { oui: 0, non: 0, peut_etre: 0, mixte: 0 }, percentages: { oui: 0, non: 0, peut_etre: 0, mixte: 0 },
  has_section_ans: false, has_confidence_score: false, valid_answer_count: 0, num_documents: 12, ...over,
});
const context = (over = {}) => ({ project: { id: 7, name: "Bail", natural_language_query: "" }, current: null, history: [], documents_ids: [], number_documents: 0, refinement: { id: null, iteration_id: null }, ...over });
/** The panel on question 5, with the app's own query defaults. */
const renderLive = () =>
  render(
    <TestProviders client={createQueryClient()}>
      <AskPanel
        projectId="7"
        ragId="5"
        ragHref={(id) => `/project/7/ask/${id}/`}
        onOpenRag={vi.fn()}
      />
    </TestProviders>,
  );

describe("AskPanel results", () => {
  it("shows the summary of a question that ends on screen", async () => {
    let done = false;
    let reads = 0;
    const fetch = mockFetch((url) => {
      if (url.includes("/context/")) return { body: context({ documents_ids: [1], number_documents: 1, current: done ? current({ status: "completed", summary_text: "Le congé est abusif." }) : current() }) };
      if (url.startsWith("/api/project-rags-by-project/7/5/")) { reads += 1; if (reads > 1) done = true; return { body: current(done ? { status: "completed" } : {}) }; }
      return { body: [] };
    });
    renderLive();
    await waitFor(() => expect(fetchCalls(fetch).some((c) => c.includes("project_rag=5"))).toBe(true), { timeout: 5000 });
    expect(await screen.findByText("Le congé est abusif.", undefined, { timeout: 4000 })).toBeInTheDocument();
  }, 15000);

  it("says how many decisions the question is asked to", async () => {
    mockFetch((url) => url.includes("/context/") ? { body: context({ current: current() }) } : { body: current() });
    const { container } = renderLive();
    await screen.findByText("Congé abusif ?");
    await waitFor(() => expect(container.textContent).toMatch(/Analyse/));
    expect(container.textContent).toMatch(/Analyse de 12 documents/);
  });

  it("says when the answers could not be loaded, and offers a retry", async () => {
    mockFetch((url) => {
      if (url.includes("/context/")) {
        return { body: context({ current: current({ status: "completed" }) }) };
      }
      return url.includes("project_rag=5")
        ? { status: 500, body: {} }
        : { body: current({ status: "completed" }) };
    });
    renderLive();
    expect(
      await screen.findByText(
        "Les réponses par décision n’ont pas pu être chargées",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Réessayer" })).toBeEnabled();
    expect(screen.queryByText("Aucune décision citée")).toBeNull();
  });
});

describe("AskPanel errors", () => {
  it("never shows an HTML error page in a toast", async () => {
    mockFetch((url, init) => {
      if (url.includes("/context/")) {
        return { body: { ...CONTEXT, current: null, history: [] } };
      }
      if (init?.method === "POST") {
        return { status: 500, body: "<h1>Server Error (500)</h1>" };
      }
      return { status: 404, body: {} };
    });
    render(
      <TestProviders>
        <AskPanel
          projectId="7"
          ragId={undefined}
          ragHref={(id) => `/project/7/ask/${id}/`}
          onOpenRag={vi.fn()}
        />
      </TestProviders>,
    );

    const box = await screen.findByRole("textbox");
    await userEvent.type(box, "Le congé est-il abusif ?");
    await userEvent.click(
      screen.getByRole("button", { name: "Poser la question" }),
    );

    expect(
      await screen.findByText(
        /Le serveur ne répond pas pour le moment \(erreur 500\)/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Server Error/)).toBeNull();
  });
});
