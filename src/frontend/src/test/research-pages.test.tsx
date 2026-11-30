import { QueryClient } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Research } from "@/api/research";
import { App } from "@/app/app";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import {
  fetchBody,
  fetchCalls,
  mockFetch,
  type MockHandler,
} from "@/test/mock-fetch";
import {
  FIXTURE_QUESTION,
  researchFixture,
  researchSummariesFixture,
} from "@/test/fixtures/research-memo";
import { TestProviders } from "@/test/research-test-utils";

function renderApp(path: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <ThemeProvider>
      <TestProviders initialEntry={path} client={client}>
        <App />
      </TestProviders>
    </ThemeProvider>,
  );
}

const location = () => screen.getByTestId("location").textContent;

/** A backend for the research endpoints: list, detail sequence, create. */
function researchBackend(options: {
  details?: Research[];
  created?: Research;
}): MockHandler {
  let detailCall = 0;
  const deleted = new Set<number>();
  return (url, init) => {
    const method = init?.method ?? "GET";
    if (url === "/api/project/research/" && method === "GET") {
      return {
        body: researchSummariesFixture.filter(
          (entry) => !deleted.has(entry.id),
        ),
      };
    }
    const match = /^\/api\/project\/research\/(\d+)\/$/.exec(url);
    if (match && method === "DELETE") {
      deleted.add(Number(match[1]));
      return { status: 204 };
    }
    if (url === "/api/project/research/" && method === "POST") {
      return { status: 201, body: options.created };
    }
    if (/^\/api\/project\/research\/\d+\/$/.test(url) && method === "GET") {
      const details = options.details ?? [];
      const reply = details[Math.min(detailCall, details.length - 1)];
      detailCall += 1;
      return reply
        ? { body: reply }
        : { status: 404, body: { detail: "Not found." } };
    }
    return { status: 599, body: { detail: `Unexpected ${method} ${url}` } };
  };
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("research routes", () => {
  it("sends a signed-in user from / to research, listed first in the sidebar", async () => {
    mockFetch(researchBackend({}));
    renderApp("/");
    expect(
      await screen.findByRole("heading", { name: "Legal research" }),
    ).toBeInTheDocument();
    expect(location()).toBe("/research/");
    const nav = screen
      .getAllByRole("link")
      .filter((link) => link.closest("nav"));
    expect(nav[0]).toHaveTextContent("Research");
    expect(nav[0]).toHaveAttribute("href", "/research/");
  });

  it("shows the composer and the recent research with status and dates", async () => {
    mockFetch(researchBackend({}));
    renderApp("/research/");
    expect(
      await screen.findByLabelText("Your legal question"),
    ).toBeInTheDocument();
    const history = await screen.findByRole("link", {
      name: "Indemnisation pour 4,5 mois de détention provisoire",
    });
    expect(history).toHaveAttribute("href", "/research/12/");
    const list = history.closest("ul") as HTMLElement;
    expect(within(list).getByText("Completed")).toBeInTheDocument();
    expect(within(list).getByText("Running")).toBeInTheDocument();
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
  });

  it("deletes a research after confirmation", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(researchBackend({}));
    renderApp("/research/");
    await user.click(
      await screen.findByRole("button", {
        name: "Delete “Indemnisation pour 4,5 mois de détention provisoire”",
      }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: "Delete this research?",
    });
    await user.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() =>
      expect(fetchCalls(fetch)).toContain("DELETE /api/project/research/12/"),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("link", {
          name: "Indemnisation pour 4,5 mois de détention provisoire",
        }),
      ).not.toBeInTheDocument(),
    );
  });

  it("starts a research and follows it from progress to the memo", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const pending = researchFixture({
      status: "pending",
      stage: "planning",
      progress: 0,
      title: "",
      result: null,
    });
    const fetch = mockFetch(
      researchBackend({
        created: pending,
        details: [
          researchFixture({
            status: "running",
            stage: "case_law",
            progress: 40,
            message: "Recherche de jurisprudence (fr, de, it)…",
            result: null,
          }),
          researchFixture(),
        ],
      }),
    );
    renderApp("/research/");
    const textbox = await screen.findByLabelText("Your legal question");
    await user.type(textbox, FIXTURE_QUESTION);
    fireEvent.keyDown(textbox, { key: "Enter", ctrlKey: true });

    await waitFor(() => expect(location()).toBe("/research/12/"));
    expect(
      fetchBody(
        fetch,
        fetchCalls(fetch).indexOf("POST /api/project/research/"),
      ),
    ).toEqual({
      question: FIXTURE_QUESTION,
    });

    expect(
      await screen.findByText("Recherche de jurisprudence (fr, de, it)…"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("list", { name: "Research stages" }),
    ).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(
      await screen.findByRole("region", { name: "Réponse courte" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("list", { name: "Research stages" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Word/ })).toHaveAttribute(
      "href",
      "/api/project/research/12/report.docx/",
    );
    expect(
      screen.getByRole("link", { name: /Open as project/ }),
    ).toHaveAttribute(
      "href",
      `/search/?${new URLSearchParams({ q: FIXTURE_QUESTION }).toString()}`,
    );
  });

  it("offers a retry of the same question when the research failed", async () => {
    const user = userEvent.setup();
    const failed = researchFixture({
      id: 30,
      status: "failed",
      stage: "reading",
      error: "The language model did not answer in time.",
      options: { sources: ["bundesgericht"], languages: ["fr"] },
      parent: 12,
      result: null,
    });
    const fetch = mockFetch(
      researchBackend({
        details: [
          failed,
          researchFixture({ id: 31, status: "pending", result: null }),
        ],
        created: researchFixture({ id: 31, status: "pending", result: null }),
      }),
    );
    renderApp("/research/30/");
    expect(
      await screen.findByText("The language model did not answer in time."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Edit the question/ }),
    ).toHaveAttribute("href", expect.stringMatching(/^\/research\/\?q=/));
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(location()).toBe("/research/31/"));
    const post = fetchCalls(fetch).indexOf("POST /api/project/research/");
    expect(fetchBody(fetch, post)).toEqual({
      question: FIXTURE_QUESTION,
      sources: ["bundesgericht"],
      languages: ["fr"],
      parent: 12,
    });
  });

  it("creates a follow-up from a suggested question", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(
      researchBackend({
        details: [
          researchFixture(),
          researchFixture({
            id: 40,
            status: "pending",
            parent: 12,
            result: null,
          }),
        ],
        created: researchFixture({
          id: 40,
          status: "pending",
          parent: 12,
          result: null,
        }),
      }),
    );
    renderApp("/research/12/");
    await user.click(
      await screen.findByRole("button", {
        name: "Quels intérêts courent sur l'indemnité pour tort moral ?",
      }),
    );
    await waitFor(() => expect(location()).toBe("/research/40/"));
    const post = fetchCalls(fetch).indexOf("POST /api/project/research/");
    expect(fetchBody(fetch, post)).toEqual({
      question: "Quels intérêts courent sur l'indemnité pour tort moral ?",
      parent: 12,
    });
  });

  it("explains when a research does not exist", async () => {
    mockFetch(researchBackend({ details: [] }));
    renderApp("/research/404/");
    expect(await screen.findByText("Research not found")).toBeInTheDocument();
  });

  it("rejects malformed research links without a request", async () => {
    const fetch = mockFetch(researchBackend({}));
    renderApp("/research/abc/");
    expect(await screen.findByText("Invalid link")).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("pre-fills the composer from ?q=", async () => {
    mockFetch(researchBackend({}));
    renderApp("/research/?q=Question%20%C3%A0%20reprendre");
    expect(await screen.findByLabelText("Your legal question")).toHaveValue(
      "Question à reprendre",
    );
  });
});
