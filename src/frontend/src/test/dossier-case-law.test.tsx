import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { normalizeMemo, type FoundDecision } from "@/api/research";
import { App } from "@/app/app";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { caseLawRows, filterCaseLaw, NO_FILTERS } from "@/lib/found-decisions";
import { withProjectLists } from "@/test/fixtures/projects";
import {
  researchFixture,
  researchMemoFixture,
} from "@/test/fixtures/research-memo";
import {
  fetchBody,
  fetchCalls,
  mockFetch,
  type MockHandler,
} from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";
import { SOURCES } from "@/test/fixtures/sources";
import { mapped } from "@/test/fixtures/overview";

const location = () => screen.getByTestId("location").textContent;

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/dossiers/12/",
}));

function found(overrides: Partial<FoundDecision>): FoundDecision {
  return {
    citation: "ACPR/1/2020",
    source: "chambre_penale",
    record_key: "ACPR_1_2020",
    court: "Chambre pénale de recours",
    level: "cantonal",
    canton: "GE",
    decision_date: "2020-05-04",
    language: "fr",
    title: "Indemnité pour détention",
    rank: 1,
    issues: ["I1"],
    read: false,
    ...overrides,
  };
}

/** The fixture memo with three decisions found: one read (S1), two not. */
const memo = {
  ...researchMemoFixture,
  search_trace: {
    ...researchMemoFixture.search_trace,
    found: [
      found({
        citation: "6B_1234/2020",
        source: "bundesgericht",
        record_key: "FIXTURE_CH_BGer_6B-1234-2020",
        court: "Tribunal fédéral",
        level: "federal",
        canton: "CH",
        decision_date: "2021-03-01",
        rank: 1,
        read: true,
      }),
      found({ rank: 2, decision_date: "2019-01-01", issues: ["I2"] }),
      found({
        citation: "AARP/9/2024",
        record_key: "AARP_9_2024",
        court: "Chambre pénale d'appel et de révision",
        title: "Détention excessive",
        rank: 3,
        decision_date: "2024-02-02",
      }),
    ],
  },
};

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

type Extra = (url: string) => { status?: number; body: unknown } | undefined;

