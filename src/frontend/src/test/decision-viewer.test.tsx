import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  normalizeCitedBy,
  normalizeHistory,
  normalizeLinks,
  normalizeSections,
} from "@/api/decisions";
import { normalizeSourceStatus } from "@/api/search";
import { __setAppContextForTests } from "@/lib/context";
import { codePointToUtf16, textPieces } from "@/lib/decision-text";
import { formatDate, formatNumber } from "@/lib/utils";
import { DecisionPage } from "@/pages/decision-page";
import {
  appealCitedByFixture,
  appealedDecisionFixture,
  appealHistoryFixture,
  citedByFixture,
  decisionBackend,
  linkedDecisionFixture,
  statuteCitedByFixture,
  statuteCommentaryFixture,
  statuteFixture,
} from "@/test/fixtures/decision";
import { decisionFixture } from "@/test/fixtures/research-memo";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

const PATH = "/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/";

function renderDecision(entry: string = PATH) {
  return render(
    <TestProviders initialEntry={entry} path="/decision/:source/*">
      <DecisionPage />
    </TestProviders>,
  );
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("decision text helpers", () => {
  it("converts code-point offsets after astral characters", () => {
    const text = "a\u{1D417}b";
    const toUtf16 = codePointToUtf16(text);
    expect([0, 1, 2, 3].map(toUtf16)).toEqual([0, 1, 3, 4]);
    expect(codePointToUtf16("abc")(2)).toBe(2);
  });

  it("splits the text at matches, links and anchors that overlap", () => {
    const pieces = textPieces(
      "voir ATF 143 IV 339 ici",
      [{ start: 9, end: 15 }],
      [{ start: 5, end: 19, target: "atf" }],
      [{ offset: 0, key: "facts" }],
    );
    expect(
      pieces.map((piece) => [piece.value, piece.match, piece.target]),
    ).toEqual([
      ["voir ", null, null],
      ["ATF ", null, "atf"],
      ["143 IV", 0, "atf"],
      [" 339", null, "atf"],
      [" ici", null, null],
    ]);
    expect(pieces[0].anchors).toEqual(["facts"]);
  });

  it("keeps only usable links, sections and citing decisions", () => {
    expect(
      normalizeLinks([
        { start: 10, end: 20, kind: "statute", sr: "312.0", article: "429" },
        { start: 0, end: 5, kind: "decision", source: "atf", record_key: "k" },
        // Overlaps the previous one, or is unusable.
        { start: 3, end: 8, kind: "decision", source: "atf", record_key: "x" },
        { start: 30, end: 25, kind: "decision", source: "a", record_key: "b" },
        { start: 40, end: 45, kind: "unknown" },
        "garbage",
      ]).map((link) => link.start),
    ).toEqual([0, 10]);
    expect(normalizeSections(null)).toBeNull();
    expect(normalizeSections({ facts: [5, 2], reasoning: "x" })).toBeNull();
    expect(normalizeSections({ operative: [10, 20] })).toEqual({
      operative: [10, 20],
    });
    const citedBy = normalizeCitedBy({
      total: 3,
      results: [
        {
          source: "atf",
          record_key: "k",
          // A label the server no longer sends, and an unknown outcome.
          treatment: "followed",
          appeal: { outcome: "remanded", passage: "x" },
          outcome: { value: "moot", basis: "court" },
        },
        {
          source: "a",
          record_key: "b",
          appeal: { outcome: "dismissed" },
          outcome: { value: "won", basis: "operative", passage: "x" },
        },
        { citation: "no record key" },
      ],
    });
    expect(citedBy.results).toHaveLength(2);
    expect(citedBy.results[0].treatment).toBe("cited");
    expect(citedBy.results[0].appeal).toBeNull();
    expect(citedBy.results[0].outcome).toEqual({
      value: "moot",
      basis: "court",
      passage: "",
    });
    expect(citedBy.results[1].outcome).toBeNull();
    expect(citedBy.results[1].appeal).toEqual({
      outcome: "dismissed",
      passage: "",
    });
    expect(citedBy.page).toBe(1);
    expect(citedBy.published_as).toBeNull();

    const history = normalizeHistory({
      cited_by_total: -1,
      subsequent_history: [
        { source: "a", record_key: "b", outcome: "set_aside" },
        { source: "a", record_key: "c", outcome: "followed" },
        { outcome: "dismissed" },
      ],
    });
    expect(history.cited_by_total).toBe(0);
    expect(history.subsequent_history.map((item) => item.record_key)).toEqual([
      "b",
    ]);
    expect(normalizeHistory("garbage").subsequent_history).toEqual([]);
  });

  it("keeps only usable source statuses", () => {
    expect(normalizeSourceStatus(null)).toEqual([]);
    expect(
      normalizeSourceStatus({
        sources: [
          {
            value: "ge_tp",
            documents: 12,
            earliest_decision_date: "1994-03-07",
            latest_decision_date: "2026-01-02",
          },
          { value: "vd_tc", documents: "12", latest_decision_date: "hier" },
          { documents: 3 },
          "garbage",
        ],
      }),
    ).toEqual([
      {
        value: "ge_tp",
        documents: 12,
        earliest_decision_date: "1994-03-07",
        latest_decision_date: "2026-01-02",
      },
      {
        value: "vd_tc",
        documents: null,
        earliest_decision_date: null,
        latest_decision_date: null,
      },
    ]);
  });
});

describe("DecisionPage links", () => {
  it("opens cited decisions in the viewer and statutes in a preview", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(
      decisionBackend(linkedDecisionFixture, {
        statutes: {
          "/api/project/statutes/312.0/429/?lang=fr": statuteFixture,
        },
      }),
    );
    renderDecision();
    const leading = await screen.findByRole("link", { name: "ATF 143 IV 339" });
    expect(leading).toHaveAttribute(
      "href",
      "/decision/atf/CH_BGE_006_BGE-143-IV-339_2017/",
    );

    await user.click(screen.getByRole("button", { name: "art. 429 CPP" }));
    expect(await screen.findByText(/a droit à une indemnité/)).toBeVisible();
    expect(screen.getByText(/Prétentions/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Fedlex/ })).toHaveAttribute(
      "href",
      statuteFixture.url,
    );
    expect(fetchCalls(fetch)).toContain(
      "GET /api/project/statutes/312.0/429/?lang=fr",
    );
    expect(
      screen.getByRole("link", { name: "Ouvrir la page de l’article" }),
    ).toHaveAttribute("href", "/statute/312.0/429/?lang=fr");
  });

  it("previews a Geneva article from silgeneve, without « cited by »", async () => {
    const user = userEvent.setup();
    const url = "https://silgeneve.ch/legis/data/rsg_e5_10.htm";
    const geneva = {
      ...linkedDecisionFixture,
      links: linkedDecisionFixture.links.map((link) =>
        link.kind === "statute"
          ? { ...link, act: "LPA", sr: "E 5 10", article: "62", canton: "GE" }
          : link,
      ),
    };
    const fetch = mockFetch(
      decisionBackend(geneva, {
        statutes: {
          "/api/project/statutes/E%205%2010/62/?lang=fr": {
            ...statuteFixture,
            sr: "E 5 10",
            act_abbr: "LPA",
            act_title: "Loi sur la procédure administrative",
            article: "62",
            heading: "Délai de recours",
            text: "1 Le délai de recours est de 30 jours.",
            url,
            canton: "GE",
          },
        },
      }),
    );
    renderDecision();
    await user.click(
      await screen.findByRole("button", { name: "art. 429 CPP" }),
    );
    expect(await screen.findByText(/Le délai de recours est de/)).toBeVisible();
    expect(screen.getByRole("link", { name: /SILGENEVE/ })).toHaveAttribute(
      "href",
      url,
    );
    expect(
      fetchCalls(fetch).filter((call) => call.includes("/statutes/")),
    ).toEqual(["GET /api/project/statutes/E%205%2010/62/?lang=fr"]);
    expect(
      screen.getByRole("link", { name: "Ouvrir la page de l’article" }),
    ).toHaveAttribute("href", "/statute/E%205%2010/62/?lang=fr");
  });

  it("shows the commentaries on an article with their attribution", async () => {
    const user = userEvent.setup();
    mockFetch(
      decisionBackend(linkedDecisionFixture, {
        statutes: {
          "/api/project/statutes/312.0/429/?lang=fr": {
            ...statuteFixture,
            commentaries: [statuteCommentaryFixture],
          },
        },
      }),
    );
    renderDecision();
    await user.click(
      await screen.findByRole("button", { name: "art. 429 CPP" }),
    );
    const block = await screen.findByRole("region", {
      name: "Commentaires (doctrine)",
    });
    expect(block).toHaveTextContent("Anna Muster, Ben Beispiel · Art. 429 CPP");
    expect(block).toHaveTextContent("éd. Clara Exemple");
    expect(block).toHaveTextContent(
      "Citation suggérée : OK-Muster/Beispiel, Art. 429 CPP",
    );
    expect(block).toHaveTextContent(
      "Traduction automatique d’Onlinekommentar.ch ; l’original fait foi.",
    );
    expect(
      within(block).getByRole("link", { name: /Onlinekommentar\.ch/ }),
    ).toHaveAttribute("href", statuteCommentaryFixture.url);
    expect(
      within(block).getByRole("link", { name: /CC BY 4\.0/ }),
    ).toHaveAttribute("href", "https://creativecommons.org/licenses/by/4.0/");
  });

  it("lists the decisions applying a statute article from its preview", async () => {
    const user = userEvent.setup();
    const base = "/api/project/statutes/312.0/429/";
    const fetch = mockFetch(
      decisionBackend(linkedDecisionFixture, {
        statutes: {
          [`${base}?lang=fr`]: statuteFixture,
          [`${base}cited-by/?lang=fr&count=1`]: {
            ...statuteCitedByFixture,
            has_more: false,
            results: [],
          },
          [`${base}cited-by/?lang=fr&page=1`]: statuteCitedByFixture,
        },
      }),
    );
    renderDecision();
    await user.click(
      await screen.findByRole("button", { name: "art. 429 CPP" }),
    );
    const toggle = await screen.findByRole("button", {
      name: `Décisions qui appliquent cet article (≤ ${formatNumber(12878)})`,
    });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    // Counted only: the decisions are searched once the list is opened.
    expect(fetchCalls(fetch)).not.toContain(
      `GET ${base}cited-by/?lang=fr&page=1`,
    );

    await user.click(toggle);
    const link = await screen.findByRole("link", {
      name: "CAPE 10 novembre 2026/725",
    });
    // Opens on the citation, highlighted by find-in-text.
    expect(link).toHaveAttribute(
      "href",
      "/decision/vd_tc/VD_TC_FIXTURE_429/?q=art.%20429%20al.%201%20let.%20c%20CPP",
    );
    const item = link.closest("li") as HTMLElement;
    expect(within(item).getByText("Partiellement admis")).toBeInTheDocument();
    expect(item.querySelector("[data-outcome]")).toHaveAttribute(
      "data-outcome",
      "partly_admitted",
    );
    expect(within(item).getByText("art. 429 al. 1 let. c CPP").tagName).toBe(
      "MARK",
    );
    expect(
      screen.getByText(
        `Jusqu’à ${formatNumber(12878)} décisions citent art. 429 CPP, les plus récentes d’abord`,
        { exact: false },
      ),
    ).toHaveTextContent(`Décisions à partir du ${formatDate("2011-01-01")}`);
    expect(screen.getByText("Page 1 sur 50")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Suivant" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Précédent" })).toBeDisabled();
  });

  async function openArticleList(
    pages: Record<string, typeof statuteCitedByFixture>,
  ) {
    const user = userEvent.setup();
    const base = "/api/project/statutes/312.0/429/";
    const statutes: Record<
      string,
      typeof statuteFixture | typeof statuteCitedByFixture
    > = {
      [`${base}?lang=fr`]: statuteFixture,
      [`${base}cited-by/?lang=fr&count=1`]: {
        ...statuteCitedByFixture,
        results: [],
      },
    };
    for (const [page, body] of Object.entries(pages)) {
      statutes[`${base}cited-by/?lang=fr&page=${page}`] = body;
    }
    const fetch = mockFetch(
      decisionBackend(linkedDecisionFixture, { statutes }),
    );
    renderDecision();
    await user.click(
      await screen.findByRole("button", { name: "art. 429 CPP" }),
    );
    await user.click(
      await screen.findByRole("button", {
        name: /Décisions qui appliquent cet article/,
      }),
    );
    return { user, fetch, base };
  }

  it("pages through the decisions applying an article", async () => {
    const second = {
      ...statuteCitedByFixture,
      page: 2,
      has_more: false,
      results: [
        {
          ...statuteCitedByFixture.results[0],
          record_key: "VD_TC_FIXTURE_429_2",
          citation: "CAPE 3 mars 2025/101",
        },
      ],
    };
    const { user, fetch, base } = await openArticleList({
      1: statuteCitedByFixture,
      2: second,
    });
    await screen.findByRole("link", { name: "CAPE 10 novembre 2026/725" });
    await user.click(screen.getByRole("button", { name: "Suivant" }));
    expect(
      await screen.findByRole("link", { name: "CAPE 3 mars 2025/101" }),
    ).toBeInTheDocument();
    expect(fetchCalls(fetch)).toContain(`GET ${base}cited-by/?lang=fr&page=2`);
    expect(screen.getByText("Page 2 sur 50")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Suivant" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Précédent" })).toBeEnabled();
  });

  it("says why a page lists none of the decisions the search matched", async () => {
    // Twenty matches, all citing the Geneva code of the same name.
    await openArticleList({
      1: { ...statuteCitedByFixture, results: [], unconfirmed: 20 },
    });
    expect(
      await screen.findByText(
        /20 décisions de cette page correspondaient à la recherche mais citent une autre disposition/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/–0 sur/)).toBeNull();
    expect(screen.getByText("Page 1 sur 50")).toBeInTheDocument();
    // More matches may cite it: the next page stays reachable.
    expect(screen.getByRole("button", { name: "Suivant" })).toBeEnabled();
  });

  it("offers to retry when the decisions applying an article fail", async () => {
    const { user, fetch, base } = await openArticleList({});
    const alert = await screen.findByRole("alert");
    const before = fetchCalls(fetch).filter((call) =>
      call.includes(`${base}cited-by/?lang=fr&page=1`),
    ).length;
    await user.click(within(alert).getByRole("button", { name: "Réessayer" }));
    await waitFor(() =>
      expect(
        fetchCalls(fetch).filter((call) =>
          call.includes(`${base}cited-by/?lang=fr&page=1`),
        ).length,
      ).toBe(before + 1),
    );
  });

  it("shows no number for a search cut short, and searches again", async () => {
    const user = userEvent.setup();
    const base = "/api/project/statutes/312.0/429/";
    const cut = { ...statuteCitedByFixture, total: 3, timed_out: true };
    const fetch = mockFetch(
      decisionBackend(linkedDecisionFixture, {
        statutes: {
          [`${base}?lang=fr`]: statuteFixture,
          [`${base}cited-by/?lang=fr&count=1`]: { ...cut, results: [] },
          [`${base}cited-by/?lang=fr&page=1`]: cut,
        },
      }),
    );
    renderDecision();
    await user.click(
      await screen.findByRole("button", { name: "art. 429 CPP" }),
    );
    const toggle = await screen.findByRole("button", {
      name: /Décisions qui appliquent cet article Non compté : la recherche a pris trop de temps/,
    });
    expect(toggle).toHaveTextContent("(—)");
    expect(toggle).not.toHaveTextContent(/\d/);

    await user.click(toggle);
    const status = await screen.findByText(
      /a pris trop de temps et s’est arrêtée avant la fin : le nombre de décisions est inconnu/,
    );
    expect(screen.queryByText(/Jusqu’à/)).toBeNull();
    expect(screen.queryByText(/Page 1 sur/)).toBeNull();
    // What it reached is still listed.
    expect(
      screen.getByRole("link", { name: "CAPE 10 novembre 2026/725" }),
    ).toBeInTheDocument();
    const page = `${base}cited-by/?lang=fr&page=1`;
    const before = fetchCalls(fetch).filter((call) =>
      call.includes(page),
    ).length;
    const retry = within(status.closest("[role=status]") as HTMLElement);
    await user.click(retry.getByRole("button", { name: "Réessayer" }));
    await waitFor(() =>
      expect(
        fetchCalls(fetch).filter((call) => call.includes(page)).length,
      ).toBe(before + 1),
    );
  });

  it("shows the decision's own outcome in its header", async () => {
    mockFetch(decisionBackend(linkedDecisionFixture));
    renderDecision();
    const heading = await screen.findByRole("heading", { level: 1 });
    const header = heading.closest("header") as HTMLElement;
    const badge = within(header).getByText("Admis").closest("[data-outcome]");
    expect(badge).toHaveAttribute("data-outcome", "admitted");
    // Focusable, described for screen readers, the words in a tooltip.
    expect(badge).toHaveAttribute("tabindex", "0");
    expect(badge).toHaveAccessibleDescription(
      "Tiré du dispositif : « Le recours est admis. »",
    );
    expect(badge).toHaveTextContent("Issue : Admis");
    (badge as HTMLElement).focus();
    expect(
      await screen.findByRole("tooltip", {
        name: "Tiré du dispositif : « Le recours est admis. »",
      }),
    ).toBeInTheDocument();
  });

  it("shows no outcome when the decision does not say it", async () => {
    mockFetch(decisionBackend(decisionFixture));
    renderDecision();
    await screen.findByRole("heading", { level: 1 });
    expect(document.querySelector("[data-outcome]")).toBeNull();
  });

  it("still finds and highlights text inside a link", async () => {
    const user = userEvent.setup();
    mockFetch(decisionBackend(linkedDecisionFixture));
    renderDecision();
    const input = await screen.findByLabelText("Rechercher dans le texte");
    await user.type(input, "143 iv");
    await waitFor(() =>
      expect(document.querySelectorAll("article mark")).toHaveLength(1),
    );
    const link = screen.getByRole("link", { name: "ATF 143 IV 339" });
    expect(within(link).getByText("143 IV").tagName).toBe("MARK");
    expect(screen.getByText("1 sur 1")).toBeInTheDocument();
  });

  it("jumps to the sections that are known", async () => {
    const user = userEvent.setup();
    mockFetch(decisionBackend(linkedDecisionFixture));
    renderDecision();
    const nav = await screen.findByRole("navigation", {
      name: "Parties de la décision",
    });
    expect(
      within(nav)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Faits", "Considérants"]);
    const anchor = document.querySelector('[data-section="reasoning"]');
    expect(anchor?.nextSibling?.textContent).toMatch(/^Considérant en droit/);
    vi.mocked(Element.prototype.scrollIntoView).mockClear();
    await user.click(within(nav).getByRole("button", { name: "Considérants" }));
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    expect(vi.mocked(Element.prototype.scrollIntoView).mock.contexts[0]).toBe(
      anchor,
    );
    // Reading goes on from the section.
    expect(anchor).toHaveFocus();
  });

  it("shows no section links when the sections are unknown", async () => {
    mockFetch(decisionBackend(decisionFixture));
    renderDecision();
    await screen.findByLabelText("Rechercher dans le texte");
    expect(
      screen.queryByRole("navigation", { name: "Parties de la décision" }),
    ).not.toBeInTheDocument();
    expect(document.querySelector("[data-section]")).toBeNull();
  });

  it("opens the research composer prefilled with the decision", async () => {
    mockFetch(decisionBackend(decisionFixture));
    renderDecision();
    const link = await screen.findByRole("link", {
      name: /Rechercher à partir de cette décision/,
    });
    const url = new URL(link.getAttribute("href") ?? "", "http://x");
    expect(url.pathname).toBe("/dossiers/new/");
    expect(url.searchParams.get("q")).toBe(
      "Tribunal fédéral, 6B_1234/2020, 1er mars 2021 — Indemnisation pour détention injustifiée (fixture)\n\n",
    );
  });
});

