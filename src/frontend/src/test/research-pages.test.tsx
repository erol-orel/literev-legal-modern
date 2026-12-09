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

import type { Research, ResearchSummary } from "@/api/research";
import { App } from "@/app/app";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { assignLocation } from "@/lib/navigation";
import {
  fetchBody,
  fetchCalls,
  mockFetch,
  type MockHandler,
} from "@/test/mock-fetch";
import {
  FIXTURE_QUESTION,
  researchFixture,
  researchPreviewFixture,
  researchSummariesFixture,
} from "@/test/fixtures/research-memo";
import { TestProviders } from "@/test/research-test-utils";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/research/12/",
}));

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

/**
 * The memo's feedback card, found by its disclosure text: role queries over
 * the whole memo page compute every element's accessible name and take
 * seconds on a slow CI runner, so they are run inside the card.
 */
async function feedbackCard(): Promise<HTMLElement> {
  const disclosure = await screen.findByText(
    /The LiteRev team reads your rating, comment/,
  );
  return disclosure.parentElement as HTMLElement;
}

/**
 * A backend for the research endpoints: the paginated list (`pageSize` rows
 * per page, `q` matched on title and question), detail sequence, create,
 * rerun and feedback.
 */
function researchBackend(options: {
  details?: Research[];
  created?: Research;
  summaries?: ResearchSummary[];
  pageSize?: number;
}): MockHandler {
  let detailCall = 0;
  const deleted = new Set<number>();
  let feedback: unknown = {
    rating: null,
    comment: "",
    not_relevant: [],
    updated_at: null,
  };
  return (url, init) => {
    const method = init?.method ?? "GET";
    const [path, search = ""] = url.split("?");
    if (path === "/api/project/research/" && method === "GET") {
      const params = new URLSearchParams(search);
      const before = Number(params.get("before") ?? Infinity);
      const size = options.pageSize ?? 20;
      const q = (params.get("q") ?? "").toLowerCase();
      const rows = (options.summaries ?? researchSummariesFixture).filter(
        (entry) =>
          !deleted.has(entry.id) &&
          `${entry.title} ${entry.question}`.toLowerCase().includes(q),
      );
      const window = rows.filter((row) => row.id < before);
      const results = window.slice(0, size);
      return {
        body: {
          count: rows.length,
          next: window.length > size ? results[size - 1].id : null,
          active: rows.filter((row) => row.status === "running").length,
          results,
        },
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
    if (/^\/api\/project\/research\/\d+\/rerun\/$/.test(url)) {
      return { status: 201, body: options.created };
    }
    if (/^\/api\/project\/research\/\d+\/feedback\/$/.test(url)) {
      if (method === "PUT") {
        feedback = {
          ...JSON.parse(String(init?.body)),
          updated_at: "2026-12-04T10:00:00Z",
        };
      }
      return { body: feedback };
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
  vi.mocked(assignLocation).mockClear();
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
    // The page's footer says what the research covers (as does the sidebar).
    const coverage = screen
      .getAllByRole("link", { name: "Source coverage" })
      .filter((link) => link.closest("footer"));
    expect(coverage).toHaveLength(1);
    expect(coverage[0]).toHaveAttribute("href", "/coverage/");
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
      await screen.findByRole("region", { name: "L'essentiel" }),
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
    // The server runs it again with the stored question and options.
    expect(fetchCalls(fetch)).toContain("POST /api/project/research/30/rerun/");
  });

  it("shows what the research found so far, the elapsed time and % in the tab", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-11-30T10:02:05Z"));
    mockFetch(
      researchBackend({
        details: [
          researchFixture({
            status: "running",
            stage: "reading",
            progress: 62.4,
            message: "Lecture des décisions (1/3)…",
            result: null,
            preview: researchPreviewFixture,
          }),
        ],
      }),
    );
    renderApp("/research/12/");
    const preview = await screen.findByRole("region", {
      name: "Found so far",
    });
    expect(screen.getByText("Elapsed 2:05")).toBeInTheDocument();
    await waitFor(() =>
      expect(document.title).toBe(
        "62% · Indemnisation pour 4,5 mois de détention provisoire · LiteRev Legal",
      ),
    );
    // The planner's issues and facts to establish come as the research
    // plan, said to be unchecked; its scenarios are left for the memo.
    const plan = within(preview).getByRole("region", { name: "Research plan" });
    expect(plan).toHaveTextContent("not checked against the sources");
    expect(
      within(plan).getByRole("region", { name: "Questions juridiques" }),
    ).toHaveTextContent("Montant du tort moral");
    expect(plan).toHaveTextContent("Issue de la procédure pénale");
    expect(within(preview).queryByText("Scénarios")).not.toBeInTheDocument();
    const statutes = within(preview).getByRole("region", {
      name: "Bases légales",
    });
    expect(statutes).toHaveTextContent("Art. 429 al. 1 CPP");
    expect(statutes).toHaveTextContent("(keyword match)");
    const decisions = within(preview).getByRole("region", {
      name: /Jurisprudence/,
    });
    expect(decisions).toHaveTextContent(
      "1 of 3 read · 87 found by the searches",
    );
    expect(decisions).toHaveTextContent("Waiting to be read");
    expect(decisions).toHaveTextContent("Could not be read");
    expect(decisions).toHaveTextContent("Extrait vérifié");
    expect(decisions).toHaveTextContent(/pertinence élevée/i);
    expect(decisions).toHaveTextContent(/checked against the decision/);
    expect(
      within(decisions).getByRole("link", {
        name: "Open at passage: 6B_1234/2020",
      }),
    ).toHaveAttribute(
      "href",
      expect.stringMatching(/^\/decision\/bundesgericht\/FIXTURE_CH_BGer/),
    );
  });

  it("updates a completed memo as a new research, after confirmation", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(
      researchBackend({
        details: [
          researchFixture(),
          researchFixture({ id: 50, status: "pending", result: null }),
        ],
        created: researchFixture({ id: 50, status: "pending", result: null }),
      }),
    );
    renderApp("/research/12/");
    await user.click(await screen.findByRole("button", { name: /Update/ }));
    const dialog = await screen.findByRole("dialog", {
      name: "Run this research again?",
    });
    await user.click(within(dialog).getByRole("button", { name: "Run again" }));
    await waitFor(() => expect(location()).toBe("/research/50/"));
    expect(fetchCalls(fetch).filter((call) => call.startsWith("POST"))).toEqual(
      ["POST /api/project/research/12/rerun/"],
    );
  });

  it("says why an update could not start", async () => {
    const user = userEvent.setup();
    mockFetch((url, init) =>
      url.endsWith("/rerun/")
        ? {
            status: 429,
            body: { detail: "You already have 3 research running." },
          }
        : researchBackend({ details: [researchFixture()] })(url, init),
    );
    renderApp("/research/12/");
    await user.click(await screen.findByRole("button", { name: /Update/ }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Run again" }));
    expect(
      await within(dialog).findByText(/already have 3 research running/),
    ).toBeInTheDocument();
    expect(location()).toBe("/research/12/");
  });

  it("heads the memo with its forum, date and the question collapsed", async () => {
    const user = userEvent.setup();
    mockFetch(researchBackend({ details: [researchFixture()] }));
    renderApp("/research/12/");
    expect(
      await screen.findByText(
        "Canton du for : Genève · Recherche du 30 novembre 2026",
      ),
    ).toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: "Afficher la question" });
    const question = screen.getByText(FIXTURE_QUESTION, { selector: "p" });
    expect(question).not.toBeVisible();
    await user.click(toggle);
    expect(question).toBeVisible();
  });

  it("records the lawyer's feedback and decisions marked not relevant", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(researchBackend({ details: [researchFixture()] }));
    renderApp("/research/12/");
    const card = await feedbackCard();
    await user.click(within(card).getByRole("button", { name: /^Useful/ }));
    await waitFor(() =>
      expect(fetchCalls(fetch)).toContain(
        "PUT /api/project/research/12/feedback/",
      ),
    );
    const s2 = document.getElementById("memo-ref-S2") as HTMLElement;
    await user.click(
      within(s2).getByRole("button", { name: "Non pertinent : AARP/567/2021" }),
    );
    await waitFor(() =>
      expect(
        within(s2).getByRole("button", { name: /Non pertinent/ }),
      ).toHaveAttribute("aria-pressed", "true"),
    );
    await waitFor(() =>
      expect(
        fetchCalls(fetch).filter((call) => call.startsWith("PUT")),
      ).toHaveLength(2),
    );
    const puts = fetchCalls(fetch)
      .map((call, index) => [call, index] as const)
      .filter(([call]) => call.startsWith("PUT"))
      .map(([, index]) => fetchBody(fetch, index));
    expect(puts).toEqual([
      { rating: 1, comment: "", not_relevant: [] },
      { rating: 1, comment: "", not_relevant: ["S2"] },
    ]);
    expect(
      within(card).getByRole("button", { name: /^Useful/ }),
    ).toHaveAttribute("aria-pressed", "true");

    await user.click(
      within(card).getByRole("button", { name: /Add a comment/ }),
    );
    await user.type(
      within(card).getByLabelText("Comment for the LiteRev team"),
      "Il manque l'ATF 146 IV 231.",
    );
    await user.click(
      within(card).getByRole("button", { name: "Save comment" }),
    );
    expect(
      await screen.findByText("Il manque l'ATF 146 IV 231."),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(/1 decision marked as not relevant/),
    ).toBeInTheDocument();
  });

  it("keeps a comment that could not be saved in its editor", async () => {
    const user = userEvent.setup();
    const backend = researchBackend({ details: [researchFixture()] });
    let failing = true;
    const fetch = mockFetch((url, init) =>
      failing && url.endsWith("/feedback/") && init?.method === "PUT"
        ? { status: 500, body: { detail: "Server error." } }
        : backend(url, init),
    );
    renderApp("/research/12/");
    // Who reads the feedback is said before anything is typed.
    const card = await feedbackCard();
    expect(
      within(card).getByText(/The LiteRev team reads your rating, comment/),
    ).toBeVisible();
    await user.click(
      within(card).getByRole("button", { name: /Add a comment/ }),
    );
    const editor = within(card).getByLabelText("Comment for the LiteRev team");
    expect(editor).toHaveAccessibleDescription(/The LiteRev team reads/);
    await user.type(editor, "Il manque l'ATF 146 IV 231.");
    await user.click(
      within(card).getByRole("button", { name: "Save comment" }),
    );
    await waitFor(() =>
      expect(fetchCalls(fetch)).toContain(
        "PUT /api/project/research/12/feedback/",
      ),
    );
    await waitFor(() =>
      expect(
        within(card).getByRole("button", { name: "Save comment" }),
      ).toBeEnabled(),
    );
    expect(screen.getByLabelText("Comment for the LiteRev team")).toHaveValue(
      "Il manque l'ATF 146 IV 231.",
    );

    failing = false;
    await user.click(
      within(card).getByRole("button", { name: "Save comment" }),
    );
    expect(
      await screen.findByText("Il manque l'ATF 146 IV 231."),
    ).toBeInTheDocument();
    expect(
      screen.queryByLabelText("Comment for the LiteRev team"),
    ).not.toBeInTheDocument();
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

  it("pages and filters the history on the server", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const summaries: ResearchSummary[] = Array.from(
      { length: 25 },
      (_, index) => ({
        id: 100 - index,
        question: `Question numéro ${index + 1} sur la détention`,
        title: index === 3 ? "Délai de congé" : "",
        status: "completed",
        created_at: "2026-11-30T10:00:00Z",
        parent: null,
      }),
    );
    const fetch = mockFetch(researchBackend({ summaries, pageSize: 20 }));
    renderApp("/research/");
    const more = await screen.findByRole("button", {
      name: "Show more (5 older)",
    });
    const list = screen
      .getByRole("link", {
        name: "Question numéro 1 sur la détention",
      })
      .closest("ul") as HTMLElement;
    expect(within(list).getAllByRole("listitem")).toHaveLength(20);
    await user.click(more);
    await waitFor(() =>
      expect(within(list).getAllByRole("listitem")).toHaveLength(25),
    );
    expect(
      screen.queryByRole("button", { name: /Show more/ }),
    ).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Filter research history"), "délai");
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(
      await screen.findByRole("link", { name: "Délai de congé" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getAllByRole("link", { name: /Question numéro|Délai/ }),
      ).toHaveLength(1),
    );
    expect(fetchCalls(fetch)).toContain(
      "GET /api/project/research/?page_size=20&q=d%C3%A9lai",
    );
  });

  it("keeps the history shown when older research cannot be loaded", async () => {
    const user = userEvent.setup();
    const summaries: ResearchSummary[] = Array.from(
      { length: 25 },
      (_, index) => ({
        id: 100 - index,
        question: `Question numéro ${index + 1}`,
        title: "",
        status: "completed",
        created_at: "2026-11-30T10:00:00Z",
        parent: null,
      }),
    );
    const backend = researchBackend({ summaries, pageSize: 20 });
    let failing = true;
    mockFetch((url, init) =>
      failing && url.includes("before=")
        ? { status: 404, body: { detail: "Not found." } }
        : backend(url, init),
    );
    renderApp("/research/");
    await user.click(
      await screen.findByRole("button", { name: "Show more (5 older)" }),
    );
    expect(
      await screen.findByText("Older research could not be loaded."),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("link", { name: /Question numéro/ }),
    ).toHaveLength(20);

    failing = false;
    await user.click(screen.getByRole("button", { name: /^Try again/ }));
    await waitFor(() =>
      expect(
        screen.getAllByRole("link", { name: /Question numéro/ }),
      ).toHaveLength(25),
    );
    expect(
      screen.queryByText("Older research could not be loaded."),
    ).not.toBeInTheDocument();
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

describe("research robustness", () => {
  it("starts a single research when the button is clicked twice", async () => {
    const user = userEvent.setup();
    const backend = researchBackend({
      created: researchFixture({ status: "pending", result: null }),
      details: [researchFixture({ status: "pending", result: null })],
    });
    const fetch = mockFetch(async (url, init) => {
      if (init?.method === "POST") {
        await new Promise((resolve) => setTimeout(resolve, 30));
      }
      return backend(url, init);
    });
    renderApp("/research/");
    await user.type(
      await screen.findByLabelText("Your legal question"),
      FIXTURE_QUESTION,
    );
    const submit = screen.getByRole("button", { name: "Start research" });
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() => expect(location()).toBe("/research/12/"));
    expect(
      fetchCalls(fetch).filter((call) => call.startsWith("POST")),
    ).toHaveLength(1);
  });

  it("starts a single follow-up when two suggestions are tapped quickly", async () => {
    const backend = researchBackend({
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
    });
    const fetch = mockFetch(async (url, init) => {
      if (init?.method === "POST") {
        await new Promise((resolve) => setTimeout(resolve, 30));
      }
      return backend(url, init);
    });
    renderApp("/research/12/");
    const [first, second] = await Promise.all([
      screen.findByRole("button", {
        name: "Quels intérêts courent sur l'indemnité pour tort moral ?",
      }),
      screen.findByRole("button", {
        name: "Comment prouver des revenus non déclarés ?",
      }),
    ]);
    fireEvent.click(first);
    fireEvent.click(second);
    await waitFor(() => expect(location()).toBe("/research/40/"));
    expect(
      fetchCalls(fetch).filter((call) => call.startsWith("POST")),
    ).toHaveLength(1);
  });

  it("replaces a stale running page when the research was deleted elsewhere", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let calls = 0;
    mockFetch((url) => {
      if (url === "/api/project/research/12/") {
        calls += 1;
        return calls === 1
          ? {
              body: researchFixture({
                status: "running",
                stage: "case_law",
                progress: 5,
                result: null,
              }),
            }
          : { status: 404, body: { detail: "Research not found." } };
      }
      return { body: researchSummariesFixture };
    });
    renderApp("/research/12/");
    expect(
      await screen.findByRole("list", { name: "Research stages" }),
    ).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText("Research not found")).toBeInTheDocument();
    expect(
      screen.queryByRole("list", { name: "Research stages" }),
    ).not.toBeInTheDocument();
  });

  it.each([401, 403])(
    "sends an expired session (%i) to the login page",
    async (status) => {
      mockFetch(() => ({
        status,
        body: { detail: "Authentication credentials were not provided." },
      }));
      renderApp("/research/12/");
      expect(
        await screen.findByText(/session has expired/),
      ).toBeInTheDocument();
      expect(assignLocation).toHaveBeenCalledWith(
        "/accounts/login/?next=%2Fresearch%2F12%2F",
      );
    },
  );

  it("shows a readable message when the server keeps failing", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mockFetch(() => ({
      status: 502,
      body: "<html><body><h1>502 Bad Gateway</h1></body></html>",
    }));
    renderApp("/research/12/");
    await act(() => vi.advanceTimersByTimeAsync(70_000));
    expect(
      await screen.findByText("Could not load the research"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/server is not responding right now \(error 502\)/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/<h1>/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Try again/ })).toBeEnabled();
  });

  it("opens the question as a project, pre-filled on the search page", async () => {
    const user = userEvent.setup();
    mockFetch(researchBackend({ details: [researchFixture()] }));
    renderApp("/research/12/");
    await user.click(
      await screen.findByRole("link", { name: /Open as project/ }),
    );
    // React Router 7 navigates inside a transition and commits once the lazy
    // search page has loaded: the URL changes after the click returns.
    await waitFor(() =>
      expect(location()).toBe(
        `/search/?${new URLSearchParams({ q: FIXTURE_QUESTION }).toString()}`,
      ),
    );
    // The search page is a lazily loaded chunk: give it time to arrive.
    expect(
      await screen.findByLabelText(
        "Natural-language question",
        {},
        { timeout: 5000 },
      ),
    ).toHaveValue(FIXTURE_QUESTION);
  });

  it("does not carry checklist ticks over to another research", async () => {
    const user = userEvent.setup();
    mockFetch((url) => {
      if (url === "/api/project/research/13/") {
        return { body: researchFixture({ id: 13, parent: 12 }) };
      }
      if (url === "/api/project/research/12/") {
        return { body: researchFixture() };
      }
      return { body: researchSummariesFixture };
    });
    renderApp("/research/13/");
    const box = await screen.findByRole("checkbox", {
      name: /Calculer la durée exacte/,
    });
    await user.click(box);
    expect(box).toBeChecked();
    await user.click(screen.getByRole("link", { name: /Follow-up to/ }));
    await waitFor(() => expect(location()).toBe("/research/12/"));
    expect(
      await screen.findByRole("checkbox", { name: /Calculer la durée exacte/ }),
    ).not.toBeChecked();
  });
});
