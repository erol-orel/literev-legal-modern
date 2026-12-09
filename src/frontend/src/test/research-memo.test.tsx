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
      sources: [
        {
          value: "bundesgericht",
          label: "Tribunal fédéral",
          level: "federal",
          canton: "CH",
          languages: ["fr", "de", "it"],
          available: true,
        },
        {
          value: "chambre_penale",
          label: "Chambre Penale",
          level: "cantonal",
          canton: "GE",
          languages: ["fr"],
          available: true,
        },
        {
          value: "vd_tc",
          label: "Vaud — Tribunal cantonal",
          level: "cantonal",
          canton: "VD",
          languages: ["fr"],
          available: true,
        },
        {
          value: "echr",
          label: "Cour européenne des droits de l'homme",
          level: "international",
          canton: "",
          languages: ["fr"],
          available: true,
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
    // A lawyer's Monday morning: bottom line, scenarios, facts to establish,
    // the calculation, the analysis, … then the sources and the checks.
    expect(headings).toEqual([
      "Scénarios",
      "Faits",
      "Calcul",
      "Questions juridiques",
      "Arguments",
      "Procédure et délais",
      "Préparation de l'audience",
      "Projet d'acte",
      "Bases légales",
      "Jurisprudence",
      "Risques et lacunes",
      "Vérification",
      "Traçabilité de la recherche",
    ]);
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    expect(within(answer).getByText("acquittement")).toBeInTheDocument();
    expect(within(answer).getByText(/CHF 200 par jour/)).toBeInTheDocument();
    // The table of contents follows the same order.
    const toc = screen.getByRole("navigation", { name: "Memo sections" });
    expect(
      within(toc)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Réponse courte", ...headings]);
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
      "Jurisprudence fédérale2",
      "Jurisprudence cantonale1",
      "Jurisprudence internationale1",
    ]);
    expect(within(caseLaw).getAllByText("Extrait vérifié")).toHaveLength(4);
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
    const [chip] = within(answer).getAllByRole("button", {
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

  it("previews the cited article on hover, with its text and Fedlex", async () => {
    const user = userEvent.setup();
    renderMemo();
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    const [chip] = within(answer).getAllByRole("button", { name: /Art\. 429/ });
    await user.hover(chip);
    const card = await screen.findByRole("dialog", {
      name: "Art. 429 al. 1 CPP — Prétentions",
    });
    expect(card).toHaveTextContent(/il a droit à/);
    expect(within(card).getByRole("link", { name: /Fedlex/ })).toHaveAttribute(
      "href",
      "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
    );
    // The preview does not take the focus away from the text.
    expect(card).not.toContainElement(document.activeElement as HTMLElement);
    await user.unhover(chip);
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("previews a decision on keyboard focus and lets the user tab into it", async () => {
    const user = userEvent.setup();
    renderMemo();
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    const [chip] = within(answer).getAllByRole("button", { name: /\(S1\)$/ });
    act(() => chip.focus());
    const card = await screen.findByRole("dialog", {
      name: "6B_1234/2020 — Tribunal fédéral, 1 mars 2021",
    });
    expect(card).toHaveTextContent(/CHF 200 par jour constituent la base/);
    expect(card).toHaveTextContent(
      "« un montant de 200 francs par jour en cas de détention injustifiée de courte durée »",
    );
    expect(card).toHaveTextContent("Extrait vérifié");
    expect(card).toHaveTextContent("Favorable");

    await user.tab();
    const open = within(card).getByRole("link", { name: /Open at passage/ });
    expect(open).toHaveFocus();
    expect(open).toHaveAttribute(
      "href",
      expect.stringMatching(
        /^\/decision\/bundesgericht\/FIXTURE_CH_BGer_6B-1234-2020\/\?q=un%20montant/,
      ),
    );

    // Escape closes the card and puts the focus back on the marker.
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(chip).toHaveFocus();
  });

  it("moves on in the text when tabbing past the preview's last link", async () => {
    const user = userEvent.setup();
    renderMemo();
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    const chips = within(answer).getAllByRole("button", { name: /\(S1\)$/ });
    act(() => chips[0].focus());
    const card = await screen.findByRole("dialog");
    await user.tab();
    await user.tab();
    const show = within(card).getByRole("button", { name: /Show in memo/ });
    expect(show).toHaveFocus();
    await user.tab();
    await waitFor(() => expect(card).not.toBeInTheDocument());
    // The next marker of the short answer has the focus (and its own card).
    expect(document.activeElement).toHaveAttribute("data-citation");
    expect(document.activeElement).not.toBe(chips[0]);
    expect(await screen.findByRole("dialog")).not.toBe(card);
  });

  it("renders a citation the memo does not contain as an inert marker", () => {
    renderMemo({
      ...researchMemoFixture,
      assessment: null,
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
            text: "En cas de détention provisoire et de détention pour des motifs de sûreté, le prévenu a droit à une indemnité",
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
    // The text is in the memo: only the decisions applying it are counted.
    await waitFor(() =>
      expect(fetchCalls(fetch)).toEqual([
        "GET /api/project/statutes/CPP/429/cited-by/?lang=fr&count=1",
      ]),
    );

    const l4 = document.getElementById("memo-ref-L4") as HTMLElement;
    await user.click(
      within(l4).getByRole("button", { name: "Show article text" }),
    );
    expect(
      await within(l4).findByText(/le prévenu a droit à une indemnité/),
    ).toBeVisible();
    await waitFor(() =>
      expect(fetchCalls(fetch).sort()).toEqual([
        "GET /api/project/statutes/CPP/429/cited-by/?lang=fr&count=1",
        "GET /api/project/statutes/CPP/431/?lang=fr",
        "GET /api/project/statutes/CPP/431/cited-by/?lang=fr&count=1",
      ]),
    );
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
    expect(within(panel).getByText("21/21")).toBeInTheDocument();
    expect(within(panel).getByText("4/5")).toBeInTheDocument();
    expect(
      within(panel).getByText(
        /La pratique genevoise tend vers le bas de la fourchette/,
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
      screen.getByRole("link", { name: /Références vérifiées 21\/21/ }),
    ).toHaveClass("text-warning");
  });

  it("keeps the search trace collapsed until asked, with source labels", async () => {
    const user = userEvent.setup();
    renderMemo();
    const trace = screen.getByRole("region", {
      name: "Traçabilité de la recherche",
    });
    expect(within(trace).getByText("87")).toBeInTheDocument();
    // The forum search reuses the issue's first query.
    const [query] = within(trace).getAllByText(
      /indemnité détention provisoire injustifiée/,
    );
    expect(query).not.toBeVisible();
    await user.click(
      within(trace).getByRole("button", { name: /Show queries and sources/ }),
    );
    expect(query).toBeVisible();
    expect(within(trace).getByText("Chambre Penale")).toBeVisible();
    // What each search looked for, the issues it served, the forum, and the
    // searches the cap left out.
    expect(within(trace).getByText("For")).toBeVisible();
    expect(within(trace).getAllByText("Règle")).toHaveLength(2);
    expect(within(trace).getByText("I1, I2")).toBeVisible();
    expect(within(trace).getByText("GE")).toBeInTheDocument();
    expect(
      within(trace).getByText("Requêtes non lancées (plafond) (1)"),
    ).toBeVisible();
    expect(
      within(trace).getByText("riparazione torto morale carcerazione"),
    ).toBeVisible();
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
    expect(text).toContain("[Art. 429 al. 1 CPP]");
    expect(text).toContain("[6B_1234/2020]");
    expect(text).not.toContain("**");
    expect(text).toContain("JURISPRUDENCE\n\nJurisprudence fédérale");
    expect(text).toContain(
      "« le droit à réparation suppose une détention contraire à l'article 5 » (Extrait non vérifié)",
    );
    expect(text).toContain("Références vérifiées : 21/21");
    // Same order as on screen.
    const order = [
      "RÉPONSE COURTE",
      "SCÉNARIOS",
      "FAITS",
      "CALCUL",
      "QUESTIONS JURIDIQUES",
      "ARGUMENTS",
      "PROCÉDURE ET DÉLAIS",
      "PRÉPARATION DE L'AUDIENCE",
      "PROJET D'ACTE",
      "BASES LÉGALES",
      "JURISPRUDENCE",
      "RISQUES ET LACUNES",
      "VÉRIFICATION",
    ].map((heading) => text.indexOf(`${heading}\n\n`));
    expect(order.every((position) => position >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    // New sections.
    expect(text).toContain("Chances : bonnes");
    expect(text).toContain(
      "(Estimation fondée sur les sources citées, pas une garantie.)",
    );
    expect(text).toContain(
      "Prochaine étape : Chiffrer et justifier les prétentions [Art. 429 al. 2 CPP]",
    );
    expect(text).toContain("A. Si Acquittement ou classement");
    expect(text).toContain(
      "Fourchette : CHF 13'700 – 27'400 (137 jours à CHF 100–200)",
    );
    expect(text).toContain("Décisions comparables");
    expect(text).toContain("par jour CHF 100");
    expect(text).toContain("Requête en indemnisation (art. 429 CPP)\n1. Faits");
    expect(text).toContain("[6B_1234/2020; AARP/567/2021]");
    expect(text).toContain("Lacunes\n- Aucune décision vaudoise");
    expect(text).toContain("Décisions citées : ATF 143 IV 339");
    expect(text).toContain(
      "Tribunal fédéral, 6B_1234/2020, 1 mars 2021, consid. 2.3\nAppréciation de l'assistant : Favorable · Pertinence élevée · Questions 1, 2 · Arrêt de principe",
    );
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
    expect(chip).toHaveTextContent("[Art. 429 al. 1 CPP]");
  });

  it("offers a way back to the text after following a citation", async () => {
    const user = userEvent.setup();
    renderMemo();
    const answer = screen.getByRole("region", { name: "Réponse courte" });
    const [chip] = within(answer).getAllByRole("button", { name: /\(S1\)$/ });
    await user.click(chip);
    await user.click(screen.getByRole("button", { name: "Back to the text" }));
    expect(chip).toHaveFocus();
    expect(
      screen.queryByRole("button", { name: "Back to the text" }),
    ).not.toBeInTheDocument();
    // Getting the focus back does not reopen the citation's card.
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // Focusing the marker again later still opens it.
    act(() => chip.blur());
    act(() => chip.focus());
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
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

describe("MemoView bottom line and new sections", () => {
  it("puts the chances (as an estimate) and the next step in the hero", () => {
    renderMemo();
    const hero = screen.getByRole("region", { name: "Réponse courte" });
    expect(within(hero).getByText("Chances")).toBeInTheDocument();
    expect(within(hero).getByText("bonnes")).toBeInTheDocument();
    expect(
      within(hero).getByText(
        "Estimation fondée sur les sources citées, pas une garantie.",
      ),
    ).toBeInTheDocument();
    // Neutral colours only: never a green "win" or a red "loss".
    const chances = within(hero)
      .getByText("bonnes")
      .closest("div") as HTMLElement;
    expect(chances.innerHTML).not.toMatch(
      /text-success|text-destructive|bg-success|bg-destructive/,
    );

    expect(within(hero).getByText("Prochaine étape")).toBeInTheDocument();
    expect(
      within(hero).getByText("Chiffrer et justifier les prétentions"),
    ).toBeInTheDocument();
    expect(
      within(hero).getByText(/Dans le délai que fixe l'autorité pénale/),
    ).toBeInTheDocument();
    expect(
      within(hero).getAllByRole("button", { name: /Art\. 429 al\. 2 CPP/ })
        .length,
    ).toBeGreaterThan(0);
  });

  it("shows each scenario as a separate if/then card with its range", () => {
    renderMemo();
    const section = screen.getByRole("region", { name: /^Scénarios/ });
    const cards = within(section).getAllByRole("listitem");
    expect(cards).toHaveLength(3);
    expect(
      within(cards[0]).getByRole("heading", {
        name: "Si Acquittement ou classement",
      }),
    ).toBeInTheDocument();
    expect(within(cards[0]).getByText(/Alors/)).toBeInTheDocument();
    expect(
      within(cards[0]).getByText(
        "CHF 13'700 – 27'400 (137 jours à CHF 100–200)",
      ),
    ).toBeInTheDocument();
    expect(
      within(cards[1]).getByText("CHF 0 (jours imputés)"),
    ).toBeInTheDocument();
  });

  it("puts the facts to establish first", () => {
    renderMemo();
    const facts = screen.getByRole("region", { name: "Faits" });
    const text = facts.textContent ?? "";
    expect(text.indexOf("Faits à établir")).toBeLessThan(
      text.indexOf("La cliente, qui exerce la prostitution"),
    );
  });

  it("shows the calculation with days, basis and sortable comparables", async () => {
    const user = userEvent.setup();
    renderMemo();
    const calc = screen.getByRole("region", { name: "Calcul" });
    expect(within(calc).getByText("137 jours")).toBeInTheDocument();
    expect(within(calc).getByText("art. 73 al. 1 CO")).toBeInTheDocument();

    const table = within(calc).getByRole("table", {
      name: "Décisions comparables",
    });
    const firstColumn = () =>
      within(table)
        .getAllByRole("rowheader")
        .map((cell) => cell.textContent ?? "");
    expect(firstColumn()[0]).toMatch(/^6B_1234\/2020/);

    const perDay = within(table).getByRole("button", { name: "Par jour" });
    await user.click(perDay);
    expect(perDay.closest("th")).toHaveAttribute("aria-sort", "descending");
    expect(firstColumn().map((text) => text.slice(0, 12))).toEqual([
      "6B_1234/2020",
      "AARP/567/202",
      "CEDH, X c. S",
    ]);
    await user.click(perDay);
    expect(perDay.closest("th")).toHaveAttribute("aria-sort", "ascending");
    // Ascending: CHF 100 before CHF 200; a missing daily rate stays last.
    expect(firstColumn().map((text) => text.slice(0, 12))).toEqual([
      "AARP/567/202",
      "6B_1234/2020",
      "CEDH, X c. S",
    ]);

    const link = within(table).getByRole("link", { name: "AARP/567/2021" });
    expect(link).toHaveAttribute(
      "href",
      "/decision/chambre_penale/FIXTURE_AARP_567_2021/",
    );
    expect(within(table).getAllByText("—").length).toBeGreaterThan(0);
  });

  it("numbers the draft outline and copies it as text", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    renderMemo();
    const draft = screen.getByRole("region", { name: "Projet d'acte" });
    expect(
      within(draft).getByText("Requête en indemnisation (art. 429 CPP)"),
    ).toBeInTheDocument();
    expect(within(draft).getAllByRole("listitem")).toHaveLength(5);
    await user.click(
      within(draft).getByRole("button", { name: /Copy outline/ }),
    );
    expect(writeText).toHaveBeenCalledWith(
      expect.stringContaining(
        "Requête en indemnisation (art. 429 CPP)\n1. Faits : arrestation",
      ),
    );
    expect(writeText.mock.calls[0][0]).toContain(
      "2. Tort moral : CHF 200 par jour, subsidiairement CHF 100 par jour [6B_1234/2020] [AARP/567/2021]",
    );
  });

  it("shows the reader's assessment as badges and an overview table", () => {
    renderMemo();
    const s1 = document.getElementById("memo-ref-S1") as HTMLElement;
    expect(within(s1).getByText("Appréciation de l'assistant")).toBeVisible();
    expect(within(s1).getByText("Favorable")).toBeInTheDocument();
    expect(within(s1).getByText("Pertinence élevée")).toBeInTheDocument();
    expect(within(s1).getByText("Arrêt de principe")).toBeInTheDocument();
    expect(within(s1).getByText("Questions 1, 2")).toBeInTheDocument();
    const s2 = document.getElementById("memo-ref-S2") as HTMLElement;
    expect(within(s2).getByText("Défavorable")).toBeInTheDocument();
    expect(within(s2).getByText("Ancien droit")).toBeInTheDocument();
    expect(within(s2).getByText("Question 2")).toBeInTheDocument();
    // Decisions without an assessment (older memos) show none.
    const s3 = document.getElementById("memo-ref-S3") as HTMLElement;
    expect(within(s3).queryByText("Appréciation de l'assistant")).toBeNull();

    const caseLaw = screen.getByRole("region", { name: "Jurisprudence" });
    const table = within(caseLaw).getByRole("table");
    const rows = within(table)
      .getAllByRole("row")
      .slice(1)
      .map((row) =>
        within(row)
          .getAllByRole("cell")
          .slice(1)
          .map((cell) => cell.textContent),
      );
    expect(rows).toEqual([
      [
        "6B_1234/2020",
        "Tribunal fédéral",
        "1 mars 2021",
        "Favorable · Pertinence élevée · Arrêt de principe",
        "1, 2",
      ],
      ["6B_5678/2021", "Tribunal fédéral", "", "", ""],
      [
        "AARP/567/2021",
        "Chambre pénale d'appel et de révision (GE) · GE",
        "17 août 2021",
        "Défavorable · Pertinence moyenne · Ancien droit",
        "2",
      ],
      [
        "CEDH, X c. Suisse, n° 12345/19, 12.1.2021",
        "Cour européenne des droits de l'homme",
        "12 janvier 2021",
        "",
        "",
      ],
    ]);
  });

  it("gives each verified point quote its own link to the passage", () => {
    renderMemo();
    const s1 = document.getElementById("memo-ref-S1") as HTMLElement;
    const links = within(s1).getAllByRole("link", {
      name: /^Open at passage: 6B_1234\/2020/,
    });
    expect(links).toHaveLength(2);
    expect(links[1]).toHaveAttribute(
      "href",
      expect.stringContaining("?q=Pour%20une%20d%C3%A9tention%20plus%20longue"),
    );
  });

  it("lists the rules a decision states and the decisions it cites", () => {
    renderMemo();
    const s1 = document.getElementById("memo-ref-S1") as HTMLElement;
    expect(within(s1).getByText("Règles dégagées")).toBeInTheDocument();
    expect(
      within(s1).getByText(
        /Taux journalier réduit pour une détention de plusieurs mois/,
      ),
    ).toBeInTheDocument();
    expect(within(s1).getByText(/ATF 143 IV 339/)).toBeInTheDocument();
    // Cited decisions are plain text, not links.
    expect(
      within(s1).queryByRole("link", { name: /ATF 143 IV 339/ }),
    ).toBeNull();
    expect(within(s1).getByText(/· 22 jours/)).toBeInTheDocument();
  });

  it("shows risks and gaps together", () => {
    renderMemo();
    const section = screen.getByRole("region", { name: "Risques et lacunes" });
    expect(within(section).getByText("Lacunes")).toBeInTheDocument();
    expect(
      within(section).getByText(
        "Aucune décision vaudoise pertinente n'a été trouvée.",
      ),
    ).toBeInTheDocument();
  });

  it("renders a memo without any of the optional keys", async () => {
    const { normalizeMemo } = await import("@/api/research");
    const memo = normalizeMemo({
      ...researchMemoFixture,
      assessment: undefined,
      draft: undefined,
      gaps: undefined,
      amounts: { ...researchMemoFixture.amounts, comparables: undefined },
      case_law: researchMemoFixture.case_law.map((decision) => ({
        ...decision,
        points: undefined,
        cited: undefined,
      })),
    });
    renderMemo(memo);
    const headings = screen
      .getAllByRole("heading", { level: 2 })
      .map((heading) => heading.textContent);
    expect(headings).not.toContain("Scénarios");
    expect(headings).not.toContain("Projet d'acte");
    expect(headings).toContain("Calcul");
    expect(headings).toContain("Risques et lacunes");
    expect(screen.queryByText("Chances")).not.toBeInTheDocument();
    expect(screen.queryByText("Prochaine étape")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("table", { name: "Décisions comparables" }),
    ).toBeNull();
    expect(screen.queryByText("Règles dégagées")).toBeNull();
  });

  it("labels the new sections in German, Italian and English", () => {
    for (const [language, expected] of [
      [
        "de",
        [
          "Szenarien",
          "Berechnung",
          "Entwurf der Eingabe",
          "Risiken und Lücken",
        ],
      ],
      ["it", ["Scenari", "Calcolo", "Bozza dell'atto", "Rischi e lacune"]],
      ["en", ["Scenarios", "Calculation", "Draft outline", "Risks and gaps"]],
    ] as const) {
      const { unmount } = renderMemo({ ...researchMemoFixture, language });
      for (const heading of expected) {
        expect(
          screen.getByRole("heading", { level: 2, name: heading }),
        ).toBeInTheDocument();
      }
      unmount();
    }
  });
});

describe("Practice in the memo", () => {
  /** The fixture memo, citing a Federal Council decision too. */
  function memoWithPractice(): ResearchMemo {
    const [federal] = researchMemoFixture.case_law;
    return {
      ...researchMemoFixture,
      case_law: [
        ...researchMemoFixture.case_law,
        {
          ...federal,
          id: "S9",
          source: "ch_br",
          record_key: "CH_BR_001_2025-10-08-beschwerde-eda",
          court: "Conseil fédéral",
          level: "administrative",
          citation: "Conseil fédéral, 8 octobre 2025",
          decision_date: "2025-10-08",
          amounts: [],
          points: [],
        },
      ],
      search_trace: researchMemoFixture.search_trace && {
        ...researchMemoFixture.search_trace,
        levels: {
          ...researchMemoFixture.search_trace.levels,
          administrative: { found: 3, read: 1, retained: 1 },
        },
      },
    };
  }

  it("lists practice after the courts, under a heading of its own", () => {
    renderMemo(memoWithPractice());
    const caseLaw = screen.getByRole("region", {
      name: "Jurisprudence et pratique",
    });
    const groups = within(caseLaw)
      .getAllByRole("heading", { level: 3 })
      .map((heading) => heading.textContent);
    expect(groups).toEqual([
      "Jurisprudence fédérale2",
      "Jurisprudence cantonale1",
      "Jurisprudence internationale1",
      "Pratique administrative (autorités qui ne sont pas des tribunaux)1",
    ]);
    // The overview says what the body is.
    expect(
      within(caseLaw).getByText("Conseil fédéral · Pratique administrative"),
    ).toBeInTheDocument();
  });

  it("counts practice apart in the search trace", () => {
    renderMemo(memoWithPractice());
    const trace = screen.getByRole("region", {
      name: "Traçabilité de la recherche",
    });
    expect(
      within(trace).getByRole("rowheader", {
        name: "Pratique administrative (autorités qui ne sont pas des tribunaux)",
      }),
    ).toBeInTheDocument();
  });

  it("heads the copied section case law and practice", () => {
    const text = memoToText(memoWithPractice(), FIXTURE_QUESTION);
    expect(text).toContain("JURISPRUDENCE ET PRATIQUE");
    expect(
      text.indexOf(
        "Pratique administrative (autorités qui ne sont pas des tribunaux)",
      ),
    ).toBeGreaterThan(text.indexOf("Jurisprudence internationale"));
    expect(memoToText(researchMemoFixture, FIXTURE_QUESTION)).not.toContain(
      "JURISPRUDENCE ET PRATIQUE",
    );
  });
});

describe("ECHR attribution in the memo", () => {
  it("credits the Court on ECHR decision cards only", () => {
    renderMemo();
    const echr = document.getElementById("memo-ref-S3") as HTMLElement;
    expect(within(echr).getByText(/© ECHR-CEDH/)).toBeInTheDocument();
    expect(within(echr).getByRole("link", { name: /HUDOC/ })).toHaveAttribute(
      "href",
      "https://hudoc.echr.coe.int/",
    );
    const federal = document.getElementById("memo-ref-S1") as HTMLElement;
    expect(within(federal).queryByText(/ECHR-CEDH/)).toBeNull();
  });

  it("keeps the credit in the copied text", () => {
    const text = memoToText(researchMemoFixture, FIXTURE_QUESTION);
    const echr = text.indexOf("CEDH, X c. Suisse");
    expect(text.indexOf("© ECHR-CEDH", echr)).toBeGreaterThan(echr);
    expect(text.match(/© ECHR-CEDH/g)).toHaveLength(1);
  });
});