function backend(extra: Extra = () => undefined): MockHandler {
  return withProjectLists((url) => {
    const answer = extra(url);
    if (answer) return answer;
    if (url === "/api/project/research/12/") {
      return { body: researchFixture({ result: memo }) };
    }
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
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
  __setAppContextForTests(null);
});

describe("caseLawRows", () => {
  it("lists the decisions found first, then those read that no search ranked", () => {
    const rows = caseLawRows(memo);
    expect(rows.slice(0, 3).map((row) => row.citation)).toEqual([
      "6B_1234/2020",
      "ACPR/1/2020",
      "AARP/9/2024",
    ]);
    // S2 to S4 were read but not in the list found.
    expect(rows).toHaveLength(3 + memo.case_law.length - 1);
    expect(rows[0].status).not.toBe("found");
    expect(rows[0].holding).toContain("CHF 200 par jour");
    expect(rows[1].status).toBe("found");
    expect(rows.slice(3).every((row) => row.rank === null)).toBe(true);
  });

  it("filters by status, issue and words, and sorts by date", () => {
    const rows = caseLawRows(memo);
    const foundOnly = filterCaseLaw(rows, { ...NO_FILTERS, status: "found" });
    expect(foundOnly.map((row) => row.citation)).toEqual([
      "ACPR/1/2020",
      "AARP/9/2024",
    ]);
    expect(
      filterCaseLaw(rows, { ...NO_FILTERS, text: "detention excessive" }).map(
        (row) => row.citation,
      ),
    ).toEqual(["AARP/9/2024"]);
    expect(
      filterCaseLaw(rows, { ...NO_FILTERS, issue: "I2", status: "found" }).map(
        (row) => row.citation,
      ),
    ).toEqual(["ACPR/1/2020"]);
    const byDate = filterCaseLaw(foundOnly, { ...NO_FILTERS, sort: "date" });
    expect(byDate.map((row) => row.citation)).toEqual([
      "AARP/9/2024",
      "ACPR/1/2020",
    ]);
  });

  it("falls back on the first candidates of an older memo", () => {
    const older = normalizeMemo({
      ...researchMemoFixture,
      case_law: [],
      search_trace: {
        candidates: {
          ranked: [
            {
              citation: "6B_1/2020",
              source: "bundesgericht",
              record_key: "6B_1_2020",
              level: "federal",
              rank: 1,
              read: false,
            },
          ],
        },
      },
    });
    expect(caseLawRows(older).map((row) => row.citation)).toEqual([
      "6B_1/2020",
    ]);
  });
});

describe("the steps « Décisions » and « Thèmes »", () => {
  it("lists every decision found with its link and filters them", async () => {
    const user = userEvent.setup();
    mockFetch(backend());
    renderApp("/dossiers/12/?tab=decisions");

    expect(
      await screen.findByRole("heading", {
        name: "Décisions trouvées",
        level: 2,
      }),
    ).toBeInTheDocument();
    // The themes are a step of their own now.
    expect(
      screen.queryByRole("button", { name: /Analyser ces \d+ décisions/ }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/décisions sur/)).toHaveTextContent(
      `${memo.case_law.length + 2} décisions sur ${memo.case_law.length + 2}`,
    );
    expect(
      screen.getByRole("link", { name: "Ouvrir la décision AARP/9/2024" }),
    ).toHaveAttribute("href", "/decision/chambre_penale/AARP_9_2024/");

    await user.type(
      screen.getByRole("searchbox", { name: "Filtrer les décisions" }),
      "excessive",
    );
    expect(screen.getByText(/décisions? sur/)).toHaveTextContent(
      `1 décision sur ${memo.case_law.length + 2}`,
    );
    await user.click(
      screen.getByRole("button", { name: /Effacer les filtres/ }),
    );
    expect(
      screen.getByRole("link", { name: "Ouvrir la décision ACPR/1/2020" }),
    ).toBeInTheDocument();
  });

  it("starts the analysis and shows its progress", async () => {
    const user = userEvent.setup();
    const fetchMock = mockFetch(
      backend((url) => {
        if (url === "/api/project/research/12/analysis/") {
          return {
            status: 201,
            body: {
              analysis: {
                project_id: 40,
                is_finish: false,
                is_running: true,
                step: "getting_documents",
                total_documents: 6,
                collected_documents: 0,
              },
            },
          };
        }
        if (url === "/api/project/projects/40/overview/") {
          return { body: { redirect_url: "/dossiers/" } };
        }
        return undefined;
      }),
    );
    renderApp("/dossiers/12/?tab=themes");

    await user.click(
      await screen.findByRole("button", { name: /Analyser ces \d+ décisions/ }),
    );
    await waitFor(() =>
      expect(fetchCalls(fetchMock)).toContain(
        "POST /api/project/research/12/analysis/",
      ),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: /Analyser ces \d+ décisions/ }),
      ).not.toBeInTheDocument(),
    );
  });

  it("does not start an edited query on the count of the one before", async () => {
    const user = userEvent.setup();
    let release: () => void = () => undefined;
    const gate = new Promise<void>((done) => {
      release = done;
    });
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "avocate@example.ch" },
      search: { sources: SOURCES },
    });
    const handler = backend();
    mockFetch(async (url, init) => {
      if (url !== "/api/project/search/preview/") return handler(url, init);
      await gate;
      return {
        body: {
          total_documents: 42,
          can_continue: true,
          can_cluster: true,
          clustering_min_documents: 20,
          max_documents: 10000,
          unsupported_language_documents: 0,
        },
      };
    });
    renderApp("/dossiers/12/?tab=themes");
    await user.click(
      await screen.findByRole("button", { name: /mots-clés/i }),
    );
    const box = screen.getByLabelText("Requête booléenne");
    await user.type(box, "bail");
    const count = screen.getByRole("button", { name: "Compter les décisions" });
    await user.click(count);
    await user.type(box, " AND loyer");
    release();
    await waitFor(() => expect(count).toBeEnabled());
    expect(screen.queryByText(/^Décisions correspondantes : 42/)).toBeNull();
    // Back to the query counted: its count holds.
    await user.clear(box);
    await user.type(box, "bail");
    expect((await screen.findAllByText(/^Décisions correspondantes : 42/)).length).toBeGreaterThan(0);
  });

  it("analyses a keyword query: draft, count, then start", async () => {
    const user = userEvent.setup();
    const fetchMock = mockFetch(
      backend((url) => {
        if (url === "/api/project/search/convert-query/") {
          return {
            body: { query: '"détention" AND "indemnité"', languages: ["fr"] },
          };
        }
        if (url === "/api/project/search/preview/") {
          return {
            body: {
              project_name: "x",
              selected_indices: ["chambre_penale"],
              natural_language_query: "",
              query: '"détention" AND "indemnité"',
              range_begin_date: "2000-01-01",
              range_end_date: "2026-12-16",
              total_documents: 42,
              unsupported_language_documents: 0,
              clustering_min_documents: 20,
              max_documents: 10000,
              can_cluster: true,
              can_continue: true,
            },
          };
        }
        if (url === "/api/project/research/12/analysis/") {
          return {
            status: 201,
            body: {
              analysis: {
                project_id: 41,
                mode: "keywords",
                query: '"détention" AND "indemnité"',
                is_finish: false,
                is_running: true,
                step: "getting_documents",
                total_documents: 42,
                collected_documents: 0,
              },
            },
          };
        }
        if (url === "/api/project/projects/41/overview/") {
          return { body: { redirect_url: "/dossiers/" } };
        }
        return undefined;
      }),
    );
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "avocate@example.ch" },
      search: { sources: SOURCES },
    });
    renderApp("/dossiers/12/?tab=themes");

    await user.click(
      await screen.findByRole("button", { name: /Par mots-clés/ }),
    );
    await user.click(
      screen.getByRole("button", { name: /Rédiger depuis la question/ }),
    );
    const query = screen.getByRole("textbox", { name: "Requête booléenne" });
    await waitFor(() =>
      expect(query).toHaveValue('"détention" AND "indemnité"'),
    );
    await user.click(screen.getByRole("button", { name: /Compter/ }));
    expect(
      await screen.findByText("Décisions correspondantes : 42."),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Analyser ces décisions" }),
    );
    await waitFor(() =>
      expect(fetchCalls(fetchMock)).toContain(
        "POST /api/project/research/12/analysis/",
      ),
    );
    const call = fetchMock.mock.calls.find(([url]) =>
      String(url).endsWith("/research/12/analysis/"),
    );
    const body = JSON.parse(String((call?.[1] as RequestInit).body));
    expect(body.replace).toBe(false);
    expect(body.keywords.query).toBe('"détention" AND "indemnité"');
    expect(body.keywords.selected_indices.length).toBeGreaterThan(0);
  });

  it("refuses a keyword query matching more than an analysis collects", async () => {
    const user = userEvent.setup();
    mockFetch(
      backend((url) => {
        if (url === "/api/project/search/preview/") {
          return {
            body: {
              project_name: "x",
              selected_indices: ["chambre_penale"],
              natural_language_query: "",
              query: "contrat",
              range_begin_date: "2000-01-01",
              range_end_date: "2026-12-16",
              total_documents: 12000,
              unsupported_language_documents: 0,
              clustering_min_documents: 20,
              max_documents: 10000,
              can_cluster: true,
              can_continue: false,
            },
          };
        }
        return undefined;
      }),
    );
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "avocate@example.ch" },
      search: { sources: SOURCES },
    });
    renderApp("/dossiers/12/?tab=themes");

    await user.click(
      await screen.findByRole("button", { name: /Par mots-clés/ }),
    );
    await user.type(
      screen.getByRole("textbox", { name: "Requête booléenne" }),
      "contrat",
    );
    await user.click(screen.getByRole("button", { name: /Compter/ }));
    expect(
      await screen.findByText(/plus que les .* qu’une analyse peut réunir/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Analyser ces décisions" }),
    ).not.toBeInTheDocument();
  });

  it("says the themes are being prepared while their analysis runs", async () => {
    mockFetch(
      backend((url) => {
        if (url === "/api/project/research/12/") {
          return {
            body: researchFixture({
              result: memo,
              analysis: {
                project_id: 40,
                mode: "found",
                query: "",
                is_finish: false,
                is_running: true,
                step: "getting_documents",
                total_documents: 6,
                collected_documents: 0,
              },
            }),
          };
        }
        if (url === "/api/project/projects/40/overview/") {
          return { body: { redirect_url: "/dossiers/" } };
        }
        return undefined;
      }),
    );
    renderApp("/dossiers/12/?tab=themes");

    expect(
      await screen.findByText("Les thèmes sont en préparation"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Analyser ces \d+ décisions/ }),
    ).not.toBeInTheDocument();
    const steps = screen.getByRole("navigation", { name: "Étapes du dossier" });
    expect(
      within(steps).getByRole("button", { name: /Thèmes/ }),
    ).toHaveTextContent("En préparation");
  });

  it("points the question to the decisions to the themes before there are any", async () => {
    const user = userEvent.setup();
    mockFetch(backend());
    renderApp("/dossiers/12/?tab=ask");

    expect(await screen.findByText("Pas encore de thèmes")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Aller à/ }));
    const steps = screen.getByRole("navigation", { name: "Étapes du dossier" });
    expect(
      within(steps).getByRole("button", { name: /Thèmes/ }),
    ).toHaveAttribute("aria-current", "step");
  });
});