describe("DecisionPage « Cited by »", () => {
  const citedBy = (page: number) => ({
    ...citedByFixture,
    page,
    has_more: page < 3,
    results:
      page === 1
        ? citedByFixture.results
        : [{ ...citedByFixture.results[0], record_key: `PAGE_${page}` }],
  });

  it("lists the citing decisions with their passages and treatment", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(decisionBackend(decisionFixture, { citedBy }));
    renderDecision();
    // The count comes from the history; the citing decisions are searched
    // only once the tab is opened.
    const tab = await screen.findByRole("tab", { name: "Citée par (45)" });
    expect(fetchCalls(fetch).some((call) => call.includes("/cited-by/"))).toBe(
      false,
    );
    await user.click(tab);

    const list = await screen.findByRole("list", { name: "Citée par" });
    expect(tab).toHaveAccessibleName(
      /^Citée par \(45\) ?, avec des passages à vérifier$/,
    );
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    const first = within(items[0]).getByRole("link", {
      name: "CAPE 30 juillet 2021/315",
    });
    // Opens on the citation, highlighted by find-in-text.
    expect(first).toHaveAttribute(
      "href",
      "/decision/vd_tc/VD_TC_FIXTURE_1/?q=6B_1234%2F2020",
    );
    // "Selon la jurisprudence" is a plain mention: no inferred label.
    expect(within(items[0]).getByText("Citée")).not.toHaveAttribute(
      "aria-describedby",
    );
    expect(within(items[0]).getByText("6B_1234/2020").tagName).toBe("MARK");
    // Each citing decision's own outcome, in its language; none when unknown.
    expect(
      within(items[0]).getByText("Rejeté").closest("[data-outcome]"),
    ).toHaveAttribute("data-outcome", "dismissed");
    expect(within(items[1]).getByText("Citée")).toBeInTheDocument();
    expect(items[1].querySelector("[data-outcome]")).toBeNull();

    // Negative wording is a signal to check, with its passage; the label's
    // explanation is visible text tied to the badge.
    const signals = screen
      .getByText(
        /À vérifier : formulations susceptibles de remettre en cause cette décision/,
      )
      .closest("[role=alert]");
    expect(signals).not.toBeNull();
    const badge = within(signals as HTMLElement).getByText("Critiquée ?");
    expect(badge).toHaveAccessibleDescription(
      "La formulation suggère une critique de la décision citée. Lisez le passage.",
    );
    expect(
      within(signals as HTMLElement).getByText(/est critiquable/),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("link", { name: "Décisions citant ATF 147 IV 1" }),
    ).toHaveAttribute(
      "href",
      "/decision/atf/CH_BGE_006_BGE-147-IV-1_2021/?view=cited-by",
    );
    expect(
      screen.getByText(/45 décisions citent « 6B_1234\/2020 »/),
    ).toBeVisible();
  });

  it("pages through the citing decisions and keeps the page in the URL", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(decisionBackend(decisionFixture, { citedBy }));
    renderDecision(`${PATH}?view=cited-by`);
    expect(await screen.findByText("1–2 sur 45")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Précédent" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Suivant" }));
    expect(await screen.findByText("21–21 sur 45")).toBeInTheDocument();
    expect(fetchCalls(fetch)).toContain(
      `GET /api/project/decisions/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/cited-by/?page=2`,
    );
    expect(screen.getByTestId("location")).toHaveTextContent(
      "?view=cited-by&page=2",
    );
  });

  it("explains an unavailable search and offers a retry", async () => {
    mockFetch(decisionBackend(decisionFixture, { citedByStatus: 503 }));
    renderDecision(`${PATH}?view=cited-by`);
    expect(
      await screen.findByText(
        "La recherche de jurisprudence est momentanément indisponible. Réessayez plus tard.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Réessayer" }),
    ).toBeInTheDocument();
    // The text is still there.
    await userEvent.setup().click(screen.getByRole("tab", { name: "Texte" }));
    expect(screen.getByLabelText("Rechercher dans le texte")).toBeVisible();
  });

  it("shows the subsequent history at the top and marks the appeal ruling", async () => {
    const user = userEvent.setup();
    mockFetch(
      decisionBackend(appealedDecisionFixture, {
        history: appealHistoryFixture,
        citedBy: () => appealCitedByFixture,
      }),
    );
    renderDecision("/decision/vd_tc/VD_TC_FIXTURE_APPEALED/");
    const history = await screen.findByTestId("subsequent-history");
    expect(
      within(history).getByText("Partiellement annulée sur recours"),
    ).toBeInTheDocument();
    expect(
      within(history).getByRole("link", {
        name: `Tribunal fédéral, 6B_500/2020, ${formatDate("2020-11-05")}`,
      }),
    ).toHaveAttribute(
      "href",
      "/decision/bundesgericht/FIXTURE_CH_BGer_6B-500-2020/",
    );
    expect(
      within(history).getByText(/Le recours est partiellement admis/),
    ).toBeInTheDocument();
    // Above the tabs: seen before the text.
    expect(
      history.compareDocumentPosition(screen.getByRole("tablist")) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();

    await user.click(screen.getByRole("tab", { name: "Citée par (1)" }));
    const list = await screen.findByRole("list", { name: "Citée par" });
    const item = within(list).getByRole("listitem");
    expect(
      within(item).getByText("Recours partiellement admis"),
    ).toBeInTheDocument();
    // The appeal badge says it already: no second badge for the outcome.
    expect(item.querySelector("[data-outcome]")).toBeNull();
    expect(
      within(item).getByText(/Décision sur recours contre cette décision :/),
    ).toBeInTheDocument();
  });

  it("shows no history when the decision was not appealed", async () => {
    mockFetch(decisionBackend(decisionFixture));
    renderDecision();
    await screen.findByRole("tab", { name: "Citée par (0)" });
    expect(screen.queryByTestId("subsequent-history")).not.toBeInTheDocument();
  });

  it("says when no decision cites it", async () => {
    mockFetch(decisionBackend(decisionFixture));
    renderDecision(`${PATH}?view=cited-by`);
    expect(
      await screen.findByText("Aucune décision citante trouvée"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("tab", { name: "Citée par (0)" }),
    ).toBeInTheDocument();
  });
});
