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

import type { ResearchMemo } from "@/api/research";
import { MemoView } from "@/components/research/memo-view";
import { CITATION_HIGHLIGHT_MS } from "@/hooks/use-memo-citations";
import { __setAppContextForTests } from "@/lib/context";
import { memoToText } from "@/lib/research-memo";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";
import {
  FIXTURE_QUESTION,
  researchMemoFixture,
} from "@/test/fixtures/research-memo";
import { TestProviders } from "@/test/research-test-utils";

function renderMemo(memo: ResearchMemo = researchMemoFixture) {
  return render(
    <TestProviders>
      <MemoView memo={memo} />
    </TestProviders>,
  );
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
    search: {
      clusteringMinDocuments: 20,
      sources: [
        {
          value: "bundesgericht",
          label: "Tribunal fédéral",
          level: "federal",
          canton: "CH",
        },
        {
          value: "chambre_penale",
          label: "Chambre Penale",
          level: "cantonal",
          canton: "GE",
        },
        {
          value: "vd_tc",
          label: "Vaud — Tribunal cantonal",
          level: "cantonal",
          canton: "VD",
        },
        {
          value: "echr",
          label: "Cour européenne des droits de l'homme",
          level: "international",
          canton: "",
        },
      ],
    },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("MemoView", () => {
  it("renders the answer first, then the sections in reading order, in French", () => {
    renderMemo();
    const headings = screen
      .getAllByRole("heading", { level: 2 })
      .map((heading) => heading.textContent);
    expect(headings).toEqual([
      "Faits",
      "Questions juridiques",
      "Bases légales",
      "Jurisprudence",
      "Montants",
      "Arguments",
      "Procédure et délais",
      "Préparation de l'audience",
      "Risques",
      "Vérification",
      "Traçabilité de la recherche",
    ]);
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    expect(within(answer).getByText("acquittement")).toBeInTheDocument();
    expect(within(answer).getByText(/CHF 200 par jour/)).toBeInTheDocument();
  });

  it("shows each issue with its analysis, conclusion and confidence", () => {
    renderMemo();
    const issues = screen.getByRole("region", { name: /Questions juridiques/ });
    expect(
      within(issues).getByRole("heading", {
        name: /Droit à une indemnité pour la détention subie/,
      }),
    ).toBeInTheDocument();
    expect(
      within(issues).getByText("Degré de confiance : élevé"),
    ).toBeInTheDocument();
    expect(
      within(issues).getByText("Degré de confiance : moyen"),
    ).toBeInTheDocument();
    expect(
      within(issues).getByText(/Le principe d'une indemnisation est acquis/),
    ).toBeInTheDocument();
  });

  it("groups case law by level with quotes marked verified or not", () => {
    renderMemo();
    const caseLaw = screen.getByRole("region", { name: "Jurisprudence" });
    const groups = within(caseLaw)
      .getAllByRole("heading", { level: 3 })
      .map((heading) => heading.textContent);
    expect(groups).toEqual([
      "Jurisprudence fédérale1",
      "Jurisprudence cantonale1",
      "Jurisprudence internationale1",
    ]);
    expect(within(caseLaw).getByText("Extrait vérifié")).toBeInTheDocument();
    expect(
      within(caseLaw).getByText("Extrait non vérifié"),
    ).toBeInTheDocument();
    expect(within(caseLaw).getByText("CHF 200 par jour")).toBeInTheDocument();

    const open = within(caseLaw).getByRole("link", {
      name: "Open 6B_1234/2020 (full text, quote highlighted)",
    });
    expect(open).toHaveAttribute(
      "href",
      expect.stringMatching(
        /^\/decision\/bundesgericht\/FIXTURE_CH_BGer_6B-1234-2020\/\?q=un%20montant/,
      ),
    );
    expect(
      within(caseLaw).getAllByRole("link", { name: /Original/ })[0],
    ).toHaveAttribute("target", "_blank");
  });

  it("scrolls to and highlights the cited item when a citation chip is clicked", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const scrollIntoView = vi.spyOn(Element.prototype, "scrollIntoView");
    renderMemo();

    const answer = screen.getByRole("region", { name: "Réponse courte" });
    const chip = within(answer).getByRole("button", {
      name: "6B_1234/2020 — Tribunal fédéral, 1 mars 2021 (S1)",
    });
    fireEvent.click(chip);

    const target = document.getElementById("memo-ref-S1") as HTMLElement;
    expect(target).toHaveAttribute("data-highlighted", "true");
    expect(target).toHaveFocus();
    expect(scrollIntoView).toHaveBeenCalled();
    expect(within(target).getByText("6B_1234/2020")).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(CITATION_HIGHLIGHT_MS + 50));
    expect(target).toHaveAttribute("data-highlighted", "false");
  });

  it("shows the cited article in a tooltip on hover", async () => {
    const user = userEvent.setup();
    renderMemo();
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    const [chip] = within(answer).getAllByRole("button", { name: /Art\. 429/ });
    await user.hover(chip);
    expect(
      await screen.findByRole("tooltip", {
        name: "Art. 429 al. 1 let. c CPP — Prétentions",
      }),
    ).toBeInTheDocument();
  });

  it("renders a citation the memo does not contain as an inert marker", () => {
    renderMemo({
      ...researchMemoFixture,
      short_answer: "Voir [S9].",
    });
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    expect(within(answer).queryByRole("button")).not.toBeInTheDocument();
    expect(within(answer).getByText("S9")).toHaveClass("line-through");
  });

  it("collapses the article text and fetches it when the memo lacks it", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(() => ({
      body: {
        sr: "312.0",
        act_abbr: "CPP",
        act_title: "Code de procédure pénale suisse",
        lang: "fr",
        article: "431",
        heading: "Mesures de contrainte illicites",
        text: "",
        url: "",
        version_date: "2024-01-01",
        paragraphs: [
          {
            number: "2",
            text: "En cas de détention provisoire […], le prévenu a droit à une indemnité",
            letters: [],
          },
        ],
      },
    }));
    renderMemo();

    const l1 = document.getElementById("memo-ref-L1") as HTMLElement;
    const l1Toggle = within(l1).getByRole("button", {
      name: "Show article text",
    });
    expect(
      within(l1).getByText(/Si le prévenu est acquitté/),
    ).not.toBeVisible();
    await user.click(l1Toggle);
    expect(within(l1).getByText(/Si le prévenu est acquitté/)).toBeVisible();
    expect(l1Toggle).toHaveAttribute("aria-expanded", "true");
    expect(fetch).not.toHaveBeenCalled();

    const l3 = document.getElementById("memo-ref-L3") as HTMLElement;
    await user.click(
      within(l3).getByRole("button", { name: "Show article text" }),
    );
    expect(
      await within(l3).findByText(/le prévenu a droit à une indemnité/),
    ).toBeVisible();
    expect(fetchCalls(fetch)).toEqual([
      "GET /api/project/statutes/CPP/431/?lang=fr",
    ]);
    expect(
      within(l1).getByRole("link", { name: /Open Art\. 429 .* on Fedlex/ }),
    ).toHaveAttribute(
      "href",
      "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
    );
  });

  it("summarizes the verification and lists unsupported statements and warnings", () => {
    renderMemo();
    const panel = screen.getByRole("region", { name: "Vérification" });
    expect(within(panel).getByText("14/14")).toBeInTheDocument();
    expect(within(panel).getByText("1/2")).toBeInTheDocument();
    expect(
      within(panel).getByText(
        /Les tribunaux genevois accordent souvent davantage/,
      ),
    ).toBeInTheDocument();
    expect(
      within(panel).getByText(
        "Dropped citation S9: not among the retrieved decisions",
      ),
    ).toBeInTheDocument();
    expect(
      within(panel).queryByText(/Toutes les références/),
    ).not.toBeInTheDocument();
    // The hero links to the panel with a warning tone when anything is unverified.
    expect(
      screen.getByRole("link", { name: /Références vérifiées 14\/14/ }),
    ).toHaveClass("text-warning");
  });

  it("keeps the search trace collapsed until asked, with source labels", async () => {
    const user = userEvent.setup();
    renderMemo();
    const trace = screen.getByRole("region", {
      name: "Traçabilité de la recherche",
    });
    expect(within(trace).getByText("87")).toBeInTheDocument();
    const query = within(trace).getByText(
      /indemnité détention provisoire injustifiée/,
    );
    expect(query).not.toBeVisible();
    await user.click(
      within(trace).getByRole("button", { name: /Show queries and sources/ }),
    );
    expect(query).toBeVisible();
    expect(within(trace).getByText("Chambre Penale")).toBeVisible();
  });

  it("lets the lawyer tick the preparation checklist", async () => {
    const user = userEvent.setup();
    renderMemo();
    const prep = screen.getByRole("region", {
      name: "Préparation de l'audience",
    });
    expect(within(prep).getByText("0/3")).toBeInTheDocument();
    await user.click(
      within(prep).getByRole("checkbox", { name: /Calculer la durée exacte/ }),
    );
    expect(
      within(prep).getByRole("checkbox", { name: /Calculer la durée exacte/ }),
    ).toBeChecked();
    expect(within(prep).getByText("1/3")).toBeInTheDocument();
  });

  it("shows the disclaimer and a table of contents", () => {
    renderMemo();
    expect(
      screen.getByText(/Données de démonstration pour les tests/),
    ).toBeInTheDocument();
    const toc = screen.getByRole("navigation", { name: "Memo sections" });
    expect(
      within(toc).getByRole("link", { name: "Bases légales" }),
    ).toHaveAttribute("href", "#memo-legal-bases");
  });

  it("uses German headings for a German memo and says when nothing was found", () => {
    renderMemo({
      ...researchMemoFixture,
      language: "de",
      case_law: [],
      legal_bases: [],
    });
    expect(
      screen.getByRole("heading", { name: "Rechtsprechung" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "In den durchsuchten Quellen wurden keine einschlägigen Entscheide gefunden.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Es wurden keine einschlägigen Bestimmungen gefunden."),
    ).toBeInTheDocument();
  });
});