describe("« Mettre à jour avec ma sélection »", () => {
  /** The row of a decision in the step « Décisions ». */
  const rowOf = (citation: string) =>
    screen
      .getByRole("link", { name: `Ouvrir la décision ${citation}` })
      .closest("li") as HTMLElement;

  it("updates the research with the decisions marked, then opens it", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(
      backend((url) => {
        if (url === "/api/project/research/12/rerun/") {
          return { status: 202, body: researchFixture({ id: 13 }) };
        }
        if (url === "/api/project/research/13/") {
          return { body: researchFixture({ id: 13, status: "running" }) };
        }
        return undefined;
      }),
    );
    renderApp("/dossiers/12/?tab=decisions");

    await screen.findByRole("heading", { name: "Décisions trouvées" });
    expect(screen.queryByText(/Votre sélection/)).not.toBeInTheDocument();
    const toRead = within(rowOf("AARP/9/2024")).getByRole("button", {
      name: "À lire",
    });
    await user.click(toRead);
    expect(toRead).toHaveAttribute("aria-pressed", "true");
    await user.click(
      within(rowOf("ACPR/1/2020")).getByRole("button", { name: "Écarter" }),
    );
    expect(screen.getByText(/Votre sélection/)).toHaveTextContent(
      "1 à lire, 1 à écarter",
    );
    // The choices survive a reload of the dossier.
    expect(window.localStorage.getItem("literev:dossier-choices:12")).toContain(
      "AARP_9_2024",
    );

    await user.click(
      screen.getByRole("button", { name: /Mettre à jour avec ma sélection/ }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(
      within(dialog).getByRole("button", {
        name: /Mettre à jour avec ma sélection/,
      }),
    );
    await waitFor(() =>
      expect(fetchCalls(fetch)).toContain("GET /api/project/research/13/"),
    );
    const post = fetchCalls(fetch).indexOf(
      "POST /api/project/research/12/rerun/",
    );
    expect(fetchBody(fetch, post)).toEqual({
      read: [
        {
          source: "chambre_penale",
          record_key: "AARP_9_2024",
          citation: "AARP/9/2024",
        },
      ],
      exclude: [
        {
          source: "chambre_penale",
          record_key: "ACPR_1_2020",
          citation: "ACPR/1/2020",
        },
      ],
    });
    expect(
      window.localStorage.getItem("literev:dossier-choices:12"),
    ).toBeNull();
  });

  it("clears a choice clicked twice and starts from the research's own selection", async () => {
    const user = userEvent.setup();
    mockFetch(
      backend((url) =>
        url === "/api/project/research/12/"
          ? {
              body: researchFixture({
                result: memo,
                options: {
                  sources: [],
                  languages: [],
                  read: [],
                  exclude: [
                    {
                      source: "chambre_penale",
                      record_key: "ACPR_1_2020",
                      citation: "ACPR/1/2020",
                    },
                  ],
                },
              }),
            }
          : undefined,
      ),
    );
    renderApp("/dossiers/12/?tab=decisions");

    await screen.findByRole("heading", { name: "Décisions trouvées" });
    const exclude = within(rowOf("ACPR/1/2020")).getByRole("button", {
      name: "Écarter",
    });
    expect(exclude).toHaveAttribute("aria-pressed", "true");
    // The dossier was updated with this selection: nothing to update yet.
    expect(screen.queryByText(/Votre sélection/)).not.toBeInTheDocument();
    await user.click(exclude);
    expect(exclude).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText(/Votre sélection/)).toHaveTextContent(
      "0 à lire, 0 à écarter",
    );
  });

  it("marks decisions from the theme map, in the dossier and outside it", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(
      backend((url) => {
        if (url === "/api/project/research/12/") {
          return {
            body: researchFixture({
              result: memo,
              analysis: {
                project_id: 40,
                mode: "found",
                query: "",
                is_finish: true,
                is_running: false,
                step: "",
                total_documents: 3,
                collected_documents: 3,
              },
            }),
          };
        }
        if (url === "/api/project/projects/40/overview/") {
          return { body: mapped() };
        }
        if (url === "/api/project/projects/40/neighbours/11/") {
          return {
            body: {
              document_id: 11,
              neighbours: [
                {
                  document_id: 12,
                  source: "atf",
                  record_key: "k12",
                  citation: "ATF 146 IV 12",
                  year: 2020,
                  similarity: 0.9,
                },
              ],
            },
          };
        }
        if (url === "/api/project/projects/40/neighbours/11/outside/") {
          return {
            body: {
              document_id: 11,
              neighbours: [
                {
                  source: "chambre_civile",
                  record_key: "ACJC_7_2022",
                  citation: "ACJC/7/2022",
                  court: "Cour de justice",
                  title: "",
                  year: 2022,
                  similarity: 0.7,
                },
              ],
            },
          };
        }
        return undefined;
      }),
    );
    renderApp("/dossiers/12/?tab=themes");

    const map = await screen.findByRole("group", {
      name: "Carte de 3 décisions en 2 thèmes",
    });
    await user.click(map.querySelectorAll("circle")[0]);
    const region = await screen.findByRole("region", {
      name: "ATF 146 IV 11 · 2020",
    });
    await user.click(within(region).getByRole("button", { name: "Écarter" }));
    await user.click(
      await within(region).findByRole("button", {
        name: "À lire : ACJC/7/2022",
      }),
    );
    expect(
      within(region).getByRole("link", { name: "ACJC/7/2022" }),
    ).toHaveAttribute("href", "/decision/chambre_civile/ACJC_7_2022/");
    expect(screen.getByText(/Votre sélection/)).toHaveTextContent(
      "1 à lire, 1 à écarter",
    );
    expect(fetchCalls(fetch)).toContain(
      "GET /api/project/projects/40/neighbours/11/outside/",
    );
  });
});

