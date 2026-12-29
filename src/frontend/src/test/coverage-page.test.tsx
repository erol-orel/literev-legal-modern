import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  normalizeCantonalCoverage,
  normalizeCommentaryCoverage,
  normalizeStatuteCitedBy,
  normalizeStatuteCoverage,
} from "@/api/statutes";
import { __setAppContextForTests, type Source } from "@/lib/context";
import { formatDate, formatNumber } from "@/lib/utils";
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
  commentaries: {
    commentaries: 403,
    mapped: 390,
    acts: 24,
    paragraphs: 15812,
    latest_date: "2026-12-08",
    built_on: "2026-12-12",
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
  it("shows each source as a card with its figures on a phone", async () => {
    mockFetch(backend());
    renderCoverage();
    await screen.findAllByText(formatNumber(81234));
    const card = document.querySelector(
      '[data-source-card="atf"]',
    ) as HTMLElement;
    expect(card.closest(".sm\\:hidden")).not.toBeNull();
    expect(row("atf").closest(".sm\\:block")).not.toBeNull();
    expect(within(card).getByText("Arrêts publiés (ATF)")).toBeInTheDocument();
    expect(
      within(card)
        .getAllByRole("term")
        .map((term) => term.textContent),
    ).toEqual(["Décisions", "Plus ancienne", "Plus récente"]);
    expect(
      within(card)
        .getAllByRole("definition")
        .map((value) => value.textContent),
    ).toEqual([
      formatNumber(20894),
      formatDate("1954-01-11"),
      formatDate("2026-07-23"),
    ]);
    expect(
      screen.getByRole("group", { name: /^Genève/ }),
    ).toHaveTextContent("Cour de justice (GE), chambre civile");
  });

  it("lists each source with its decisions and dates, grouped like the source picker", async () => {
    mockFetch(backend());
    renderCoverage();
    expect(
      screen.getByRole("heading", { level: 1, name: "Couverture des sources" }),
    ).toBeInTheDocument();
    expect(
      screen
        .getAllByRole("heading", { level: 2 })
        .map((heading) => heading.textContent),
    ).toEqual([
      "Tribunaux fédéraux",
      "Tribunaux cantonaux",
      "Tribunaux internationaux",
      "Pratique administrative",
      "Tribunaux arbitraux",
      "Lois fédérales (Fedlex)",
      "Doctrine (Onlinekommentar.ch)",
    ]);

    // The table (from `sm`) and the phone cards both hold the figure.
    expect(await screen.findAllByText(formatNumber(81234))).toHaveLength(2);
    expect(cells("atf")).toEqual([
      "Arrêts publiés (ATF)",
      formatNumber(20894),
      formatDate("1954-01-11"),
      formatDate("2026-07-23"),
    ]);
    // A source without dated decisions, and one not imported here.
    expect(cells("ge_cj_014")).toEqual([
      "Cour de justice (GE), chambre civile",
      "0",
      "—",
      "—",
    ]);
    expect(cells("zh_og")).toEqual([
      "Obergericht (ZH)",
      "Non importé",
      "—",
      "—",
    ]);

    // Cantons in French alphabetical order, each over its courts.
    const cantonal = screen.getByRole("table", { name: "Tribunaux cantonaux" });
    expect(
      within(cantonal)
        .getAllByRole("rowheader")
        .filter((header) => header.getAttribute("scope") === "rowgroup")
        .map((header) => header.textContent),
    ).toEqual(["Genève (GE)", "Vaud (VD)", "Zurich (ZH)"]);

    // The totals: the decisions of the sources searched here.
    expect(screen.getByText(formatNumber(106647))).toBeInTheDocument();
    expect(
      screen.getByText(
        "Gouvernements et autorités administratives : pratique, non jurisprudence.",
      ),
    ).toBeInTheDocument();
  });

  it("shows the size and build date of the statute index", async () => {
    mockFetch(backend());
    renderCoverage();
    const section = (
      await screen.findByRole("heading", { name: "Lois fédérales (Fedlex)" })
    ).closest("div.space-y-3") as HTMLElement;
    expect(
      await within(section).findByText(formatNumber(7053)),
    ).toBeInTheDocument();
    const facts = Object.fromEntries(
      within(section)
        .getAllByRole("term")
        .map((term) => [
          term.textContent,
          term.nextElementSibling?.textContent,
        ]),
    );
    expect(facts).toEqual({
      Actes: "30",
      Articles: formatNumber(7053),
      "Index construit le": formatDate("2026-12-01"),
      "Version la plus récente indexée": formatDate("2026-11-01"),
    });
  });

  it("counts the commentaries indexed", async () => {
    mockFetch(backend());
    renderCoverage();
    const section = (
      await screen.findByRole("heading", {
        name: "Doctrine (Onlinekommentar.ch)",
      })
    ).closest("div.space-y-3") as HTMLElement;
    expect(await within(section).findByText("403")).toBeInTheDocument();
    const facts = Object.fromEntries(
      within(section)
        .getAllByRole("term")
        .map((term) => [
          term.textContent,
          term.nextElementSibling?.textContent,
        ]),
    );
    expect(facts).toEqual({
      Commentaires: "403",
      "Actes commentés": "24",
      "Numéros marginaux": formatNumber(15812),
      "Commentaire le plus récent": formatDate("2026-12-08"),
      "Index construit le": formatDate("2026-12-12"),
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
      await screen.findByText(
        /n’a pas donné à temps le nombre de décisions de 1 source/,
      ),
    ).toBeInTheDocument();
    expect(cells("bundesgericht")).toEqual(["Tribunal fédéral", "—", "—", "—"]);
    // Never « 0 »: the totals say they leave it out.
    const federal = screen
      .getByRole("heading", { level: 2, name: "Tribunaux fédéraux" })
      .closest("div") as HTMLElement;
    expect(federal).toHaveTextContent(`≥ ${formatNumber(20894)} décisions`);
    expect(screen.getByText(`≥ ${formatNumber(25413)}`)).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Réessayer" })).toHaveLength(
      1,
    );
  });

  it("shows « — », not « … », when the counts cannot be loaded", async () => {
    mockFetch(backend(STATUTES, null));
    renderCoverage();
    expect(
      await screen.findByText(
        "Le nombre de décisions par source n’a pas pu être chargé.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("…")).toBeNull();
    expect(cells("vd_tc")).toEqual(["Tribunal cantonal (VD)", "—", "—", "—"]);
    expect(screen.getByRole("button", { name: "Réessayer" })).toBeEnabled();
  });

  it("lists the Geneva statute index beside the federal one", async () => {
    mockFetch(
      backend({
        ...STATUTES,
        geneva_statutes: {
          acts: 33,
          articles: 4210,
          built_on: "2026-12-08",
          latest_version_date: "2026-11-21",
        },
      }),
    );
    renderCoverage();
    const section = (
      await screen.findByRole("heading", {
        name: "Lois genevoises (SILGENEVE)",
      })
    ).closest("div.space-y-3") as HTMLElement;
    const facts = Object.fromEntries(
      within(section)
        .getAllByRole("term")
        .map((term) => [
          term.textContent,
          term.nextElementSibling?.textContent,
        ]),
    );
    expect(facts).toEqual({
      Actes: "33",
      Articles: formatNumber(4210),
      "Index construit le": formatDate("2026-12-08"),
      "Version la plus récente indexée": formatDate("2026-11-21"),
    });
    // The page's total counts the articles of both indexes.
    expect(screen.getByText(formatNumber(7053 + 4210))).toBeInTheDocument();
  });

  it("lists the other cantons' statutes, one row per canton", async () => {
    mockFetch(
      backend({
        ...STATUTES,
        cantonal_statutes: [
          {
            canton: "BE",
            acts: 690,
            articles: 21000,
            built_on: "2026-12-21",
            latest_version_date: "2026-12-01",
          },
          {
            canton: "VS",
            acts: 650,
            articles: 18000,
            built_on: "2026-12-21",
            latest_version_date: "2026-11-01",
          },
        ],
      }),
    );
    renderCoverage();
    const table = (
      await screen.findByRole("heading", { name: "Lois des autres cantons" })
    ).closest("div.space-y-3") as HTMLElement;
    const rows = within(table)
      .getAllByRole("row")
      .slice(1)
      .map((row) =>
        within(row)
          .getAllByRole("cell")
          .map((cell) => cell.textContent),
      );
    expect(rows).toEqual([
      [formatNumber(690), formatNumber(21000), formatDate("2026-12-01")],
      [formatNumber(650), formatNumber(18000), formatDate("2026-11-01")],
    ]);
    expect(within(table).getByRole("rowheader", { name: "Berne" })).toBeTruthy();
    expect(within(table).getByRole("rowheader", { name: "Valais" })).toBeTruthy();
    // The page's total counts every statute index.
    expect(
      screen.getByText(formatNumber(7053 + 21000 + 18000)),
    ).toBeInTheDocument();
  });

  it("says when the statute or doctrine index is not available", async () => {
    mockFetch(backend({ statutes: null, commentaries: null }));
    renderCoverage();
    expect(
      await screen.findByText(
        "L’index des lois n’est pas disponible sur cette installation.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "L’index de la doctrine n’est pas disponible sur cette installation.",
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
          passages: [
            {
              text: "art. 429 CPP",
              highlights: [
                [0, 12],
                [5, 2],
              ],
            },
          ],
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
    expect(
      normalizeStatuteCoverage({ statutes: null }, "geneva_statutes"),
    ).toBeNull();
    expect(
      normalizeStatuteCoverage(
        { geneva_statutes: { acts: 33, articles: 4210 } },
        "geneva_statutes",
      )?.articles,
    ).toBe(4210);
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

  it("reads the cantons of the cantonal statute index", () => {
    expect(normalizeCantonalCoverage({ cantonal_statutes: null })).toEqual([]);
    expect(
      normalizeCantonalCoverage({
        cantonal_statutes: [
          { canton: "BE", acts: 2, articles: "x" },
          { acts: 3 },
          "garbage",
        ],
      }),
    ).toEqual([
      {
        canton: "BE",
        acts: 2,
        articles: 0,
        built_on: null,
        latest_version_date: null,
        catalogue_in_force_on: null,
      },
    ]);
  });

  it("reads the commentary coverage, or null when the index is missing", () => {
    expect(normalizeCommentaryCoverage({ commentaries: null })).toBeNull();
    expect(normalizeCommentaryCoverage({ statutes: {} })).toBeNull();
    expect(
      normalizeCommentaryCoverage({
        commentaries: { commentaries: 2, acts: "3", latest_date: "2026" },
      }),
    ).toEqual({
      commentaries: 2,
      mapped: 0,
      acts: 0,
      paragraphs: 0,
      latest_date: null,
      built_on: null,
    });
  });
});
