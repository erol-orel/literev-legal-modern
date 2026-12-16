import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { researchKeys } from "@/api/research";
import { App } from "@/app/app";
import { mergeDossiers } from "@/lib/dossiers";
import { locationTrail } from "@/components/layout/nav-items";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { dossierTab, routes } from "@/lib/routes";
import {
  finishedProjectFixture,
  runningProjectFixture,
  withProjectLists,
} from "@/test/fixtures/projects";
import {
  researchFixture,
  researchSummariesFixture,
} from "@/test/fixtures/research-memo";
import { mockFetch, type MockHandler } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/dossiers/12/",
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

/** Research 12 (a completed memo), its feedback and an empty list. */
const backend: MockHandler = withProjectLists((url) => {
  if (url === "/api/project/research/12/") return { body: researchFixture() };
  if (url === "/api/project/research/12/feedback/") {
    return {
      body: { rating: null, comment: "", not_relevant: [], updated_at: null },
    };
  }
  if (url.startsWith("/api/project/research/?")) {
    return { body: { count: 0, next: null, active: 0, results: [] } };
  }
  return { status: 599, body: { detail: `Unexpected ${url}` } };
});

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  __setAppContextForTests(null);
});

describe("dossier routes", () => {
  it("builds the dossier paths, the answer tab without a query string", () => {
    expect(routes.dossiers).toBe("/dossiers/");
    expect(routes.newDossier()).toBe("/dossiers/new/");
    expect(routes.newDossier("Délai ?")).toBe("/dossiers/new/?q=D%C3%A9lai+%3F");
    expect(routes.dossier(12)).toBe("/dossiers/12/");
    expect(routes.dossier(12, "answer")).toBe("/dossiers/12/");
    expect(routes.dossier(12, "sources")).toBe("/dossiers/12/?tab=sources");
    expect(routes.dossier(12, "analysis", 5)).toBe(
      "/dossiers/12/?tab=analysis&rag=5",
    );
    expect(routes.corpusDossier(3)).toBe("/dossiers/corpus/3/");
    expect(routes.project(3)).toBe("/dossiers/corpus/3/");
    expect(dossierTab("caselaw")).toBe("caselaw");
    expect(dossierTab("sources")).toBe("sources");
    expect(dossierTab("jurisprudence")).toBe("answer");
    expect(dossierTab(null)).toBe("answer");
  });

  it("says where a page sits", () => {
    expect(locationTrail("/dossiers/")).toEqual(["navDossiers"]);
    expect(locationTrail("/dossiers/12/")).toEqual(["navDossiers", "trailDossier"]);
    expect(locationTrail("/dossiers/new/")).toEqual(["navNewDossier"]);
    expect(locationTrail("/project/3/")).toEqual([
      "navDossiers",
      "trailCorpusAnalysis",
    ]);
    expect(locationTrail("/dossiers/corpus/3/")).toEqual([
      "navDossiers",
      "trailCorpusAnalysis",
    ]);
    expect(locationTrail("/decision/atf/147-IV-73/")).toEqual([
      "navDossiers",
      "trailDecision",
    ]);
  });

  it.each([
    ["/research/12/", "/dossiers/12/"],
    ["/research/12/?tab=sources", "/dossiers/12/?tab=sources"],
    [
      "/research/?q=D%C3%A9lai",
      `/dossiers/new/?${new URLSearchParams({ q: "Délai" }).toString()}`,
    ],
    ["/research/", "/dossiers/"],
    ["/running/", "/dossiers/"],
    ["/projects/", "/dossiers/"],
    ["/project/3/", "/dossiers/corpus/3/"],
  ])("sends the old page %s to %s", async (from, to) => {
    mockFetch(backend);
    renderApp(from);
    await waitFor(() => expect(location()).toBe(to));
  });
});

describe("mergeDossiers", () => {
  it("orders research and analyses newest first", () => {
    const rows = mergeDossiers(
      researchSummariesFixture,
      [finishedProjectFixture, runningProjectFixture],
      false,
    );
    expect(rows.map((row) => row.key)).toEqual([
      "research-12",
      "analysis-8",
      "research-11",
      "analysis-7",
    ]);
  });

  it("holds back analyses older than the research shown while more remains", () => {
    const rows = mergeDossiers(
      researchSummariesFixture,
      [finishedProjectFixture, runningProjectFixture],
      true,
    );
    expect(rows.map((row) => row.key)).toEqual([
      "research-12",
      "analysis-8",
      "research-11",
    ]);
  });
});