describe("memoToText", () => {
  it("produces a pasteable memo with resolved citations", () => {
    const text = memoToText(researchMemoFixture, FIXTURE_QUESTION);
    expect(text).toContain(
      "Indemnisation pour 4,5 mois de détention provisoire",
    );
    expect(text).toContain(`Question : ${FIXTURE_QUESTION}`);
    expect(text).toContain("RÉPONSE COURTE");
    expect(text).toContain("[Art. 429 al. 1 let. c CPP]");
    expect(text).toContain("[6B_1234/2020]");
    expect(text).not.toContain("**");
    expect(text).toContain("JURISPRUDENCE\n\nJurisprudence fédérale");
    expect(text).toContain(
      "« l'exercice de la prostitution constitue une activité licite » (Extrait non vérifié)",
    );
    expect(text).toContain("Références vérifiées : 14/14");
  });
});

describe("MemoView with an empty memo", () => {
  it("still renders without crashing", async () => {
    const { normalizeMemo } = await import("@/api/research");
    renderMemo(normalizeMemo({ title: "Vide" }));
    await waitFor(() =>
      expect(
        screen.getByText(
          "Aucune décision pertinente n'a été trouvée dans les sources consultées.",
        ),
      ).toBeInTheDocument(),
    );
  });
});

describe("MemoView verification and links", () => {
  it("says the verification is unavailable instead of showing it green", () => {
    renderMemo({ ...researchMemoFixture, verification: null });
    const panel = screen.getByRole("region", { name: "Vérification" });
    expect(
      within(panel).getByText("Vérification indisponible"),
    ).toBeInTheDocument();
    expect(
      within(panel).queryByText(/Toutes les références/),
    ).not.toBeInTheDocument();
    const pill = screen.getByRole("link", {
      name: "Vérification indisponible",
    });
    expect(pill).toHaveClass("text-warning");
    expect(pill).not.toHaveClass("text-success");
  });

  it("never shows 0/0 as verified", () => {
    renderMemo({
      ...researchMemoFixture,
      verification: {
        citations_total: 0,
        citations_verified: 0,
        quotes_total: 0,
        quotes_verified: 0,
        unsupported_statements: [],
        warnings: [],
      },
    });
    const panel = screen.getByRole("region", { name: "Vérification" });
    expect(
      within(panel).getByText("Aucune référence n'a été vérifiée."),
    ).toBeInTheDocument();
    expect(
      within(panel).queryByText(/Toutes les références/),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Références vérifiées 0\/0/ }),
    ).toHaveClass("text-warning");
  });

  it("shows the sources that returned nothing", () => {
    renderMemo();
    const panel = screen.getByRole("region", { name: "Vérification" });
    expect(
      within(panel).getByText(
        /Aucune décision trouvée dans : Vaud — Tribunal cantonal/,
      ),
    ).toBeInTheDocument();
  });

  it("renders no link for javascript: or data: URLs", async () => {
    const { normalizeMemo } = await import("@/api/research");
    const hostile = normalizeMemo({
      ...researchMemoFixture,
      short_answer:
        "Cliquez [ici](javascript:alert(document.domain)), [là](/\\evil.example/phish) ou [data](data:text/html,x) <img src=x onerror=alert(1)>",
      legal_bases: [
        {
          ...researchMemoFixture.legal_bases[0],
          url: "javascript:alert('basis')",
        },
      ],
      case_law: [
        { ...researchMemoFixture.case_law[0], url: "javascript:alert('case')" },
      ],
    });
    const { container } = renderMemo(hostile);
    const hrefs = Array.from(container.querySelectorAll("a[href]")).map((a) =>
      a.getAttribute("href"),
    );
    expect(
      hrefs.some((href) => /^\s*(javascript|data):/i.test(href ?? "")),
    ).toBe(false);
    expect(hrefs.some((href) => href?.includes("evil.example"))).toBe(false);
    expect(container.querySelector("img")).toBeNull();
    expect(
      screen.getByText(/<img src=x onerror=alert\(1\)>/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /Fedlex/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /^Original/ }),
    ).not.toBeInTheDocument();
  });

  it("prints the citation itself rather than its marker", () => {
    renderMemo();
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    const [chip] = within(answer).getAllByRole("button", { name: /Art\. 429/ });
    expect(chip).toHaveTextContent("[Art. 429 al. 1 let. c CPP]");
  });

  it("offers a way back to the text after following a citation", async () => {
    const user = userEvent.setup();
    renderMemo();
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    const chip = within(answer).getByRole("button", { name: /\(S1\)$/ });
    await user.click(chip);
    await user.click(screen.getByRole("button", { name: "Back to the text" }));
    expect(chip).toHaveFocus();
    expect(
      screen.queryByRole("button", { name: "Back to the text" }),
    ).not.toBeInTheDocument();
  });

  it("keeps checklist labels plain and puts citations next to them", () => {
    renderMemo({
      ...researchMemoFixture,
      court_preparation: {
        ...researchMemoFixture.court_preparation,
        checklist: ["Vérifier la durée de la détention [S1]"],
      },
    });
    const box = screen.getByRole("checkbox", {
      name: "Vérifier la durée de la détention",
    });
    const label = document.querySelector(
      `label[for="${box.id}"]`,
    ) as HTMLElement;
    expect(label.querySelector("button")).toBeNull();
    expect(
      label.parentElement?.querySelector("button[data-citation='S1']"),
    ).not.toBeNull();
  });
});