describe("« Nouvelle analyse » on a shared dossier", () => {
  function withAnalysis(sharedBy: string | null): MockHandler {
    return backend((url) => {
      if (url === "/api/project/research/12/") {
        return {
          body: researchFixture({
            result: memo,
            shared_by: sharedBy,
            analysis: {
              project_id: 40,
              mode: "found",
              query: "",
              is_finish: true,
              is_running: false,
              step: "",
              total_documents: 3,
              collected_documents: 3,
            },
          }),
        };
      }
      if (url === "/api/project/projects/40/overview/") {
        return { body: mapped() };
      }
      return undefined;
    });
  }

  it("is offered to the owner", async () => {
    mockFetch(withAnalysis(null));
    renderApp("/dossiers/12/?tab=themes");

    expect(
      await screen.findByRole("button", { name: /Nouvelle analyse/ }),
    ).toBeInTheDocument();
  });

  it("is not offered to a viewer: replacing deletes the owner's analysis", async () => {
    mockFetch(withAnalysis("sebastien"));
    renderApp("/dossiers/12/?tab=themes");

    expect(
      await screen.findByRole("group", {
        name: "Carte de 3 décisions en 2 thèmes",
      }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Nouvelle analyse/ }),
    ).not.toBeInTheDocument();
  });
});

