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
import { currentDossierQuery, dossierStep, routes } from "@/lib/routes";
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
  it("builds the dossier paths, the answer step without a query string", () => {
    expect(routes.dossiers).toBe("/dossiers/");
    expect(routes.newDossier()).toBe("/dossiers/new/");
    expect(routes.newDossier("Délai ?")).toBe(
      "/dossiers/new/?q=D%C3%A9lai+%3F",
    );
    expect(routes.dossier(12)).toBe("/dossiers/12/");
    expect(routes.dossier(12, "answer")).toBe("/dossiers/12/");
    expect(routes.dossier(12, "decisions")).toBe("/dossiers/12/?tab=decisions");
    expect(routes.dossierAsk(12, 5)).toBe(
      "/dossiers/12/?ask=decisions&rag=5",
    );
    expect(routes.corpusDossier(3)).toBe("/dossiers/corpus/3/");
    expect(routes.project(3)).toBe("/dossiers/corpus/3/");
    expect(routes.corpusDossier(3, "ask", 2)).toBe(
      "/dossiers/corpus/3/?tab=ask&rag=2",
    );
    expect(dossierStep("themes")).toBe("themes");
    expect(dossierStep("jurisprudence")).toBe("answer");
    expect(dossierStep(null)).toBe("answer");
  });

  it.each([
    ["sources", "answer", "view=sources"],
    ["caselaw", "decisions", "tab=decisions"],
    ["analysis", "answer", "rag=5&ask=decisions"],
    ["ask", "answer", "rag=5&ask=decisions"],
  ])("opens the step of the old tab %s", (tab, step, query) => {
    expect(dossierStep(tab)).toBe(step);
    const params = new URLSearchParams({ tab, rag: "5" });
    if (tab !== "analysis" && tab !== "ask") params.delete("rag");
    expect(currentDossierQuery(params)?.toString()).toBe(query);
  });

  it("leaves a link of the steps as it is", () => {
    expect(currentDossierQuery(new URLSearchParams("tab=themes"))).toBeNull();
    expect(currentDossierQuery(new URLSearchParams())).toBeNull();
  });

  it("says where a page sits", () => {
    expect(locationTrail("/dossiers/")).toEqual(["navDossiers"]);
    expect(locationTrail("/dossiers/12/")).toEqual([
      "navDossiers",
      "trailDossier",
    ]);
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
    ["/research/12/?tab=sources", "/dossiers/12/?view=sources"],
    ["/dossiers/12/?tab=caselaw", "/dossiers/12/?tab=decisions"],
    ["/dossiers/12/?tab=analysis&rag=5", "/dossiers/12/?rag=5&ask=decisions"],
    ["/dossiers/12/?tab=ask&rag=5", "/dossiers/12/?rag=5&ask=decisions"],
    [
      "/research/?q=D%C3%A9lai",
      `/dossiers/new/?${new URLSearchParams({ q: "Délai" }).toString()}`,
    ],
    ["/research/", "/dossiers/"],
    ["/running/", "/dossiers/"],
    ["/projects/", "/dossiers/"],
    ["/project/3/", "/dossiers/corpus/3/"],
  ])("sends the old link %s to %s", async (from, to) => {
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
      await screen.findByRole("link", {
        name: "Et si le bail est commercial ?",
      })
    ).closest("li") as HTMLElement;
    expect(child).toHaveAttribute("data-depth", "1");
    const rows = screen
      .getAllByRole("listitem")
      .filter((li) => li.dataset.depth);
    expect(rows.map((li) => li.dataset.depth)).toEqual(["0", "1", "0"]);
    expect(rows[0]).toHaveTextContent("Délai pour contester un congé de bail");
    expect(
      within(child).getByRole("button", {
        name: "Supprimer « Et si le bail est commercial ? »",
      }),
    ).toBeInTheDocument();
  });

  it("marks a dossier shared with the user and offers no delete", async () => {
    const shared = { ...researchSummariesFixture[0], shared_by: "sebastien" };
    mockFetch(
      withProjectLists((url) =>
        url.startsWith("/api/project/research/?")
          ? { body: { count: 1, next: null, active: 0, results: [shared] } }
          : { status: 599, body: { detail: `Unexpected ${url}` } },
      ),
    );
    renderApp(routes.dossiers);
    const row = (
      await screen.findByRole("link", { name: shared.title })
    ).closest("li") as HTMLElement;
    expect(within(row).getByText("De sebastien")).toBeInTheDocument();
    expect(
      within(row).queryByRole("button", { name: /Supprimer/ }),
    ).not.toBeInTheDocument();
  });
});

