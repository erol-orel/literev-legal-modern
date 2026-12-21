import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AskPanel } from "@/components/rag/ask-panel";
import { __setAppContextForTests } from "@/lib/context";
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
