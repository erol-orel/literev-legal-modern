/* A dossier whose requests or themes fail: said, and with a way out. */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/app/app";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { createQueryClient } from "@/lib/query";
import { mapped } from "@/test/fixtures/overview";
import {
  runningProjectFixture,
  withProjectLists,
} from "@/test/fixtures/projects";
import {
  decisionFixture,
  researchFixture,
  researchMemoFixture,
} from "@/test/fixtures/research-memo";
import { fetchCalls, mockFetch, type MockReply } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/dossiers/12/",
}));

const renderApp = (path: string) =>
  render(
    <ThemeProvider>
      <TestProviders initialEntry={path} client={createQueryClient()}>
        <App />
      </TestProviders>
    </ThemeProvider>,
  );

const backend = (
  extra: (url: string, init?: RequestInit) => MockReply | undefined,
) =>
  withProjectLists((url, init) => {
    const answer = extra(url, init);
    if (answer) return answer;
    if (url.endsWith("/feedback/")) {
      return {
        body: { rating: null, comment: "", not_relevant: [], updated_at: null },
      };
    }
    if (url.startsWith("/api/project/research/?")) {
      return { body: { count: 0, next: null, active: 0, results: [] } };
    }
    return { status: 599, body: { detail: url } };
  });

const DETAIL = "/api/project/research/12/";
const OVERVIEW = "/api/project/projects/7/overview/";
const analysis = {
  project_id: 7,
  mode: "found" as const,
  query: "",
  is_finish: false,
  is_running: true,
  step: "themes",
  total_documents: 6,
  collected_documents: 6,
};
const project = (over: object) => ({
  ...mapped(),
  project: { ...mapped().project, is_finish: false, ...over },
});

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("the themes of a dossier", () => {
  it("go on being prepared after one failed refresh", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let calls = 0;
    mockFetch(
      backend((url) => {
        if (url === DETAIL) return { body: researchFixture({ analysis }) };
        if (url !== OVERVIEW) return undefined;
        calls += 1;
        if (calls === 1) return { body: project({ step: "themes" }) };
        return calls === 2 ? { status: 502, body: {} } : { body: mapped() };
      }),
    );
    renderApp("/dossiers/12/?tab=themes");
    await screen.findByText("Les thèmes sont en préparation");
    await act(() => vi.advanceTimersByTimeAsync(12_000));
    expect(
      (await screen.findAllByText("Résiliation abusive")).length,
    ).toBeGreaterThan(0);
  });

  it("say they could not be loaded and offer a retry", async () => {
    const user = userEvent.setup();
    let gone = true;
    mockFetch(
      backend((url) => {
        if (url === DETAIL) return { body: researchFixture({ analysis }) };
        if (url !== OVERVIEW) return undefined;
        return gone ? { status: 404, body: {} } : { body: mapped() };
      }),
    );
    renderApp("/dossiers/12/?tab=themes");
    expect(
      await screen.findByText("Les thèmes n’ont pas pu être chargés"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Les thèmes sont en préparation")).toBeNull();
    gone = false;
    await user.click(screen.getByRole("button", { name: "Réessayer" }));
    expect(
      (await screen.findAllByText("Résiliation abusive")).length,
    ).toBeGreaterThan(0);
  });

  it("say they failed, and start again", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(
      backend((url, init) => {
        if (url === DETAIL) {
          return {
            body: researchFixture({
              analysis: { ...analysis, is_running: false, step: "failed" },
            }),
          };
        }
        if (url === OVERVIEW) return { body: project({ step: "failed" }) };
        if (url === `${DETAIL}analysis/` && init?.method === "POST") {
          return {
            status: 201,
            body: { analysis: { ...analysis, project_id: 8 } },
          };
        }
        return url === "/api/project/projects/8/overview/"
          ? { body: project({ step: "themes" }) }
          : undefined;
      }),
    );
    renderApp("/dossiers/12/?tab=themes");
    await screen.findByText("Les thèmes n’ont pas pu être établis");
    expect(screen.queryByText("En préparation")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Relancer les thèmes" }));
    await screen.findByText("Les thèmes sont en préparation");
    expect(fetchCalls(fetch)).toContain(`POST ${DETAIL}analysis/`);
  });
});

describe("the dossiers' figures and states", () => {
  it("marks a failed corpus project as failed", async () => {
    mockFetch(
      withProjectLists(
        () => ({ body: { count: 0, next: null, active: 0, results: [] } }),
        {
          running: [
            {
              ...runningProjectFixture,
              step: "failed",
              progress: { kind: "status" },
            },
          ],
        },
      ),
    );
    renderApp("/dossiers/");
    const row = (await screen.findByText("Bail commercial, résiliation")).closest(
      "li",
    ) as HTMLElement;
    expect(row).not.toHaveTextContent(/en cours/i);
    expect(within(row).getAllByText(/Échec/).length).toBeGreaterThan(0);
  });

  it("counts in the stepper the decisions the step lists", async () => {
    const found = Array.from({ length: 10 }, (_, rank) => ({
      citation: `ATF 1 I ${rank}`,
      source: "atf",
      record_key: `k${rank}`,
      court: "Tribunal fédéral",
      level: "federal" as const,
      canton: "CH",
      decision_date: "2020-01-01",
      language: "fr",
      title: "",
      rank,
      issues: [],
      read: false,
    }));
    const memo = {
      ...researchMemoFixture,
      search_trace: { ...researchMemoFixture.search_trace, found },
    };
    mockFetch(
      backend((url) =>
        url === DETAIL ? { body: researchFixture({ result: memo }) } : undefined,
      ),
    );
    renderApp("/dossiers/12/?tab=decisions");
    const total = 10 + researchMemoFixture.case_law.length;
    await screen.findByText(`${total} décisions sur ${total}`);
    expect(
      screen.getByRole("button", { name: new RegExp(`${total} décisions`) }),
    ).toHaveAttribute("aria-current", "step");
  });

  it("names the decisions marked « À lire » that were not found", async () => {
    const memo = {
      ...researchMemoFixture,
      search_trace: {
        ...researchMemoFixture.search_trace,
        lawyer: { read: [], not_found: ["ATF 140 III 264"], excluded: 0 },
      },
    };
    mockFetch(
      backend((url) =>
        url === DETAIL ? { body: researchFixture({ result: memo }) } : undefined,
      ),
    );
    renderApp("/dossiers/12/?tab=question");
    expect(
      await screen.findByText(
        "1 décision marquée « À lire » n’a pas été retrouvée",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/ATF 140 III 264/)).toBeInTheDocument();
  });
});

describe("a decision's appeals", () => {
  it("are said not to be checked when the search fails, with a retry", async () => {
    const user = userEvent.setup();
    let down = true;
    mockFetch(
      backend((url) => {
        if (url.endsWith("/history/")) {
          return down
            ? { status: 503, body: { detail: "Unavailable." } }
            : { body: { subsequent_history: [], cited_by_total: 0 } };
        }
        return url.startsWith("/api/project/decisions/")
          ? { body: decisionFixture }
          : undefined;
      }),
    );
    renderApp(
      `/decision/${decisionFixture.source}/${decisionFixture.record_key}/`,
    );
    const title = "Suites de cette décision non vérifiées";
    await screen.findByText(title);
    down = false;
    await user.click(screen.getByRole("button", { name: "Réessayer" }));
    await waitFor(() => expect(screen.queryByText(title)).toBeNull());
  });
});

describe("the exports", () => {
  it("wait for a busy converter, then say why there is no file", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const handler = backend((url) =>
      url === DETAIL ? { body: researchFixture() } : undefined,
    );
    const mocked = mockFetch(handler);
    let exports = 0;
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
      if (!url.includes("/report.pdf/")) return mocked(url, init);
      exports += 1;
      return Promise.resolve(
        new Response(
          JSON.stringify({
            detail:
              "The PDF export is busy; try again in a moment, or use the Word export.",
          }),
          { status: 503, headers: { "Retry-After": "10" } },
        ),
      );
    });
    renderApp("/dossiers/12/");
    await user.click(await screen.findByRole("button", { name: "Exporter" }));
    await user.click(await screen.findByRole("menuitem", { name: "Note (PDF)" }));
    await waitFor(() => expect(exports).toBe(1));
    await act(() => vi.advanceTimersByTimeAsync(10_100));
    await act(() => vi.advanceTimersByTimeAsync(10_100));
    expect(exports).toBe(3);
    expect(
      (
        await screen.findAllByText(
          "L’export PDF est occupé. Réessayez dans un instant, ou utilisez l’export Word.",
        )
      ).length,
    ).toBeGreaterThan(0);
  });
});
