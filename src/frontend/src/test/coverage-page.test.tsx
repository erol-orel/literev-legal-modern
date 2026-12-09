import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { normalizeStatuteCitedBy, normalizeStatuteCoverage } from "@/api/statutes";
import { __setAppContextForTests, type Source } from "@/lib/context";
import { CoveragePage } from "@/pages/coverage-page";
import { mockFetch, type MockHandler } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

function source(
  value: string,
  label: string,
  level: Source["level"],
  canton: string,
  available = true,
): Source {
  return { value, label, level, canton, languages: ["fr"], available };
}

const SOURCES: Source[] = [
  source("bundesgericht", "Tribunal fédéral", "federal", "CH"),
  source("atf", "Arrêts publiés (ATF)", "federal", "CH"),
  source("vd_tc", "Tribunal cantonal (VD)", "cantonal", "VD"),
  source("ge_cj_014", "Cour de justice (GE), chambre civile", "cantonal", "GE"),
  source("zh_og", "Obergericht (ZH)", "cantonal", "ZH", false),
  source("echr", "Cour européenne des droits de l'homme", "international", ""),
  source("ch_wbk", "Commission de la concurrence", "administrative", "CH"),
  source("cas", "Tribunal arbitral du sport", "arbitration", ""),
];

const STATUSES = {
  sources: [
    {
      value: "bundesgericht",
      documents: 81234,
      earliest_decision_date: "2000-01-05",
      latest_decision_date: "2026-12-01",
    },
    {
      value: "atf",
      documents: 20894,
      earliest_decision_date: "1954-01-11",
      latest_decision_date: "2026-07-23",
    },
    {
      value: "vd_tc",
      documents: 1500,
      earliest_decision_date: "2008-02-01",
      latest_decision_date: "2026-11-10",
    },
    {
      value: "ge_cj_014",
      documents: 0,
      earliest_decision_date: null,
      latest_decision_date: null,
    },
    { value: "echr", documents: 3000 },
    { value: "ch_wbk", documents: 12 },
    { value: "cas", documents: 7 },
  ],
};

const STATUTES = {
  statutes: {
    acts: 30,
    articles: 7053,
    built_on: "2026-12-01",
    latest_version_date: "2026-11-01",
    catalogue_in_force_on: null,
  },
};

function backend(
  statutes: unknown = STATUTES,
  statuses: unknown = STATUSES,
): MockHandler {
  return (url) => {
    if (url === "/api/project/search/sources/") {
      return statuses === null
        ? { status: 503, body: { detail: "unavailable" } }
        : { body: statuses };
    }
    if (url === "/api/project/statutes/coverage/") return { body: statutes };
    return { status: 599, body: { detail: `Unexpected ${url}` } };
  };
}

function renderCoverage() {
  return render(
    <TestProviders initialEntry="/coverage/">
      <CoveragePage />
    </TestProviders>,
  );
}

function row(value: string): HTMLElement {
  const element = document.querySelector(`tr[data-source="${value}"]`);
  if (!element) throw new Error(`no row for ${value}`);
  return element as HTMLElement;
}

function cells(value: string): string[] {
  return Array.from(row(value).children).map((cell) => cell.textContent ?? "");
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
    search: { sources: SOURCES },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  __setAppContextForTests(null);
});