describe("the themes of a research dossier", () => {
  /** The found decisions on the map: ACPR/1/2020 in theme 1, AARP/9/2024 in 2. */
  function themed(): Extra {
    const overview = mapped();
    overview.map = [
      {
        ...overview.map[0],
        source: "chambre_penale",
        record_key: "ACPR_1_2020",
      },
      {
        ...overview.map[2],
        source: "chambre_penale",
        record_key: "AARP_9_2024",
      },
    ];
    return (url) => {
      if (url === "/api/project/research/12/") {
        return {
          body: researchFixture({
            result: memo,
            analysis: {
              project_id: 40,
              mode: "found",
              query: "",
              is_finish: true,
              is_running: false,
              step: "",
              total_documents: 3,
              collected_documents: 3,
            },
          }),
        };
      }
      if (url === "/api/project/projects/40/overview/") {
        return { body: overview };
      }
      return undefined;
    };
  }

  it("keeps the expert tools under « Avancé » and opens a theme's decisions", async () => {
    const user = userEvent.setup();
    mockFetch(backend(themed()));
    renderApp("/dossiers/12/?tab=themes");

    const advanced = await screen.findByRole("button", {
      name: /Outils avancés/,
    });
    expect(advanced).toHaveAttribute("aria-expanded", "false");
    // Plain: the theme's title, not its keywords.
    expect(
      screen.queryByText(/bail, congé, locataire/),
    ).not.toBeInTheDocument();

    const loyer = screen
      .getAllByRole("button", { name: /Voir ses décisions/ })
      .at(-1) as HTMLElement;
    await user.click(loyer);
    expect(location()).toBe("/dossiers/12/?tab=decisions&theme=2");
    expect(await screen.findByText(/décisions? sur/)).toHaveTextContent(
      `1 décision sur ${memo.case_law.length + 2}`,
    );
    expect(
      screen.getByRole("link", { name: "Ouvrir la décision AARP/9/2024" }),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: /Effacer les filtres/ }),
    );
    expect(location()).toBe("/dossiers/12/?tab=decisions");
    expect(
      screen.getByRole("link", { name: "Ouvrir la décision ACPR/1/2020" }),
    ).toBeInTheDocument();
  });

  it("asks a theme's decisions under the memo", async () => {
    const user = userEvent.setup();
    mockFetch(
      backend((url) => {
        const answer = themed()(url);
        if (answer) return answer;
        if (url.startsWith("/api/project/rag/40/context/")) {
          return { status: 404, body: { detail: "none" } };
        }
        return undefined;
      }),
    );
    renderApp("/dossiers/12/?tab=themes");
    await user.click(
      (
        await screen.findAllByRole("button", { name: /Interroger ce thème/ })
      )[0],
    );
    expect(location()).toMatch(/^\/dossiers\/12\/\?ask=decisions&scope=/);
    const ask = screen.getByRole("region", { name: "Poser une question" });
    expect(
      within(ask).getByRole("button", { name: "Aux décisions" }),
    ).toHaveAttribute("aria-pressed", "true");
  });
});

describe("the step « Question »", () => {
  it("lists the decisions the lawyer chose", async () => {
    mockFetch(
      backend((url) =>
        url === "/api/project/research/12/"
          ? {
              body: researchFixture({
                result: memo,
                options: {
                  sources: [],
                  languages: [],
                  read: [
                    {
                      source: "atf",
                      record_key: "ATF_1",
                      citation: "ATF 140 III 1",
                    },
                  ],
                  exclude: [],
                },
              }),
            }
          : undefined,
      ),
    );
    renderApp("/dossiers/12/?tab=question");

    expect(await screen.findByText("Lues en premier")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ATF 140 III 1" })).toHaveAttribute(
      "href",
      "/decision/atf/ATF_1/",
    );
    expect(screen.queryByText("Écartées")).not.toBeInTheDocument();
  });
});
