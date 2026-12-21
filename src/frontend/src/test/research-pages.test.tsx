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

import type { ProjectListItem } from "@/api/projects";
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
  finishedProjectFixture,
  runningProjectFixture,
  withProjectLists,
} from "@/test/fixtures/projects";
import {
  FIXTURE_QUESTION,
  researchFixture,
  researchPreviewFixture,
  researchSummariesFixture,
} from "@/test/fixtures/research-memo";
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

/**
 * The memo's feedback card, found by its disclosure text: role queries over
 * the whole memo page compute every element's accessible name and take
 * seconds on a slow CI runner, so they are run inside the card.
 */
async function feedbackCard(): Promise<HTMLElement> {
  const disclosure = await screen.findByText(
    /L’équipe LiteRev lit votre appréciation, votre commentaire/,
  );
  return disclosure.parentElement as HTMLElement;
}

/**
 * A backend for the research endpoints: the paginated list (`pageSize` rows
 * per page, `q` matched on title and question), detail sequence, create,
 * rerun and feedback; and the project lists (`projects`, none by default).
 */
function researchBackend(options: {
  details?: Research[];
  created?: Research;
  summaries?: ResearchSummary[];
  pageSize?: number;
  projects?: { running?: ProjectListItem[]; finished?: ProjectListItem[] };
}): MockHandler {
  let detailCall = 0;
  const deleted = new Set<number>();
  let feedback: unknown = {
    rating: null,
    comment: "",
    not_relevant: [],
    updated_at: null,
  };
  return withProjectLists((url, init) => {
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
  }, options.projects);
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
  it("sends a signed-in user from / to the dossiers, listed first in the sidebar", async () => {
    mockFetch(researchBackend({}));
    renderApp("/");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Dossiers" }),
    ).toBeInTheDocument();
    expect(location()).toBe("/dossiers/");
    const nav = screen
      .getAllByRole("link")
      .filter((link) => link.closest("nav"));
    expect(nav[0]).toHaveTextContent("Dossiers");
    expect(nav[0]).toHaveAttribute("href", "/dossiers/");
  });

  it("lists research and corpus analyses together, newest first, with progress", async () => {
    mockFetch(
      researchBackend({
        projects: {
          running: [runningProjectFixture],
          finished: [finishedProjectFixture],
        },
      }),
    );
    renderApp("/dossiers/");
    const memo = await screen.findByRole("link", {
      name: "Indemnisation pour 4,5 mois de détention provisoire",
    });
    expect(memo).toHaveAttribute("href", "/dossiers/12/");
    const list = memo.closest("ul") as HTMLElement;
    const rows = within(list).getAllByRole("listitem");
    // 10:00 research, 09:30 analysis, 09:00 research, then 1 November.
    expect(rows.map((row) => row.querySelector("a, p")?.textContent)).toEqual([
      "Indemnisation pour 4,5 mois de détention provisoire",
      "Bail commercial, résiliation",
      "Délai pour contester un congé de bail à Genève",
      "Détention provisoire GE 2020-2025",
    ]);
    // Analyses carry their kind and open their project page for now.
    expect(within(rows[1]).getByText("Analyse de corpus")).toBeInTheDocument();
    expect(within(rows[0]).queryByText("Analyse de corpus")).toBeNull();
    expect(
      within(rows[3]).getByRole("link", {
        name: "Détention provisoire GE 2020-2025",
      }),
    ).toHaveAttribute("href", "/project/7/");
    expect(within(rows[3]).getByText("42 décisions")).toBeInTheDocument();
    expect(within(list).getAllByText("Terminée")).toHaveLength(2);
    expect(within(list).getAllByText("En cours")).toHaveLength(2);
    // A running research shows how far it is without being opened…
    const bar = within(rows[2]).getByRole("progressbar", {
      name: "Avancement de la recherche",
    });
    expect(bar).toHaveAttribute("aria-valuenow", "62");
    expect(within(rows[2]).getByText("62% · Lecture")).toBeInTheDocument();
    // …and so does a running analysis, its step worded in the user's
    // language from its code, which can be restarted.
    expect(
      within(rows[1]).getByRole("progressbar", {
        name: "Collecte des décisions",
      }),
    ).toHaveAttribute("aria-valuenow", "30");
    expect(within(rows[1]).getByText("30/100")).toBeInTheDocument();
    expect(
      within(rows[1]).getByRole("button", {
        name: "Redémarrer « Bail commercial, résiliation »",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "4 dossiers" }),
    ).toBeInTheDocument();
    // The keyword search lives in the dossier now: no separate page.
    expect(
      screen.queryByRole("link", { name: /mots-clés/ }),
    ).not.toBeInTheDocument();
  });

  it("filters the corpus analyses by name or query, ignoring accents", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    mockFetch(
      researchBackend({
        projects: {
          running: [runningProjectFixture],
          finished: [finishedProjectFixture],
        },
      }),
    );
    renderApp("/dossiers/");
    await screen.findByRole("link", {
      name: "Détention provisoire GE 2020-2025",
    });
    await user.type(
      screen.getByLabelText("Filtrer les dossiers"),
      "resiliation",
    );
    await act(() => vi.advanceTimersByTimeAsync(400));
    await waitFor(() =>
      expect(
        screen.queryByRole("link", {
          name: "Détention provisoire GE 2020-2025",
        }),
      ).not.toBeInTheDocument(),
    );
    expect(
      screen.getByRole("link", { name: "Bail commercial, résiliation" }),
    ).toBeInTheDocument();
  });

  it("shows the composer, the coverage and where the keyword search went on the new dossier page", async () => {
    mockFetch(researchBackend({}));
    renderApp("/dossiers/new/");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Nouveau dossier" }),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Votre question juridique"),
    ).toBeInTheDocument();
    const footer = screen.getByRole("contentinfo");
    expect(
      within(footer).getByRole("link", { name: "Couverture des sources" }),
    ).toHaveAttribute("href", "/coverage/");
    expect(footer).toHaveTextContent(/étape « Thèmes »/);
  });

  it("deletes a dossier after confirmation", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(researchBackend({}));
    renderApp("/dossiers/");
    await user.click(
      await screen.findByRole("button", {
        name: "Supprimer « Indemnisation pour 4,5 mois de détention provisoire »",
      }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: "Supprimer ce dossier ?",
    });
    await user.click(within(dialog).getByRole("button", { name: "Supprimer" }));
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

  it("deletes a corpus analysis after confirmation", async () => {
    const user = userEvent.setup();
    const backend = researchBackend({
      projects: { finished: [finishedProjectFixture] },
    });
    const fetch = mockFetch((url, init) =>
      init?.method === "DELETE" && url === "/api/project/projects/7/"
        ? { status: 204 }
        : backend(url, init),
    );
    renderApp("/dossiers/");
    await user.click(
      await screen.findByRole("button", {
        name: "Supprimer « Détention provisoire GE 2020-2025 »",
      }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: "Supprimer ce dossier ?",
    });
    expect(dialog).toHaveTextContent("toutes ses données");
    await user.click(within(dialog).getByRole("button", { name: "Supprimer" }));
    await waitFor(() =>
      expect(fetchCalls(fetch)).toContain("DELETE /api/project/projects/7/"),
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
    renderApp("/dossiers/new/");
    const textbox = await screen.findByLabelText("Votre question juridique");
    await user.type(textbox, FIXTURE_QUESTION);
    fireEvent.keyDown(textbox, { key: "Enter", ctrlKey: true });

    await waitFor(() => expect(location()).toBe("/dossiers/12/"));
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
      screen.getByRole("list", { name: "Étapes de la recherche" }),
    ).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(
      await screen.findByRole("region", { name: "L'essentiel" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("list", { name: "Étapes de la recherche" }),
    ).not.toBeInTheDocument();
    // One « Exporter » menu: the note and the full dossier, Word or PDF.
    await user.click(screen.getByRole("button", { name: "Exporter" }));
    const menu = await screen.findByRole("menu");
    expect(
      within(menu)
        .getAllByRole("menuitem")
        .map((item) => [item.textContent, item.getAttribute("href")]),
    ).toEqual([
      ["Note (Word)", "/api/project/research/12/report.docx/?mode=note"],
      ["Note (PDF)", "/api/project/research/12/report.pdf/?mode=note"],
      [
        "Dossier complet (Word)",
        "/api/project/research/12/report.docx/?mode=full",
      ],
      [
        "Dossier complet (PDF)",
        "/api/project/research/12/report.pdf/?mode=full",
      ],
    ]);
    for (const item of within(menu).getAllByRole("menuitem")) {
      expect(item).toHaveAttribute("download");
    }
    await user.keyboard("{Escape}");
    // The document-by-document review is the « Décisions » step now.
    expect(
      screen.queryByRole("link", { name: /Ouvrir comme projet/ }),
    ).not.toBeInTheDocument();
  });

  it("offers a retry of the same question when the research failed", async () => {
    const user = userEvent.setup();
    const failed = researchFixture({
      id: 30,
      status: "failed",
      stage: "reading",
      error: "The language model did not answer in time.",
      options: {
        sources: ["bundesgericht"],
        languages: ["fr"],
        read: [],
        exclude: [],
      },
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
    renderApp("/dossiers/30/");
    expect(
      await screen.findByText("The language model did not answer in time."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Modifier la question/ }),
    ).toHaveAttribute("href", expect.stringMatching(/^\/dossiers\/new\/\?q=/));
    await user.click(screen.getByRole("button", { name: "Réessayer" }));
    await waitFor(() => expect(location()).toBe("/dossiers/31/"));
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
    renderApp("/dossiers/12/");
    const preview = await screen.findByRole("region", {
      name: "Trouvé jusqu’ici",
    });
    expect(screen.getByText("Écoulé 2:05")).toBeInTheDocument();
    await waitFor(() =>
      expect(document.title).toBe(
        "62% · Indemnisation pour 4,5 mois de détention provisoire · LiteRev Legal",
      ),
    );
    // The planner's issues and facts to establish come as the research
    // plan, said to be unchecked; its scenarios are left for the memo.
    const plan = within(preview).getByRole("region", {
      name: "Plan de recherche",
    });
    expect(plan).toHaveTextContent("non vérifié dans les sources");
    expect(
      within(plan).getByRole("region", { name: "Questions juridiques" }),
    ).toHaveTextContent("Montant du tort moral");
    expect(plan).toHaveTextContent("Issue de la procédure pénale");
    expect(within(preview).queryByText("Scénarios")).not.toBeInTheDocument();
    const statutes = within(preview).getByRole("region", {
      name: "Bases légales",
    });
    expect(statutes).toHaveTextContent("Art. 429 al. 1 CPP");
    expect(statutes).toHaveTextContent("(correspondance par mots-clés)");
    const decisions = within(preview).getByRole("region", {
      name: /Jurisprudence/,
    });
    expect(decisions).toHaveTextContent(
      "1 sur 3 lue · 87 trouvées par les recherches",
    );
    expect(decisions).toHaveTextContent("En attente de lecture");
    expect(decisions).toHaveTextContent("Lecture impossible");
    expect(decisions).toHaveTextContent("Extrait vérifié");
    expect(decisions).toHaveTextContent(/pertinence élevée/i);
    expect(decisions).toHaveTextContent(
      /Les références, extraits et montants de chaque considérant clé sont contrôlés dans la décision et les dispositions trouvées dès sa lecture, comme dans le mémo\./,
    );
    expect(
      within(decisions).getByRole("link", {
        name: "Ouvrir au passage : 6B_1234/2020",
      }),
    ).toHaveAttribute(
      "href",
      expect.stringMatching(/^\/decision\/bundesgericht\/FIXTURE_CH_BGer/),
    );

    // Every decision found can be gone through before the memo.
    const steps = screen.getByRole("navigation", { name: "Étapes du dossier" });
    expect(
      within(steps).getByRole("button", { name: /Décisions/ }),
    ).toHaveTextContent("2 décisions");
    fireEvent.click(
      within(decisions).getByRole("button", {
        name: "Parcourir les 2 décisions trouvées",
      }),
    );
    expect(
      await screen.findByText(/Recherche en cours : la liste est provisoire/),
    ).toBeInTheDocument();
    const list = screen.getByRole("region", { name: "Décisions trouvées" });
    expect(
      within(list).getByRole("link", { name: "Ouvrir la décision ACPR/7/2022" }),
    ).toBeInTheDocument();
    expect(list).toHaveTextContent("Lue");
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
    renderApp("/dossiers/12/");
    await user.click(
      await screen.findByRole("button", { name: /Mettre à jour/ }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: "Relancer cette recherche ?",
    });
    await user.click(within(dialog).getByRole("button", { name: "Relancer" }));
    await waitFor(() => expect(location()).toBe("/dossiers/50/"));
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
    renderApp("/dossiers/12/");
    await user.click(
      await screen.findByRole("button", { name: /Mettre à jour/ }),
    );
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Relancer" }));
    expect(
      await within(dialog).findByText(/already have 3 research running/),
    ).toBeInTheDocument();
    expect(location()).toBe("/dossiers/12/");
  });

  it("heads the memo with its forum, date and the question collapsed", async () => {
    const user = userEvent.setup();
    mockFetch(researchBackend({ details: [researchFixture()] }));
    renderApp("/dossiers/12/");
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

  it("lists the facts the lawyer gave under the question", async () => {
    const user = userEvent.setup();
    mockFetch(
      researchBackend({
        details: [
          researchFixture({
            facts: [
              {
                question: "La procédure a-t-elle été classée ?",
                answer: "Oui, en mars 2026",
              },
            ],
          }),
        ],
      }),
    );
    renderApp("/dossiers/12/");
    await user.click(
      await screen.findByRole("button", { name: "Afficher la question" }),
    );
    expect(screen.getByText("Faits précisés")).toBeVisible();
    expect(
      screen.getByText("Oui, en mars 2026", { exact: false }),
    ).toHaveTextContent(
      "La procédure a-t-elle été classée ? — Oui, en mars 2026",
    );
  });

  it("records the lawyer's feedback and decisions marked not relevant", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(researchBackend({ details: [researchFixture()] }));
    renderApp("/dossiers/12/");
    const card = await feedbackCard();
    await user.click(within(card).getByRole("button", { name: /^Utile/ }));
    await waitFor(() =>
      expect(fetchCalls(fetch)).toContain(
        "PUT /api/project/research/12/feedback/",
      ),
    );
    // The appendix is collapsed on screen: open it.
    const caseLaw = document.getElementById(
      "memo-annex-case-law",
    ) as HTMLElement;
    await user.click(
      within(caseLaw).getByRole("button", { name: /^Tout afficher/ }),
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
      within(card).getByRole("button", { name: /^Utile/ }),
    ).toHaveAttribute("aria-pressed", "true");

    await user.click(
      within(card).getByRole("button", { name: /Ajouter un commentaire/ }),
    );
    await user.type(
      within(card).getByLabelText("Commentaire pour l’équipe LiteRev"),
      "Il manque l'ATF 146 IV 231.",
    );
    await user.click(
      within(card).getByRole("button", { name: "Enregistrer le commentaire" }),
    );
    expect(
      await screen.findByText("Il manque l'ATF 146 IV 231."),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(/1 décision signalée comme non pertinente/),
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
    renderApp("/dossiers/12/");
    // Who reads the feedback is said before anything is typed.
    const card = await feedbackCard();
    expect(
      within(card).getByText(
        /L’équipe LiteRev lit votre appréciation, votre commentaire et les décisions signalées comme non pertinentes, avec la question, pour améliorer l’assistant\./,
      ),
    ).toBeVisible();
    await user.click(
      within(card).getByRole("button", { name: /Ajouter un commentaire/ }),
    );
    const editor = within(card).getByLabelText(
      "Commentaire pour l’équipe LiteRev",
    );
    expect(editor).toHaveAccessibleDescription(
      /L’équipe LiteRev lit votre appréciation, votre commentaire et les décisions signalées comme non pertinentes, avec la question, pour améliorer l’assistant\./,
    );
    await user.type(editor, "Il manque l'ATF 146 IV 231.");
    await user.click(
      within(card).getByRole("button", { name: "Enregistrer le commentaire" }),
    );
    await waitFor(() =>
      expect(fetchCalls(fetch)).toContain(
        "PUT /api/project/research/12/feedback/",
      ),
    );
    await waitFor(() =>
      expect(
        within(card).getByRole("button", {
          name: "Enregistrer le commentaire",
        }),
      ).toBeEnabled(),
    );
    expect(
      screen.getByLabelText("Commentaire pour l’équipe LiteRev"),
    ).toHaveValue("Il manque l'ATF 146 IV 231.");

    failing = false;
    await user.click(
      within(card).getByRole("button", { name: "Enregistrer le commentaire" }),
    );
    expect(
      await screen.findByText("Il manque l'ATF 146 IV 231."),
    ).toBeInTheDocument();
    expect(
      screen.queryByLabelText("Commentaire pour l’équipe LiteRev"),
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
    renderApp("/dossiers/12/");
    await user.click(
      await screen.findByRole("button", {
        name: "Quels intérêts courent sur l'indemnité pour tort moral ?",
      }),
    );
    await waitFor(() => expect(location()).toBe("/dossiers/40/"));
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
        stage: "done",
        progress: 100,
        created_at: "2026-11-30T10:00:00Z",
        parent: null,
      }),
    );
    const fetch = mockFetch(researchBackend({ summaries, pageSize: 20 }));
    renderApp("/dossiers/");
    const more = await screen.findByRole("button", {
      name: "Afficher plus (5 plus anciens)",
    });
    // The page's list (the sidebar's « Récents » repeats the newest five).
    const main = screen.getByRole("main");
    const list = within(main)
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
      screen.queryByRole("button", { name: /Afficher plus/ }),
    ).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Filtrer les dossiers"), "délai");
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(
      await within(main).findByRole("link", { name: "Délai de congé" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        within(main).getAllByRole("link", { name: /Question numéro|Délai/ }),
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
        stage: "done",
        progress: 100,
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
    renderApp("/dossiers/");
    await user.click(
      await screen.findByRole("button", {
        name: "Afficher plus (5 plus anciens)",
      }),
    );
    expect(
      await screen.findByText(
        "Les dossiers plus anciens n’ont pas pu être chargés.",
      ),
    ).toBeInTheDocument();
    const main = screen.getByRole("main");
    expect(
      within(main).getAllByRole("link", { name: /Question numéro/ }),
    ).toHaveLength(20);

    failing = false;
    await user.click(screen.getByRole("button", { name: /^Réessayer/ }));
    await waitFor(() =>
      expect(
        within(main).getAllByRole("link", { name: /Question numéro/ }),
      ).toHaveLength(25),
    );
    expect(
      screen.queryByText(
        "Les dossiers plus anciens n’ont pas pu être chargés.",
      ),
    ).not.toBeInTheDocument();
  });

  it("explains when a research does not exist", async () => {
    mockFetch(researchBackend({ details: [] }));
    renderApp("/dossiers/404/");
    expect(await screen.findByText("Dossier introuvable")).toBeInTheDocument();
  });

  it("rejects malformed research links without a request", async () => {
    const fetch = mockFetch(researchBackend({}));
    renderApp("/dossiers/abc/");
    expect(await screen.findByText("Lien invalide")).toBeInTheDocument();
    // Only the sidebar's recent dossiers (the list), no research asked for.
    expect(
      fetchCalls(fetch).filter(
        (call) => !call.startsWith("GET /api/project/research/?"),
      ),
    ).toEqual([]);
  });

  it("pre-fills the composer from ?q=", async () => {
    mockFetch(researchBackend({}));
    renderApp("/dossiers/new/?q=Question%20%C3%A0%20reprendre");
    expect(
      await screen.findByLabelText("Votre question juridique"),
    ).toHaveValue("Question à reprendre");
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
    renderApp("/dossiers/new/");
    await user.type(
      await screen.findByLabelText("Votre question juridique"),
      FIXTURE_QUESTION,
    );
    const submit = screen.getByRole("button", { name: "Lancer la recherche" });
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() => expect(location()).toBe("/dossiers/12/"));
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
    renderApp("/dossiers/12/");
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
    await waitFor(() => expect(location()).toBe("/dossiers/40/"));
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
    renderApp("/dossiers/12/");
    expect(
      await screen.findByRole("list", { name: "Étapes de la recherche" }),
    ).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(2100));
    expect(await screen.findByText("Dossier introuvable")).toBeInTheDocument();
    expect(
      screen.queryByRole("list", { name: "Étapes de la recherche" }),
    ).not.toBeInTheDocument();
  });

  it.each([401, 403])(
    "sends an expired session (%i) to the login page",
    async (status) => {
      mockFetch(() => ({
        status,
        body: { detail: "Authentication credentials were not provided." },
      }));
      renderApp("/dossiers/12/");
      expect(
        await screen.findByText(
          /Votre session a expiré\. Redirection vers la page de connexion…/,
        ),
      ).toBeInTheDocument();
      expect(assignLocation).toHaveBeenCalledWith(
        "/accounts/login/?next=%2Fdossiers%2F12%2F",
      );
    },
  );

  it("shows a readable message when the server keeps failing", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mockFetch(() => ({
      status: 502,
      body: "<html><body><h1>502 Bad Gateway</h1></body></html>",
    }));
    renderApp("/dossiers/12/");
    await act(() => vi.advanceTimersByTimeAsync(70_000));
    expect(
      await screen.findByText("Impossible de charger la recherche"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/serveur ne répond pas pour le moment \(erreur 502\)/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/<h1>/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Réessayer/ })).toBeEnabled();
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
    renderApp("/dossiers/13/");
    const box = await screen.findByRole("checkbox", {
      name: /Calculer la durée exacte/,
    });
    await user.click(box);
    expect(box).toBeChecked();
    await user.click(
      screen.getByRole("link", {
        name: /Complément à une recherche antérieure/,
      }),
    );
    await waitFor(() => expect(location()).toBe("/dossiers/12/"));
    expect(
      await screen.findByRole("checkbox", { name: /Calculer la durée exacte/ }),
    ).not.toBeChecked();
  });
});