describe("DossierPage", () => {
  it("opens on the answer, toggles to its sources and keeps the view in the URL", async () => {
    const user = userEvent.setup();
    mockFetch(backend);
    renderApp("/dossiers/12/");
    const steps = await screen.findByRole("navigation", {
      name: "Étapes du dossier",
    });
    expect(within(steps).getAllByRole("button")).toHaveLength(4);
    const answer = within(steps).getByRole("button", { name: /Réponse/ });
    expect(answer).toHaveAttribute("aria-current", "step");
    expect(answer).toHaveTextContent("Vérifiée");
    expect(
      await screen.findByRole("region", { name: "L'essentiel" }),
    ).toBeInTheDocument();

    const views = screen.getByRole("group", {
      name: "Affichage de la réponse",
    });
    const memoView = within(views).getByRole("button", { name: "Mémo" });
    const sourcesView = within(views).getByRole("button", { name: /^Sources/ });
    expect(memoView).toHaveAttribute("aria-pressed", "true");
    expect(sourcesView).toHaveTextContent(/Sources\s*\d+/);

    await user.click(sourcesView);
    expect(sourcesView).toHaveAttribute("aria-pressed", "true");
    expect(location()).toBe("/dossiers/12/?view=sources");
    expect(
      await screen.findByRole("heading", { name: /Jurisprudence citée/ }),
    ).toBeInTheDocument();
    // The memo stays mounted, hidden, so nothing in it is lost.
    expect(
      screen.getByRole("region", { name: "L'essentiel", hidden: true }),
    ).not.toBeVisible();

    await user.click(memoView);
    expect(location()).toBe("/dossiers/12/");
    expect(screen.getByRole("region", { name: "L'essentiel" })).toBeVisible();
  });

  it("shows each step's state, with a count, and opens the steps", async () => {
    const user = userEvent.setup();
    mockFetch(backend);
    renderApp("/dossiers/12/");
    const steps = await screen.findByRole("navigation", {
      name: "Étapes du dossier",
    });
    const step = (name: RegExp) => within(steps).getByRole("button", { name });
    expect(step(/Question/)).toHaveTextContent("Posée");
    expect(step(/Décisions/)).toHaveTextContent(/\d+ décisions?/);
    // A research of before has no themes: they are to start.
    expect(step(/Thèmes/)).toHaveTextContent("À lancer");
    expect(within(steps).queryByRole("button", { name: /Interroger/ })).toBeNull();

    await user.click(step(/Question/));
    expect(location()).toBe("/dossiers/12/?tab=question");
    expect(step(/Question/)).toHaveAttribute("aria-current", "step");
    expect(step(/Réponse/)).not.toHaveAttribute("aria-current");
    expect(screen.getByText("Périmètre de la recherche")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Modifier la question/ }),
    ).toHaveAttribute("href", expect.stringMatching(/^\/dossiers\/new\/\?q=/));

    // The hint under a step opens the next one.
    await user.click(
      screen.getByRole("button", { name: /Voir les décisions/ }),
    );
    expect(location()).toBe("/dossiers/12/?tab=decisions");
    await user.click(screen.getByRole("button", { name: /Voir les thèmes/ }));
    expect(location()).toBe("/dossiers/12/?tab=themes");
    await user.click(screen.getByRole("button", { name: /Lire la réponse/ }));
    expect(location()).toBe("/dossiers/12/");
  });

  it("guides the next steps after the memo", async () => {
    const user = userEvent.setup();
    mockFetch(backend);
    renderApp("/dossiers/12/");
    const guide = await screen.findByRole("navigation", {
      name: "Et maintenant ?",
    });
    await user.click(
      within(guide).getByRole("button", { name: /Vérifier les sources/ }),
    );
    expect(location()).toBe("/dossiers/12/?view=sources");
    await user.click(
      screen.getByRole("button", { name: "Mémo", pressed: false }),
    );
    await user.click(
      within(guide).getByRole("button", { name: /Explorer les thèmes/ }),
    );
    expect(location()).toBe("/dossiers/12/?tab=themes");
    await user.click(screen.getByRole("button", { name: /Réponse/ }));
    await user.click(
      within(guide).getByRole("button", { name: /Choisir et mettre à jour/ }),
    );
    expect(location()).toBe("/dossiers/12/?tab=decisions");
  });

  it("asks the dossier or the decisions under the memo", async () => {
    const user = userEvent.setup();
    mockFetch(backend);
    renderApp("/dossiers/12/");
    const ask = await screen.findByRole("region", {
      name: "Poser une question",
    });
    const target = within(ask).getByRole("group", {
      name: "À qui poser la question",
    });
    const dossier = within(target).getByRole("button", { name: "Au dossier" });
    const decisions = within(target).getByRole("button", {
      name: "Aux décisions",
    });
    expect(dossier).toHaveAttribute("aria-pressed", "true");
    expect(within(ask).getByRole("textbox")).toBeInTheDocument();

    await user.click(decisions);
    expect(location()).toBe("/dossiers/12/?ask=decisions");
    expect(decisions).toHaveAttribute("aria-pressed", "true");
    // A research of before has no themes yet: where to prepare them.
    await user.click(
      within(ask).getByRole("button", { name: "Aller à « Thèmes »" }),
    );
    expect(location()).toBe("/dossiers/12/?tab=themes");
  });

  it("counts the themes once they are ready", async () => {
    mockFetch(
      withProjectLists((url) => {
        if (url === "/api/project/research/12/") {
          return {
            body: researchFixture({
              analysis: {
                project_id: 40,
                mode: "found",
                query: "",
                is_finish: true,
                is_running: false,
                step: "",
                total_documents: 6,
                collected_documents: 6,
              },
            }),
          };
        }
        if (url === "/api/project/projects/40/overview/") {
          return {
            body: {
              project: { is_finish: true },
              cluster_summaries: [{ cluster_id: 1 }, { cluster_id: 2 }],
              no_clusters: false,
            },
          };
        }
        return backend(url, undefined);
      }),
    );
    renderApp("/dossiers/12/");
    const steps = await screen.findByRole("navigation", {
      name: "Étapes du dossier",
    });
    await waitFor(() =>
      expect(
        within(steps).getByRole("button", { name: /Thèmes/ }),
      ).toHaveTextContent("2 thèmes"),
    );
  });

  it("lists the statutes and decisions of the memo on Sources, with their links", async () => {
    mockFetch(backend);
    renderApp("/dossiers/12/?view=sources");
    const caseLaw = (
      await screen.findByRole("heading", { name: /Jurisprudence citée/ })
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
      within(row).getByRole("link", {
        name: "Ouvrir la décision : 6B_1234/2020",
      }),
    ).toHaveAttribute(
      "href",
      expect.stringMatching(
        /^\/decision\/bundesgericht\/FIXTURE_CH_BGer_6B-1234-2020\/\?q=/,
      ),
    );
    expect(
      within(row).getByRole("link", {
        name: "Décisions qui citent 6B_1234/2020",
      }),
    ).toHaveAttribute(
      "href",
      "/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/?view=cited-by",
    );

    const statutes = screen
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

  it("opens on the progress while the research runs, the other steps waiting", async () => {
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
    renderApp("/dossiers/12/?view=sources");
    expect(
      await screen.findByText(/Vous pouvez quitter cette page/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("group", { name: "Affichage de la réponse" }),
    ).not.toBeInTheDocument();
    const steps = screen.getByRole("navigation", { name: "Étapes du dossier" });
    const answer = within(steps).getByRole("button", { name: /Réponse/ });
    expect(answer).toHaveAttribute("aria-current", "step");
    expect(answer).toHaveTextContent("En cours · 50 %");
    for (const name of [/Décisions/, /Thèmes/]) {
      const step = within(steps).getByRole("button", { name });
      expect(step).toHaveAttribute("aria-disabled", "true");
      expect(step).toHaveTextContent("Pas encore");
      expect(step).toHaveAccessibleDescription(
        "Disponible quand la recherche est terminée.",
      );
    }
  });

  it("shows the stepper's shape while the dossier loads", async () => {
    mockFetch(
      withProjectLists((url) =>
        url === "/api/project/research/12/"
          ? new Promise(() => {})
          : { body: { count: 0, next: null, active: 0, results: [] } },
      ),
    );
    renderApp(routes.dossier(12));
    expect(await screen.findByTestId("stepper-skeleton")).toBeInTheDocument();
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
      expect(
        await screen.findByText(/Vous pouvez quitter cette page/),
      ).toBeInTheDocument();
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