describe("follow-ups in the dossier list", () => {
  const parent = researchSummariesFixture[1];
  const followUp = {
    ...parent,
    id: 13,
    question: "Et si le bail est commercial ?",
    title: "",
    status: "completed" as const,
    stage: "done" as const,
    progress: 100,
    created_at: "2026-11-30T11:00:00Z",
    parent: 11,
  };

  it("puts a follow-up under its dossier, the group at its newest date", () => {
    const rows = mergeDossiers(
      [followUp, ...researchSummariesFixture],
      [finishedProjectFixture],
      false,
    );
    expect(
      rows.map((row) =>
        row.kind === "research" ? `${row.key}:${row.depth}` : row.key,
      ),
    ).toEqual([
      "research-11:0",
      "research-13:1",
      "research-12:0",
      "analysis-7",
    ]);
  });

  it("leaves a follow-up whose dossier is not listed on its own", () => {
    const rows = mergeDossiers([{ ...followUp, parent: 99 }], [], false);
    expect(rows).toMatchObject([{ key: "research-13", depth: 0 }]);
  });

  it("shows the follow-up indented under its dossier, with its delete button", async () => {
    mockFetch(
      withProjectLists((url) =>
        url.startsWith("/api/project/research/?")
          ? {
              body: {
                count: 3,
                next: null,
                active: 1,
                results: [followUp, ...researchSummariesFixture],
              },
            }
          : { status: 599, body: { detail: `Unexpected ${url}` } },
      ),
    );
    renderApp(routes.dossiers);
    const child = (
      await screen.findByRole("link", { name: "Et si le bail est commercial ?" })
    ).closest("li") as HTMLElement;
    expect(child).toHaveAttribute("data-depth", "1");
    const rows = screen.getAllByRole("listitem").filter((li) => li.dataset.depth);
    expect(rows.map((li) => li.dataset.depth)).toEqual(["0", "1", "0"]);
    expect(rows[0]).toHaveTextContent("Délai pour contester un congé de bail");
    expect(
      within(child).getByRole("button", {
        name: "Supprimer « Et si le bail est commercial ? »",
      }),
    ).toBeInTheDocument();
  });
});

