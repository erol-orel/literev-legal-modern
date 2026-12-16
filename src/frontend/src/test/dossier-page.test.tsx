import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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
    expect(locationTrail("/search/")).toEqual([
      "navNewDossier",
      "trailKeywordSearch",
    ]);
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
});