describe("CoveragePage", () => {
  it("lists each source with its decisions and dates, grouped like the source picker", async () => {
    mockFetch(backend());
    renderCoverage();
    expect(
      screen.getByRole("heading", { level: 1, name: "Source coverage" }),
    ).toBeInTheDocument();
    expect(
      screen
        .getAllByRole("heading", { level: 2 })
        .map((heading) => heading.textContent),
    ).toEqual([
      "Federal courts",
      "Cantonal courts",
      "International courts",
      "Administrative practice",
      "Arbitral tribunals",
      "Federal statutes (Fedlex)",
    ]);

    expect(await screen.findByText("81,234")).toBeInTheDocument();
    expect(cells("atf")).toEqual([
      "Arrêts publiés (ATF)",
      "20,894",
      "11 Jan 1954",
      "23 Jul 2026",
    ]);
    // A source without dated decisions, and one not imported here.
    expect(cells("ge_cj_014")).toEqual([
      "Cour de justice (GE), chambre civile",
      "0",
      "—",
      "—",
    ]);
    expect(cells("zh_og")).toEqual(["Obergericht (ZH)", "Not imported", "—", "—"]);

    // Cantons in French alphabetical order, each over its courts.
    const cantonal = screen.getByRole("table", { name: "Cantonal courts" });
    expect(
      within(cantonal)
        .getAllByRole("rowheader")
        .filter((header) => header.getAttribute("scope") === "rowgroup")
        .map((header) => header.textContent),
    ).toEqual(["Genève (GE)", "Vaud (VD)", "Zurich (ZH)"]);

    // The totals: the decisions of the sources searched here.
    expect(screen.getByText("106,647")).toBeInTheDocument();
    expect(
      screen.getByText("Governments and administrative authorities: practice, not case law."),
    ).toBeInTheDocument();
  });

  it("shows the size and build date of the statute index", async () => {
    mockFetch(backend());
    renderCoverage();
    const section = (
      await screen.findByRole("heading", { name: "Federal statutes (Fedlex)" })
    ).closest("div.space-y-3") as HTMLElement;
    expect(await within(section).findByText("7,053")).toBeInTheDocument();
    const facts = Object.fromEntries(
      within(section)
        .getAllByRole("term")
        .map((term) => [
          term.textContent,
          term.nextElementSibling?.textContent,
        ]),
    );
    expect(facts).toEqual({
      Acts: "30",
      Articles: "7,053",
      "Index built on": "01 Dec 2026",
      "Newest version indexed": "01 Nov 2026",
    });
  });

  it("shows « — » and says so when the cluster gave no count", async () => {
    // The search cluster was slow: no count for the Federal Court.
    const slow = {
      sources: STATUSES.sources.map((status) =>
        status.value === "bundesgericht"
          ? { value: "bundesgericht", documents: null }
          : status,
      ),
    };
    mockFetch(backend(STATUTES, slow));
    renderCoverage();
    expect(
      await screen.findByText(/did not give the number of decisions of 1 source/),
    ).toBeInTheDocument();
    expect(cells("bundesgericht")).toEqual(["Tribunal fédéral", "—", "—", "—"]);
    // Never « 0 »: the totals say they leave it out.
    const federal = screen
      .getByRole("heading", { level: 2, name: "Federal courts" })
      .closest("div") as HTMLElement;
    expect(federal).toHaveTextContent("≥ 20,894 decisions");
    expect(screen.getByText("≥ 25,413")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Retry" })).toHaveLength(1);
  });

  it("shows « — », not « … », when the counts cannot be loaded", async () => {
    mockFetch(backend(STATUTES, null));
    renderCoverage();
    expect(
      await screen.findByText(
        "The number of decisions per source could not be loaded.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("…")).toBeNull();
    expect(cells("vd_tc")).toEqual(["Tribunal cantonal (VD)", "—", "—", "—"]);
    expect(screen.getByRole("button", { name: "Retry" })).toBeEnabled();
  });

  it("says when the statute index is not available", async () => {
    mockFetch(backend({ statutes: null }));
    renderCoverage();
    expect(
      await screen.findByText(
        "The statute index is not available in this deployment.",
      ),
    ).toBeInTheDocument();
  });
});

describe("statute API normalizers", () => {
  it("keeps the usable parts of a statute « cited by » page", () => {
    const page = normalizeStatuteCitedBy({
      sr: "312.0",
      act: "CPP",
      article: "429",
      citation: "art. 429 CPP",
      since: "2011-01-01",
      total: 2,
      results: [
        {
          source: "vd_tc",
          record_key: "k",
          passages: [{ text: "art. 429 CPP", highlights: [[0, 12], [5, 2]] }],
          outcome: { value: "dismissed", basis: "operative", passage: "x" },
        },
        { citation: "no record key" },
        "garbage",
      ],
    });
    expect(page.page).toBe(1);
    expect(page.page_size).toBe(20);
    expect(page.results).toHaveLength(1);
    expect(page.results[0].passages[0].highlights).toEqual([[0, 12]]);
    expect(page.results[0].outcome?.value).toBe("dismissed");
    expect(normalizeStatuteCitedBy(null).results).toEqual([]);
    expect(normalizeStatuteCitedBy({ since: "soon" }).since).toBeNull();
  });

  it("reads the statute coverage, or null when the index is missing", () => {
    expect(normalizeStatuteCoverage({ statutes: null })).toBeNull();
    expect(normalizeStatuteCoverage("garbage")).toBeNull();
    expect(
      normalizeStatuteCoverage({
        statutes: { acts: 3, articles: -1, built_on: "2026-12-01T10:00:00Z" },
      }),
    ).toEqual({
      acts: 3,
      articles: 0,
      built_on: "2026-12-01",
      latest_version_date: null,
      catalogue_in_force_on: null,
    });
  });
});