describe("DossierPage", () => {
  it("opens on the answer, switches to Sources and keeps the tab in the URL", async () => {
    const user = userEvent.setup();
    mockFetch(backend);
    renderApp("/dossiers/12/");
    const tabs = await screen.findByRole("tablist", { name: "Volets du dossier" });
    const answer = within(tabs).getByRole("tab", { name: "Réponse" });
    const sources = within(tabs).getByRole("tab", { name: /^Sources/ });
    expect(answer).toHaveAttribute("aria-selected", "true");
    expect(
      await screen.findByRole("region", { name: "L'essentiel" }),
    ).toBeInTheDocument();
    expect(within(tabs).getAllByRole("tab")).toHaveLength(4);

    await user.click(sources);
    expect(sources).toHaveAttribute("aria-selected", "true");
    expect(location()).toBe("/dossiers/12/?tab=sources");
    expect(
      await screen.findByRole("heading", { name: /Jurisprudence citée/ }),
    ).toBeInTheDocument();
    // The answer stays mounted, hidden, so nothing in it is lost.
    expect(
      screen
        .getByRole("region", { name: "L'essentiel", hidden: true })
        .closest("[role='tabpanel']"),
    ).toHaveAttribute("data-state", "inactive");

    // Arrow keys move between tabs (Radix Tabs), and the URL follows.
    await user.keyboard("{ArrowLeft}");
    expect(answer).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(answer).toHaveAttribute("aria-selected", "true");
    expect(location()).toBe("/dossiers/12/");
  });

  it("lists the statutes and decisions of the memo on Sources, with their links", async () => {
    mockFetch(backend);
    renderApp(routes.dossier(12, "sources"));
    const panel = await screen.findByRole("tabpanel", { name: /^Sources/ });
    const caseLaw = (
      await within(panel).findByRole("heading", { name: /Jurisprudence citée/ })
    ).closest("section") as HTMLElement;
    const row = within(caseLaw)
      .getByRole("heading", { name: /6B_1234\/2020/ })
      .closest("li") as HTMLElement;
    expect(row).toHaveTextContent("Tribunal fédéral · 1 mars 2021");
    expect(row).toHaveTextContent("arrêt de principe");
    expect(row).toHaveTextContent(
      "un montant de 200 francs par jour en cas de détention injustifiée de courte durée",
    );
    expect(row).toHaveTextContent("consid. 2.3 · Extrait vérifié");
    expect(
      within(row).getByRole("link", { name: "Ouvrir la décision : 6B_1234/2020" }),
    ).toHaveAttribute(
      "href",
      expect.stringMatching(
        /^\/decision\/bundesgericht\/FIXTURE_CH_BGer_6B-1234-2020\/\?q=/,
      ),
    );
    expect(
      within(row).getByRole("link", { name: "Décisions qui citent 6B_1234/2020" }),
    ).toHaveAttribute(
      "href",
      "/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/?view=cited-by",
    );

    const statutes = within(panel)
      .getByRole("heading", { name: /Dispositions légales/ })
      .closest("section") as HTMLElement;
    const article = within(statutes)
      .getByRole("heading", { name: /Art\. 429 al\. 1 CPP/ })
      .closest("li") as HTMLElement;
    expect(article).toHaveTextContent("Prétentions");
    expect(
      within(article).getByRole("link", { name: /Ouvrir sur Fedlex/ }),
    ).toHaveAttribute(
      "href",
      "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
    );
  });

  it("says the sources come with the memo while the research runs", async () => {
    mockFetch(
      withProjectLists((url) =>
        url === "/api/project/research/12/"
          ? {
              body: researchFixture({
                status: "running",
                stage: "reading",
                progress: 50,
                result: null,
              }),
            }
          : { body: { count: 0, next: null, active: 0, results: [] } },
      ),
    );
    renderApp(routes.dossier(12, "sources"));
    expect(
      await screen.findByText(
        "Les sources apparaîtront ici dès que le mémo sera rédigé et vérifié.",
      ),
    ).toBeInTheDocument();
  });
  it("shows the tab bar's shape while the dossier loads", async () => {
    mockFetch(
      withProjectLists((url) =>
        url === "/api/project/research/12/"
          ? new Promise(() => {})
          : { body: { count: 0, next: null, active: 0, results: [] } },
      ),
    );
    renderApp(routes.dossier(12));
    expect(await screen.findByTestId("tabs-skeleton")).toBeInTheDocument();
  });

  it("clamps a long title and keeps it whole in its title attribute", async () => {
    mockFetch(backend);
    renderApp(routes.dossier(12));
    const heading = await screen.findByRole("heading", { level: 1 });
    expect(heading).toHaveClass("line-clamp-3");
    expect(heading).toHaveAttribute("title", heading.textContent);
  });

  it.each([
    ["completed", "Le mémo est prêt"],
    ["failed", "La recherche a échoué"],
  ] as const)(
    "says once in a toast that the research watched is %s",
    async (status, toastText) => {
      let current: "running" | typeof status = "running";
      mockFetch(
        withProjectLists((url) =>
          url === "/api/project/research/12/"
            ? {
                body:
                  current === "completed"
                    ? researchFixture()
                    : researchFixture({
                        status: current,
                        stage: current === "running" ? "reading" : "done",
                        progress: current === "running" ? 50 : 100,
                        result: null,
                        error: current === "failed" ? "Panne" : "",
                      }),
              }
            : url === "/api/project/research/12/feedback/"
              ? {
                  body: {
                    rating: null,
                    comment: "",
                    not_relevant: [],
                    updated_at: null,
                  },
                }
              : { body: { count: 0, next: null, active: 0, results: [] } },
        ),
      );
      const client = new QueryClient({
        defaultOptions: { queries: { retry: false } },
      });
      render(
        <ThemeProvider>
          <TestProviders initialEntry={routes.dossier(12)} client={client}>
            <App />
          </TestProviders>
        </ThemeProvider>,
      );
      expect(await screen.findByText(/Vous pouvez quitter cette page/)).toBeInTheDocument();
      expect(screen.queryByText(toastText)).not.toBeInTheDocument();

      current = status;
      await client.refetchQueries({ queryKey: researchKeys.detail(12) });
      const toasts = () =>
        within(
          screen.getByRole("region", { name: /Notifications/ }),
        ).queryAllByText(toastText);
      await waitFor(() => expect(toasts()).toHaveLength(1));
      await client.refetchQueries({ queryKey: researchKeys.detail(12) });
      expect(toasts()).toHaveLength(1);
    },
  );
});
