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

import { normalizeMemo, type ResearchMemo } from "@/api/research";
import { MemoView } from "@/components/research/memo-view";
import { CITATION_HIGHLIGHT_MS } from "@/hooks/use-memo-citations";
import { __setAppContextForTests } from "@/lib/context";
import table from "@/lib/memo-labels.json";
import { formatNumber } from "@/lib/utils";
import {
  fill,
  formatMemoNumber,
  MEMO_ANNEX_SECTIONS,
  MEMO_SECTIONS,
  memoLabels,
  VERIFIER_REMOVALS,
  VERIFIER_UNVERIFIED,
} from "@/lib/research-labels";
import {
  basisMatch,
  basisParts,
  bodyComparables,
  comparableCaveats,
  memoToText,
  otherPoints,
  presentAnnexes,
  quantumRows,
  todoRows,
  verificationLine,
} from "@/lib/research-memo";
import { statuteCitedByFixture } from "@/test/fixtures/decision";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";
import {
  FIXTURE_QUESTION,
  researchMemoFixture,
} from "@/test/fixtures/research-memo";
import comparablesFixture from "@/test/fixtures/research-comparables.json";
import v2Fixture from "@/test/fixtures/research-memo-v2.json";
import { TestProviders } from "@/test/research-test-utils";

/** A memo with every field of the v2 layout (shared with the Word tests). */
const v2Memo = (): ResearchMemo => normalizeMemo(v2Fixture);

/**
 * The body headings of the v2 fixture, in the note's order: its risk and
 * adverse argument share their source with its issue and go under it (no
 * « Risques et arguments adverses »); its conclusions and pleading outline
 * go under « Projet d'acte ».
 */
const v2Sections = (labels: ReturnType<typeof memoLabels>): string[] =>
  MEMO_SECTIONS.filter((key) => key !== "risks").map((key) =>
    key === "conclusions" ? labels.sections.draft : labels.sections[key],
  );

/** A verification report with nothing removed or left to check. */
const CLEAN = {
  citations_total: 9,
  citations_verified: 9,
  quotes_total: 1,
  quotes_verified: 1,
  removed: 0,
  unverified: 0,
  unsupported_statements: [],
  warnings: [],
};

function renderMemo(memo: ResearchMemo = researchMemoFixture) {
  return render(
    <TestProviders>
      <MemoView memo={memo} question={FIXTURE_QUESTION} />
    </TestProviders>,
  );
}

/** Open the appendices, collapsed on screen (« Tout afficher (n) »). */
function openAppendices() {
  for (const region of document.querySelectorAll<HTMLElement>(
    "[data-annex-body][data-state='closed']",
  )) {
    const toggle = document.querySelector<HTMLElement>(
      `[aria-controls="${region.id}"]`,
    );
    if (toggle) fireEvent.click(toggle);
  }
}

/** The memo with its appendices open. */
function renderMemoOpen(memo: ResearchMemo = researchMemoFixture) {
  const view = renderMemo(memo);
  openAppendices();
  return view;
}

const SOURCE_LABELS = new Map([
  ["bundesgericht", "Tribunal fédéral"],
  ["chambre_penale", "Chambre Penale"],
  ["vd_tc", "Vaud — Tribunal cantonal"],
]);

function h2s(): string[] {
  return screen
    .getAllByRole("heading", { level: 2 })
    .map((heading) => heading.textContent ?? "");
}

/** The text of the body (page 1 and the sections), appendix left out. */
function bodyText(): string {
  return Array.from(
    document.querySelectorAll<HTMLElement>("section[id^='memo-']"),
  )
    .filter((section) => !section.id.startsWith("memo-annex"))
    .map((section) => section.textContent ?? "")
    .join("\n");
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

describe("memo labels shared with the Word export", () => {
  it("has the same keys and placeholders in every language", () => {
    const shape = (value: unknown, path = ""): string[] =>
      value && typeof value === "object"
        ? Object.entries(value).flatMap(([key, child]) =>
            shape(child, `${path}.${key}`),
          )
        : [
            `${path}:${[...String(value).matchAll(/\{(\w+)\}/g)]
              .map((match) => match[1])
              .sort()
              .join(",")}`,
          ];
    const french = shape(table.labels.fr);
    for (const language of ["de", "it", "en"] as const) {
      expect(shape(table.labels[language])).toEqual(french);
    }
  });

  it.each([
    ["fr", 27400, "27'400"],
    ["fr", 2500.5, "2'500,5"],
    ["fr", 34.634, "34,63"],
    ["fr", 1234567, "1'234'567"],
    ["fr", -1500, "-1'500"],
    ["de", 13700.25, "13'700.25"],
    ["it", 1000, "1000"],
    ["it", 13700, "13'700"],
    ["en", 13700, "13,700"],
    ["fr", 200, "200"],
  ])(
    "writes numbers as the Word export does, whatever the browser (%s %d)",
    (language, value, expected) => {
      expect(formatMemoNumber(value, memoLabels(language))).toBe(expected);
    },
  );

  it("names every section of the order in every language", () => {
    for (const language of ["fr", "de", "it", "en"]) {
      const labels = memoLabels(language);
      for (const key of MEMO_SECTIONS)
        expect(labels.sections[key]).toBeTruthy();
      for (const key of MEMO_ANNEX_SECTIONS)
        expect(labels.annexSections[key]).toBeTruthy();
    }
  });
});

describe("MemoView order", () => {
  it("renders page 1, the body and the appendix in the shared order", () => {
    renderMemo(v2Memo());
    const labels = memoLabels("fr");
    expect(h2s()).toEqual([
      ...v2Sections(labels),
      labels.sections.annex,
      "A. Jurisprudence",
      "B. Textes légaux",
      "C. Tableau complet des montants",
      "D. Méthode et vérification",
    ]);
    // The table of contents lists the same sections, in the memo language.
    const toc = screen.getByRole("navigation", { name: "Sommaire" });
    expect(
      within(toc)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(h2s().filter((heading) => heading !== labels.sections.annex));
    // The follow-up questions are printed after the appendix.
    expect(
      screen.getByRole("heading", {
        name: labels.sections.followUp,
        hidden: true,
      }),
    ).not.toBeVisible();
  });

  it("renders an old memo, every field in its place", () => {
    renderMemo();
    expect(h2s()).toEqual([
      "L'essentiel",
      "Faits : établi et à démontrer",
      "Analyse",
      "Chiffrage",
      "Risques et arguments adverses",
      "Procédure et délais",
      "Limites de la recherche",
      // No conclusions: the old draft outline takes their place.
      "Projet d'acte",
      "Annexes",
      "A. Jurisprudence",
      "B. Textes légaux",
      "C. Tableau complet des montants",
      "D. Méthode et vérification",
    ]);
    expect(
      screen.getByText(/Données de démonstration pour les tests/),
    ).toBeInTheDocument();
  });

  it("uses the memo's language for every heading", () => {
    for (const language of ["de", "it", "en"] as const) {
      const labels = memoLabels(language);
      const { unmount } = renderMemo({ ...v2Memo(), language });
      expect(h2s().slice(0, v2Sections(labels).length)).toEqual(
        v2Sections(labels),
      );
      expect(h2s()).toContain(labels.sections.annex);
      expect(h2s()).toContain(`A. ${labels.annexSections.caseLaw}`);
      unmount();
    }
  });

  it("renders a memo without any optional field", () => {
    renderMemo(normalizeMemo({ title: "Vide" }));
    expect(h2s()).toEqual(["L'essentiel"]);
    expect(
      screen.getByText(/Rapport de vérification indisponible/),
    ).toBeInTheDocument();
  });
});

describe("Page 1, « L'essentiel »", () => {
  it("leads with the figure, on its own line, right after the answer", () => {
    renderMemo(v2Memo());
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const headline = within(page).getByTestId("memo-amount-headline");
    expect(headline).toHaveTextContent(/^CHF 13'700 – 27'400$/);
    // A conditional hypothesis, never a predictable amount.
    expect(within(page).getByTestId("memo-amount-note")).toHaveTextContent(
      "Hypothèse conditionnelle, non un montant prévisible",
    );
    // The calculation follows on its own line, then the scenarios.
    expect(page).toHaveTextContent(
      /Réponse.*Montant\s*CHF 13'700 – 27'400\s*Hypothèse conditionnelle, non un montant prévisible\s*137 jours × CHF 100 à 200 par jour/,
    );
    const text = page.textContent ?? "";
    const scenarios = within(page).queryByRole("table", { name: "Scénarios" });
    if (scenarios) {
      expect(text.indexOf("Montant")).toBeLessThan(
        text.indexOf(scenarios.textContent ?? ""),
      );
    }
  });

  it.each([
    [{ low: 27400, high: 27400 }, "CHF 27'400"],
    [{ low: 27400, high: 27400, ceiling: true }, "CHF 27'400 avant réduction"],
  ])("gives one figure, unreduced when it is a ceiling", (patch, expected) => {
    const raw = structuredClone(v2Fixture) as Record<string, unknown> & {
      amounts: { calculation: Record<string, unknown> };
    };
    Object.assign(raw.amounts.calculation, patch);
    renderMemo(normalizeMemo(raw));
    const page = screen.getByRole("region", { name: "L'essentiel" });
    expect(within(page).getByTestId("memo-amount-headline")).toHaveTextContent(
      new RegExp(`^${expected}$`),
    );
  });

  it("never reads a ceiling on an unchecked figure", () => {
    const raw = structuredClone(v2Fixture) as Record<string, unknown> & {
      amounts: { calculation: Record<string, unknown> };
    };
    Object.assign(raw.amounts.calculation, {
      determined: false,
      ceiling: true,
      reason: "le taux n'est pas établi",
    });
    const memo = normalizeMemo(raw);
    expect(memo.amounts.calculation?.ceiling).toBe(false);
    renderMemo(memo);
    const page = screen.getByRole("region", { name: "L'essentiel" });
    expect(within(page).queryByTestId("memo-amount-headline")).toBeNull();
    expect(page).toHaveTextContent(/Montant non déterminé/);
  });

  it("shows the scenarios without their sources", () => {
    const memo = v2Memo();
    renderMemo({
      ...memo,
      assessment: memo.assessment && {
        ...memo.assessment,
        scenarios: [
          {
            id: "A",
            condition: "Acquittement [L1]",
            outcome: "Indemnité pleine [S1], réduite si faute [S2].",
            rating: "" as const,
            amount_range: "CHF 13'700 – 27'400",
            citations: ["S3"],
          },
        ],
      },
    });
    const table = screen.getByRole("table", { name: "Scénarios" });
    expect(table).toHaveTextContent(
      /A\.\s*Acquittement.*Indemnité pleine, réduite si faute\./,
    );
    expect(within(table).queryAllByRole("button")).toHaveLength(0);
    expect(table).not.toHaveTextContent(/\[[LS]\d/);
  });

  it("shows the answer, the amount, what to do and by when, risk and chances", () => {
    renderMemo(v2Memo());
    const page = screen.getByRole("region", { name: "L'essentiel" });
    expect(within(page).getByText("Réponse")).toBeInTheDocument();
    expect(within(page).getByText("CHF 13'700 – 27'400")).toBeInTheDocument();
    const todo = within(page).getByRole("table", { name: "À faire" });
    const rows = within(todo).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    // The step whose deadline forfeits a right comes first, and says so;
    // what starts it and before whom are in « Procédure et délais ».
    expect(rows[0]).toHaveTextContent(
      /Chiffrer et documenter les prétentions.*dans le délai fixé par le Ministère public.*droit pouvant être perdu si le délai est manqué/,
    );
    expect(
      within(page).queryByText("Ministère public du canton de Genève"),
    ).toBeNull();
    expect(rows[1]).not.toHaveTextContent(/droit pouvant être perdu/);
    expect(page).toHaveTextContent(
      "Tous les délais, autorités et points de départ : voir « Procédure et délais ».",
    );
    expect(
      screen.getByRole("region", { name: "Procédure et délais" }),
    ).toHaveTextContent(/Ministère public du canton de Genève/);
    expect(within(page).getByText("Risque principal")).toBeInTheDocument();
    expect(within(page).getByText("Bonnes chances")).toBeInTheDocument();
    expect(
      within(page).getByText("Fiabilité de la recherche"),
    ).toBeInTheDocument();
    expect(within(page).getByText("moyenne")).toBeInTheDocument();
  });

  it("falls back, for an old memo, to the next action and the procedure deadlines", () => {
    const rows = todoRows(researchMemoFixture);
    expect(rows.map((row) => row.action)).toEqual([
      "Chiffrer et justifier les prétentions",
      // The same step from the procedure is not repeated.
      "Recours contre une indemnisation insuffisante",
    ]);
    expect(rows[1].deadline).toBe("10 jours dès la notification");

    renderMemo();
    const page = screen.getByRole("region", { name: "L'essentiel" });
    expect(
      within(page).getByRole("table", { name: "À faire" }),
    ).toHaveTextContent(/10 jours dès la notification/);
    // The figure: the amount items when there is no checked calculation.
    expect(within(page).getByText("Montant")).toBeInTheDocument();
    expect(within(page).getByText("CHF 13'700 – 27'400")).toBeInTheDocument();
  });

  it("shows at most 3 scenarios, the rest one click away", async () => {
    const user = userEvent.setup();
    const [first] = researchMemoFixture.assessment?.scenarios ?? [];
    const scenarios = ["A", "B", "C", "D", "E"].map((id) => ({
      ...first,
      id,
      condition: `Hypothèse ${id}`,
    }));
    renderMemo({
      ...researchMemoFixture,
      assessment: researchMemoFixture.assessment && {
        ...researchMemoFixture.assessment,
        scenarios,
      },
    });
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const tableElement = within(page).getByRole("table", { name: "Scénarios" });
    expect(within(tableElement).getByText("Hypothèse D")).not.toBeVisible();
    await user.click(
      within(page).getByRole("button", { name: "Tout afficher (5)" }),
    );
    expect(within(tableElement).getByText("Hypothèse D")).toBeVisible();
  });

  it("says what was verified, and never shows green when something was removed", () => {
    const fr = VERIFIER_REMOVALS.amount["warn.amount_dropped"].fr;
    const warning = fill(fr, { amount: "CHF 40'000", decision: "6B_1/2020" });
    const memo = v2Memo();
    const line = verificationLine(memo);
    expect(line.state).toBe("attention");
    expect(line.parts).toEqual([
      "1 extrait retrouvé mot pour mot dans les décisions citées",
      "Retirés car introuvables dans la source : 1 montant",
    ]);
    expect(memo.verification?.warnings).toContain(
      warning.replace("6B_1/2020", "6B_1111/2022"),
    );

    renderMemo(memo);
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const status = within(page).getByText(/1 extrait retrouvé mot pour mot/);
    expect(status).toHaveTextContent(
      "Retirés car introuvables dans la source : 1 montant",
    );
    expect(status).toHaveTextContent(
      /^Contrôle automatique, non une validation juridique : 1 extrait/,
    );
    expect(status.closest("div")?.innerHTML ?? "").not.toMatch(
      /text-success|bg-success/,
    );
    expect(
      within(page).getByRole("link", { name: "détails en annexe" }),
    ).toHaveAttribute("href", "#memo-annex-method");
  });

  it("counts a daily rate the decision did not award as to check", () => {
    // AARP/167/2024 awarded CHF 60 a day; the G1 dossier's table read CHF
    // 120 (review of 12 December 2026).
    const rate = VERIFIER_UNVERIFIED.rate["warn.rate_mismatch"].fr;
    const line = verificationLine({
      ...v2Memo(),
      verification: {
        ...CLEAN,
        unverified: 1,
        warnings: [
          fill(rate, {
            written: "CHF 120",
            decision: "AARP/167/2024 [S3]",
            awarded: "CHF 60",
            excerpt: "AARP/167/2024 [S3] : CHF 120 par jour.",
          }),
        ],
      },
    });
    expect(line.state).toBe("attention");
    expect(line.parts).toContain("À vérifier : 1 taux attribué à une décision");
  });

  it("counts figures an older memo marked unverified as to check", () => {
    const labels = memoLabels("fr");
    const line = verificationLine({
      ...v2Memo(),
      short_answer: `Environ CHF 30'000 ${labels.unverifiedMarkers.amount}, délai ${labels.unverifiedMarkers.deadline}.`,
      verification: { ...CLEAN, removed: null, unverified: null },
    });
    expect(line.state).toBe("attention");
    expect(line.parts).toContain("À vérifier : 1 montant, 1 délai");
  });

  it("uses the engine's counts of removed and unverified points", () => {
    const figure = VERIFIER_UNVERIFIED.figure["warn.number_unsourced"].fr;
    const line = verificationLine({
      ...v2Memo(),
      verification: {
        ...CLEAN,
        removed: 3,
        unverified: 2,
        warnings: [
          fill(VERIFIER_REMOVALS.amount["warn.amount_dropped"].fr, {
            amount: "CHF 1",
            decision: "6B_1/2020",
          }),
          fill(figure, { value: "CHF 30'000" }),
        ],
      },
    });
    expect(line.state).toBe("attention");
    expect(line.parts).toEqual([
      "1 extrait retrouvé mot pour mot dans les décisions citées",
      "Retirés car introuvables dans la source : 1 montant, 2 autres éléments",
      "À vérifier : 1 chiffre sans source, 1 autre point",
    ]);
    // Counts alone, without the messages, still never read as all clear.
    const bare = verificationLine({
      ...v2Memo(),
      verification: { ...CLEAN, removed: 2, unverified: 1 },
    });
    expect(bare.parts.slice(1)).toEqual([
      "Retirés car introuvables dans la source : 2 éléments",
      "À vérifier : 1 point non vérifié",
    ]);
    expect(bare.state).toBe("attention");
  });

  it("shows green only when nothing was removed or left to check", () => {
    const line = verificationLine({ ...v2Memo(), verification: CLEAN });
    expect(line.state).toBe("verified");
    expect(verificationLine({ ...v2Memo(), verification: null }).state).toBe(
      "unavailable",
    );
  });

  it("explains the former-law flag instead of a bare badge", () => {
    renderMemo(v2Memo());
    const card = document.getElementById("memo-ref-S2") as HTMLElement;
    expect(
      within(card).getByText(
        "ancien droit : art. 429 CPP, modifié le 1.1.2024",
      ),
    ).toBeInTheDocument();
    // The comparable AARP/222/2021 is flagged where it is compared, with
    // the same reason.
    expect(bodyText()).not.toMatch(
      /ancien droit(?! : art\. 429 CPP, modifié le 1\.1\.2024)/,
    );
  });
});

describe("A scenario's chances", () => {
  it("shows them before its outcome, and nothing for an older memo", () => {
    const memo = v2Memo();
    const first = { condition: "Hypothèse", amount_range: "", citations: [] };
    renderMemo({
      ...memo,
      assessment: {
        ...memo.assessment!,
        scenarios: [
          { ...first, id: "A", outcome: "Indemnité due", rating: "poor" },
          { ...first, id: "B", outcome: "Rien à attendre", rating: "" },
        ],
      },
    });
    const [rated, older] = [
      screen.getByRole("row", { name: /Indemnité due/ }),
      screen.getByRole("row", { name: /Rien à attendre/ }),
    ];
    expect(rated).toHaveTextContent("Faibles chances : Indemnité due");
    expect(older).not.toHaveTextContent(/chances/i);
  });
});

describe("Body sections", () => {
  it("replaces source keys and issue ids with court names and question numbers", () => {
    renderMemo({
      ...researchMemoFixture,
      gaps: ["La pratique de vd_tc sur l'issue I2 n'a pas été trouvée."],
    });
    const limits = screen.getByRole("region", {
      name: "Limites de la recherche",
    });
    expect(limits).toHaveTextContent(
      "La pratique de Vaud — Tribunal cantonal sur la question 2 n'a pas été trouvée.",
    );
    expect(bodyText()).not.toMatch(/\bvd_tc\b|\bI\d\b|\bL\d\b|\bS\d\b/);
  });

  it("keeps the list of sources without results out of the limits", () => {
    renderMemo(v2Memo());
    const limits = screen.getByRole("region", {
      name: "Limites de la recherche",
    });
    expect(limits).toHaveTextContent("La pratique genevoise récente");
    expect(limits).not.toHaveTextContent(/Aucune décision trouvée/);
    const method = screen.getByRole("region", {
      name: "D. Méthode et vérification",
    });
    expect(method).toHaveTextContent(/Vaud — Tribunal cantonal/);
  });

  it("merges the client questions with the missing facts, then the documents", () => {
    renderMemo(v2Memo());
    const section = screen.getByRole("region", {
      name: "Faits : établi et à démontrer",
    });
    expect(section).toHaveTextContent(
      /Questions au client.*Les dates exactes.*Quelles sont les dates.*Pièces.*Décisions de mise en détention.*Réunir l'ordonnance.*Hypothèses retenues/,
    );
    expect(within(section).getAllByRole("checkbox")).toHaveLength(2);
  });

  it("numbers the conclusions and the analysis once", () => {
    renderMemo(v2Memo());
    const conclusions = screen.getByRole("region", { name: "Projet d'acte" });
    const [numbered] = within(conclusions).getAllByRole("list");
    expect(within(numbered).getAllByRole("listitem")).toHaveLength(2);
    const procedure = screen.getByRole("region", {
      name: "Procédure et délais",
    });
    // « 1. Chiffrer … » from the engine is not numbered again.
    expect(procedure).not.toHaveTextContent(/1\.\s*1\./);
    expect(procedure).toHaveTextContent(
      "Chiffrer et documenter les prétentions",
    );
  });

  it("lists the provisions an issue cites as markers, their text on hover", async () => {
    const user = userEvent.setup();
    renderMemo(v2Memo());
    const analysis = screen.getByRole("region", { name: "Analyse" });
    // The statutes the issue cites, never their text (in appendix B).
    expect(analysis).not.toHaveTextContent(/une réparation du tort moral/);
    const cited = within(analysis).getByText(/^Textes cités/)
      .parentElement as HTMLElement;
    const chips = within(cited).getAllByRole("button");
    expect(chips.map((chip) => chip.getAttribute("aria-label"))).toEqual([
      "Art. 429 al. 1 let. c CPP — Prétentions",
      "Art. 73 al. 1 CO — Intérêts",
    ]);
    await user.hover(chips[0]);
    const card = await screen.findByRole("dialog", {
      name: "Art. 429 al. 1 let. c CPP — Prétentions",
    });
    expect(card).toHaveTextContent(/une réparation du tort moral/);
  });

  it("lets the lawyer tick the documents to gather", async () => {
    const user = userEvent.setup();
    renderMemo();
    const evidence = screen.getByRole("region", {
      name: "Faits : établi et à démontrer",
    });
    const box = within(evidence).getByRole("checkbox", {
      name: /Calculer la durée exacte/,
    });
    await user.click(box);
    expect(box).toBeChecked();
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

describe("Amounts", () => {
  it("never shows a figure the engine could not determine", () => {
    const memo = v2Memo();
    const calculation = memo.amounts.calculation;
    if (!calculation) throw new Error("fixture");
    renderMemo({
      ...memo,
      amounts: {
        ...memo.amounts,
        calculation: {
          ...calculation,
          determined: false,
          low: null,
          high: null,
          text: "Montant non déterminé : le taux journalier n'est pas établi.",
          reason: "le taux journalier n'est pas établi",
          components: calculation.components.map((c) => ({
            ...c,
            low: null,
            high: null,
          })),
        },
      },
    });
    const page = screen.getByRole("region", { name: "L'essentiel" });
    expect(page).toHaveTextContent(
      "Montant non déterminé : le taux journalier n'est pas établi",
    );
    // (The engine also rewrites the short answer; only the line is checked.)
    expect(within(page).queryByText("CHF 13'700 – 27'400")).toBeNull();
  });

  it("shows one row per head of claim, then the other items", () => {
    renderMemo(v2Memo());
    const amounts = screen.getByRole("region", { name: "Chiffrage" });
    const table = within(amounts).getByRole("table", { name: "Chiffrage" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent(
      /Tort moral.*137 jours × CHF 100 – 200 par jour.*CHF 13'700 – 27'400/,
    );
    expect(rows[1]).toHaveTextContent(/Intérêts moratoires.*5 % l'an/);
  });

  it("never shows one figure as a range", () => {
    // A lawyer's review of the G1 dossier: « Bas » and « Haut » both at
    // CHF 27'400 read as a range where there is one figure.
    const raw = structuredClone(v2Fixture) as Record<string, unknown> & {
      amounts: {
        calculation: Record<string, unknown> & {
          components: Record<string, unknown>[];
        };
      };
    };
    Object.assign(raw.amounts.calculation, { low: 27400, high: 27400 });
    Object.assign(raw.amounts.calculation.components[0], {
      low: 27400,
      high: 27400,
    });
    renderMemo(normalizeMemo(raw));
    const table = within(
      screen.getByRole("region", { name: "Chiffrage" }),
    ).getByRole("table", { name: "Chiffrage" });
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((cell) => cell.textContent);
    expect(headers).toContain("Montant");
    expect(headers).not.toContain("Bas");
    expect(headers).not.toContain("Haut");
    const [row] = within(table).getAllByRole("row").slice(1);
    expect(row).toHaveTextContent("CHF 27'400");
    expect(row).not.toHaveTextContent("CHF 27'400 – 27'400");
  });

  it("shows a head counted in a base the question does not give", () => {
    // No salary in the question: « 2 – 4 mois de salaire », no figure.
    const raw = structuredClone(v2Fixture) as Record<string, unknown> & {
      amounts: { calculation: Record<string, unknown> };
    };
    Object.assign(raw.amounts.calculation, {
      determined: false,
      low: null,
      high: null,
      reason: "la question ne donne pas le montant de base (salaire)",
      missing_bases: ["salaire"],
      components: [
        {
          label: "Indemnité pour congé abusif",
          basis: "",
          quantity: 2,
          quantity_high: 4,
          unit: "month",
          base: "salaire",
          rate: null,
          low_rate: null,
          low: null,
          high: null,
          citations: ["S1"],
        },
      ],
    });
    const memo = normalizeMemo(raw);
    expect(memo.amounts.calculation?.missing_bases).toEqual(["salaire"]);
    const [row] = quantumRows(memo, memoLabels("fr"));
    expect(row.label).toBe("Indemnité pour congé abusif");
    expect(row.calculation).toBe("2 – 4 mois de salaire");
    expect(row.low).toBeNull();
  });

  it("shows the practice of the decisions read beside a base line", () => {
    const raw = structuredClone(v2Fixture) as Record<string, unknown> & {
      amounts: { calculation: Record<string, unknown> };
    };
    Object.assign(raw.amounts.calculation, {
      determined: false,
      low: null,
      high: null,
      components: [
        {
          label: "Indemnité pour congé abusif",
          basis: "art. 336a CO",
          quantity: 2,
          quantity_high: 4,
          unit: "month",
          base: "salaire",
          rate: null,
          low_rate: null,
          low: null,
          high: null,
          citations: ["S1"],
          practice: {
            low: 1,
            high: 6,
            median: 4,
            decisions: 3,
            citations: ["S2", "S1"],
            forum: {
              low: 6,
              high: 6,
              median: null,
              decisions: 1,
              citations: ["S1"],
              canton: "GE",
            },
          },
        },
      ],
    });
    const [row] = quantumRows(normalizeMemo(raw), memoLabels("fr"));
    expect(row.calculation).toBe(
      "2 – 4 mois de salaire (pratique des décisions lues : 1 – 6 mois, " +
        "médiane 4 ; GE : 6 mois)",
    );
    expect(row.citations).toEqual(["S1", "S2"]);
  });

  it("compares indemnities in months of salary", () => {
    const memo = v2Memo();
    renderMemo({
      ...memo,
      amounts: {
        ...memo.amounts,
        comparables: [
          {
            ...memo.amounts.comparables[0],
            amount: 11200,
            unit: "total",
            days: null,
            months: 2,
            daily_rate: null,
          },
        ],
      },
    });
    const table = screen.getByRole("table", { name: "Décisions comparables" });
    expect(
      within(table).getByRole("columnheader", { name: "Mois" }),
    ).toBeInTheDocument();
    expect(table).toHaveTextContent(/CHF 11'200 au total.*2/);
  });
});

describe("Comparables", () => {
  it("shows awarded amounts only, forum canton first; the rest in the appendix", () => {
    const comparables = bodyComparables(v2Memo());
    expect(comparables.rows.map((row) => [row.source_id, row.kind])).toEqual([
      ["S2", "awarded"],
      ["S1", "awarded"],
    ]);
    expect(comparables.more).toBe(3);

    renderMemo(v2Memo());
    const amounts = screen.getByRole("region", { name: "Chiffrage" });
    const comparablesTable = within(amounts).getByRole("table", {
      name: "Décisions comparables",
    });
    expect(comparablesTable).not.toHaveTextContent(/30'000|2'500/);
    expect(amounts).toHaveTextContent("3 autres montants en annexe");
    const annex = screen.getByRole("region", {
      name: "C. Tableau complet des montants",
    });
    expect(annex).toHaveTextContent(/CHF 30'000.*demandé/);
    expect(annex).toHaveTextContent(/CHF 2'500.*frais/);
    expect(annex).toHaveTextContent(
      /CHF 30 par jour.*autre \(peine, restitution\)/,
    );
  });

  it("without a calculation, shows only awards for the client's heads", () => {
    // Research 218: an award of unknown basis (CHF 584,016.70) beside one
    // for an abusive dismissal (CHF 29,750, art. 336a CO).
    const memo = v2Memo();
    memo.amounts.calculation = null;
    memo.amounts.items = [
      {
        label: "Indemnité pour congé abusif",
        value: "À déterminer",
        citations: [],
        days: null,
        basis: "Art. 336a CO",
      },
      {
        label: "Tort moral",
        value: "À déterminer",
        citations: [],
        days: null,
        basis: "Art. 49 CO",
      },
    ];
    const award = memo.amounts.comparables[1];
    memo.amounts.comparables = [
      { ...award, source_id: "S1", amount: 584016.7, basis: "" },
      { ...award, source_id: "S1", amount: 29750, basis: "art. 336a CO" },
      { ...award, source_id: "S2", amount: 15000, basis: "art. 49 al. 1 CO" },
      { ...award, source_id: "S2", amount: 5000, basis: "art. 337c CO" },
    ];
    expect(
      bodyComparables(memo).rows.map((row) => [row.source_id, row.amount]),
    ).toEqual([
      ["S1", 29750],
      ["S2", 15000],
    ]);
  });

  it("keeps one row per decision, the client's basis and duration first", () => {
    // rep1 (G1): all five rows were ACPR/604/2022 (24 days, economic loss,
    // defence costs, art. 434 CPP), beside awards for 120 and 150 days.
    const memo = normalizeMemo(comparablesFixture);
    const comparables = bodyComparables(memo);
    expect(comparables.rows.map((row) => [row.source_id, row.amount])).toEqual(
      comparablesFixture._expected,
    );
    expect(comparables.more).toBe(10 - 5);

    renderMemo(memo);
    const table = within(
      screen.getByRole("region", { name: "Chiffrage" }),
    ).getByRole("table", { name: "Décisions comparables" });
    expect(within(table).getAllByText("ACPR/604/2022")).toHaveLength(1);
    expect(table).not.toHaveTextContent(/29'409|8'100|1'931/);
  });

  it("says a comparable of another canton or under a former law is so", () => {
    // CPEN.2011.24, a Neuchâtel award of CHF 200 a day under the former
    // law, is no Geneva tariff (review of the G1 dossier, 12 December 2026).
    const labels = memoLabels("fr");
    const memo = v2Memo();
    const s2 = memo.case_law.find((d) => d.id === "S2")!;
    expect(
      comparableCaveats({ source_id: "S2", canton: "" }, memo, labels),
    ).toEqual(["ancien droit : art. 429 CPP, modifié le 1.1.2024"]);
    const neuchatel: ResearchMemo = {
      ...memo,
      case_law: memo.case_law.map((d) =>
        d.id === "S2" ? { ...s2, canton: "NE" } : d,
      ),
      amounts: {
        ...memo.amounts,
        comparables: memo.amounts.comparables.map((row) =>
          row.source_id === "S2" ? { ...row, canton: "NE" } : row,
        ),
      },
    };
    expect(
      comparableCaveats({ source_id: "S2", canton: "" }, neuchatel, labels),
    ).toEqual([
      "autre canton",
      "ancien droit : art. 429 CPP, modifié le 1.1.2024",
    ]);
    // A federal court is no other canton.
    expect(
      comparableCaveats({ source_id: "S1", canton: "" }, neuchatel, labels),
    ).toEqual([]);

    renderMemo(neuchatel);
    const table = within(
      screen.getByRole("region", { name: "Chiffrage" }),
    ).getByRole("table", { name: "Décisions comparables" });
    expect(table).toHaveTextContent(
      "\u2014 autre canton, ancien droit : art. 429 CPP, modifié le 1.1.2024",
    );
  });

  it("compares the article, paragraph and letter of a basis, not the act", () => {
    expect(basisParts("Art. 429 Abs. 1 lit. c StPO")).toEqual([
      "429",
      "1",
      "c",
    ]);
    expect(basisParts("art. 429 cpv. 1 lett. c CPP")).toEqual([
      "429",
      "1",
      "c",
    ]);
    expect(basisParts("art. 336c CO")).toEqual(["336c", "", ""]);
    expect(basisParts("tort moral")).toBeNull();
    const line = "art. 429 al. 1 let. c CPP";
    expect(basisMatch("Art. 429 Abs. 1 lit. c StPO", line)).toBe(0);
    expect(basisMatch("art. 429 CPP", line)).toBe(1);
    expect(basisMatch("", line)).toBe(1);
    expect(basisMatch("art. 429 al. 1 let. a CPP", line)).toBe(2);
    expect(basisMatch("art. 434 CPP", line)).toBe(2);
  });

  it("moves old comparables, whose kind is unknown, to the appendix", () => {
    const comparables = bodyComparables(researchMemoFixture);
    expect(comparables.rows).toEqual([]);
    expect(comparables.unclassified).toBeGreaterThan(0);

    renderMemo();
    const amounts = screen.getByRole("region", { name: "Chiffrage" });
    expect(
      within(amounts).queryByRole("table", { name: "Décisions comparables" }),
    ).toBeNull();
    expect(amounts).toHaveTextContent(/voir l'annexe/);
    // EUR amounts never show as comparables in the body.
    expect(amounts).not.toHaveTextContent(/EUR/);
    expect(
      screen.getByRole("region", { name: "C. Tableau complet des montants" }),
    ).toHaveTextContent(/EUR 5'000/);
  });
});

describe("Appendix", () => {
  it("shows the decisions the body cites as cards, the others in a table", () => {
    renderMemoOpen(v2Memo());
    const annex = screen.getByRole("region", { name: "A. Jurisprudence" });
    const s1 = document.getElementById("memo-ref-S1") as HTMLElement;
    expect(s1.tagName).toBe("ARTICLE");
    expect(s1).toHaveTextContent("recours partiellement admis");
    const others = within(annex).getByRole("table", {
      name: "Autres décisions consultées",
    });
    expect(others).toHaveTextContent("6B_3333/2019");
    expect(
      (document.getElementById("memo-ref-S3") as HTMLElement).tagName,
    ).toBe("TR");
  });

  it("lists the cited articles in full, then the others on one line", () => {
    renderMemoOpen(v2Memo());
    const statutes = screen.getByRole("region", { name: "B. Textes légaux" });
    expect(statutes).toHaveTextContent("Art. 396 al. 1 CPP");
    const uncited = within(statutes)
      .getByText("Autres dispositions trouvées, non citées")
      .closest("div") as HTMLElement;
    expect(uncited).toHaveTextContent(
      "Art. 431 al. 2 CPP — Mesures de contrainte illicites",
    );
    expect(
      (document.getElementById("memo-ref-L5") as HTMLElement).tagName,
    ).toBe("LI");
  });

  it("gives each article its number in the classified compilation", () => {
    const memo = v2Memo();
    renderMemoOpen({
      ...memo,
      legal_bases: memo.legal_bases.map((basis) =>
        basis.id === "L1" ? { ...basis, sr: "312.0" } : basis,
      ),
    });
    const l1 = document.getElementById("memo-ref-L1") as HTMLElement;
    expect(within(l1).getByRole("heading")).toHaveTextContent(
      "Art. 429 al. 1 let. c CPP · RS 312.0",
    );
  });

  it("links each article to its page", () => {
    renderMemoOpen(v2Memo());
    const l1 = document.getElementById("memo-ref-L1") as HTMLElement;
    expect(
      within(l1).getByRole("link", { name: "Ouvrir la page de l’article" }),
    ).toHaveAttribute("href", "/statute/CPP/429/?lang=fr");
  });

  it("quotes the cited letter and collapses the rest of the article", () => {
    renderMemoOpen(v2Memo());
    const l1 = document.getElementById("memo-ref-L1") as HTMLElement;
    expect(l1).toHaveTextContent(/c\. une réparation du tort moral/);
    const toggle = within(l1).getByRole("button", {
      name: "Texte complet de l'article",
    });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  it("fetches the article text when the memo lacks it", async () => {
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
        commentaries: [],
      },
    }));
    renderMemoOpen();
    const l4 = document.getElementById("memo-ref-L4") as HTMLElement;
    await user.click(
      within(l4).getByRole("button", { name: "Texte complet de l'article" }),
    );
    expect(
      await within(l4).findByText(/le prévenu a droit à une indemnité/),
    ).toBeVisible();
    expect(fetchCalls(fetch)).toEqual([
      "GET /api/project/statutes/CPP/431/?lang=fr",
    ]);
  });

  it("labels a Geneva article with its rsGE number and silgeneve", async () => {
    const user = userEvent.setup();
    const url = "https://silgeneve.ch/legis/data/rsg_e5_10.htm";
    const fetch = mockFetch(() => ({
      body: {
        sr: "E 5 10",
        act_abbr: "LPA",
        act_title: "Loi sur la procédure administrative",
        lang: "fr",
        article: "62",
        heading: "Délai de recours",
        text: "",
        url,
        version_date: "2025-06-01",
        canton: "GE",
        // Onlinekommentar.ch comments federal acts only.
        commentaries: [],
        paragraphs: [
          {
            number: "1",
            text: "Le délai de recours est de :",
            letters: [["a", "30 jours s'il s'agit d'une décision finale"]],
          },
        ],
      },
    }));
    renderMemoOpen({
      ...researchMemoFixture,
      legal_bases: researchMemoFixture.legal_bases.map((basis) =>
        basis.id === "L4"
          ? {
              ...basis,
              label: "Art. 62 al. 1 LPA/GE",
              sr: "E 5 10",
              act: "LPA",
              article: "62",
              paragraph: "1",
              heading: "Délai de recours",
              url,
              canton: "GE",
            }
          : basis,
      ),
    });
    const l4 = document.getElementById("memo-ref-L4") as HTMLElement;
    expect(within(l4).getByRole("heading")).toHaveTextContent(
      "Art. 62 al. 1 LPA/GE · rsGE E 5 10",
    );
    expect(within(l4).getByRole("link", { name: /SILGENEVE/ })).toHaveAttribute(
      "href",
      url,
    );
    // No « Décisions qui appliquent cet article » for Geneva yet.
    expect(
      within(l4).queryByRole("button", {
        name: "Décisions qui appliquent cet article",
      }),
    ).toBeNull();
    await user.click(
      within(l4).getByRole("button", { name: "Texte complet de l'article" }),
    );
    expect(
      await within(l4).findByText(/s'il s'agit d'une décision finale/),
    ).toBeVisible();
    // Asked for by its rsGE number: « LPA » alone would be a federal act.
    expect(fetchCalls(fetch)).toEqual([
      "GET /api/project/statutes/E%205%2010/62/?lang=fr",
    ]);
  });

  it("lists the decisions applying a cited article, asked once opened", async () => {
    const user = userEvent.setup();
    const base = "/api/project/statutes/CPP/429/";
    const fetch = mockFetch((url) =>
      url === `${base}cited-by/?lang=fr&page=1`
        ? { body: statuteCitedByFixture }
        : { status: 404, body: {} },
    );
    renderMemoOpen(v2Memo());
    const l1 = document.getElementById("memo-ref-L1") as HTMLElement;
    const toggle = within(l1).getByRole("button", {
      name: "Décisions qui appliquent cet article",
    });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    // A memo cites many articles: none is counted before it is opened.
    expect(fetch).not.toHaveBeenCalled();

    await user.click(toggle);
    const link = await within(l1).findByRole("link", {
      name: "CAPE 10 novembre 2026/725",
    });
    // Opens the decision at the citation.
    expect(link).toHaveAttribute(
      "href",
      "/decision/vd_tc/VD_TC_FIXTURE_429/?q=art.%20429%20al.%201%20let.%20c%20CPP",
    );
    const item = link.closest("li") as HTMLElement;
    expect(within(item).getByText("Partiellement admis")).toBeInTheDocument();
    expect(within(item).getByText("art. 429 al. 1 let. c CPP").tagName).toBe(
      "MARK",
    );
    // The first page gives the count: one request.
    expect(toggle).toHaveAccessibleName(
      `Décisions qui appliquent cet article (≤ ${formatNumber(12878)})`,
    );
    expect(
      within(l1).getByText(
        `Jusqu’à ${formatNumber(12878)} décisions citent art. 429 CPP`,
        { exact: false },
      ),
    ).toBeInTheDocument();
    expect(fetchCalls(fetch)).toEqual([`GET ${base}cited-by/?lang=fr&page=1`]);
  });

  it("keeps the search queries collapsed on screen, printed", async () => {
    const user = userEvent.setup();
    renderMemoOpen();
    const method = screen.getByRole("region", {
      name: "D. Méthode et vérification",
    });
    const [query] = within(method).getAllByText(
      /indemnité détention provisoire injustifiée/,
    );
    expect(query).not.toBeVisible();
    expect(query.closest(".print\\:hidden")).toBeNull();
    expect(query.closest(".print\\:block\\!")).not.toBeNull();
    await user.click(
      within(method).getByRole("button", { name: /Afficher les requêtes/ }),
    );
    expect(query).toBeVisible();
    expect(method).toHaveTextContent(/Requêtes non lancées \(plafond\)/);
    expect(method).toHaveTextContent(/questions 1, 2/);
  });

  it("explains the verification for lawyers", () => {
    renderMemoOpen();
    const method = screen.getByRole("region", {
      name: "D. Méthode et vérification",
    });
    expect(method).toHaveTextContent(
      "Références : 21 sur 21 renvoient à une source récupérée.",
    );
    expect(method).toHaveTextContent(
      "Extraits : 4 sur 5 retrouvés mot pour mot dans les décisions.",
    );
    expect(method).toHaveTextContent(
      /La pratique genevoise tend vers le bas de la fourchette/,
    );
  });

  it("lists practice after the courts, under a heading of its own", () => {
    const [federal] = researchMemoFixture.case_law;
    renderMemoOpen({
      ...researchMemoFixture,
      short_answer: `${researchMemoFixture.short_answer} Voir aussi [S9].`,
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
    });
    const annex = screen.getByRole("region", {
      name: "A. Jurisprudence et pratique",
    });
    const groups = within(annex)
      .getAllByRole("heading", { level: 3 })
      .map((heading) => heading.textContent);
    expect(groups.at(-1)).toMatch(/^Pratique administrative/);
  });

  it("credits the Court wherever ECHR text appears", () => {
    renderMemoOpen();
    const annex = screen.getByRole("region", { name: "A. Jurisprudence" });
    expect(within(annex).getAllByText(/© ECHR-CEDH/)).toHaveLength(1);
    expect(within(annex).getByRole("link", { name: /HUDOC/ })).toHaveAttribute(
      "href",
      "https://hudoc.echr.coe.int/",
    );
    const federal = document.getElementById("memo-ref-S1") as HTMLElement;
    expect(within(federal).queryByText(/ECHR-CEDH/)).toBeNull();
    const text = memoToText(researchMemoFixture, FIXTURE_QUESTION);
    expect(text.match(/© ECHR-CEDH/g)).toHaveLength(1);
  });
});

describe("Citations", () => {
  it("opens the collapsed appendix holding the cited decision, then scrolls", () => {
    const scrollIntoView = vi.spyOn(Element.prototype, "scrollIntoView");
    renderMemo();
    const annex = screen.getByRole("region", { name: /Jurisprudence/ });
    const toggle = within(annex).getByRole("button", {
      name: /^Tout afficher \(\d+\)$/,
    });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    const target = document.getElementById("memo-ref-S1") as HTMLElement;
    expect(target).not.toBeVisible();
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const [chip] = within(page).getAllByRole("button", {
      name: "6B_1234/2020 — Tribunal fédéral, 1er mars 2021",
    });
    fireEvent.click(chip);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(toggle).toHaveTextContent("Afficher moins");
    expect(target).toBeVisible();
    expect(target).toHaveFocus();
    expect(scrollIntoView).toHaveBeenCalled();
  });

  it("opens the method appendix from page 1's verification line", () => {
    renderMemo(v2Memo());
    const method = document.getElementById("memo-annex-method") as HTMLElement;
    const toggle = within(method).getByRole("button", { name: "Afficher" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(screen.getByRole("link", { name: "détails en annexe" }));
    expect(toggle).toHaveAttribute("aria-expanded", "true");
  });

  it("reads as the reference, not the marker", () => {
    renderMemo();
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const [chip] = within(page).getAllByRole("button", {
      name: "Art. 429 al. 1 CPP — Prétentions",
    });
    expect(chip).toHaveTextContent("Art. 429 al. 1 CPP");
    expect(chip).not.toHaveTextContent("L1");
  });

  it("shows only an icon where the sentence already names the reference", () => {
    // A sentence naming « art. 429 al. 2 CPP [L2] » gets the compact chip.
    renderMemo({
      ...v2Memo(),
      short_answer:
        "Selon l'art. 429 al. 2 CPP [L2], la prétention est chiffrée.",
    });
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const [chip] = within(page).getAllByRole("button", {
      name: "Art. 429 al. 2 CPP — Prétentions",
    });
    expect(chip.textContent).toBe("");
  });

  it("scrolls to and highlights the cited item when a chip is clicked", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const scrollIntoView = vi.spyOn(Element.prototype, "scrollIntoView");
    renderMemo();
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const [chip] = within(page).getAllByRole("button", {
      name: "6B_1234/2020 — Tribunal fédéral, 1er mars 2021",
    });
    fireEvent.click(chip);
    const target = document.getElementById("memo-ref-S1") as HTMLElement;
    expect(target).toHaveAttribute("data-highlighted", "true");
    expect(target).toHaveFocus();
    expect(scrollIntoView).toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(CITATION_HIGHLIGHT_MS + 50));
    expect(target).toHaveAttribute("data-highlighted", "false");
  });

  it("previews the cited article on hover, with its text and Fedlex", async () => {
    const user = userEvent.setup();
    renderMemo();
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const [chip] = within(page).getAllByRole("button", { name: /Art\. 429/ });
    await user.hover(chip);
    const card = await screen.findByRole("dialog", {
      name: "Art. 429 al. 1 CPP — Prétentions",
    });
    expect(card).toHaveTextContent(/il a droit à/);
    expect(within(card).getByRole("link", { name: /Fedlex/ })).toHaveAttribute(
      "href",
      "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
    );
    expect(card).not.toContainElement(document.activeElement as HTMLElement);
    await user.unhover(chip);
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("previews a decision on keyboard focus, in the memo's language", async () => {
    const user = userEvent.setup();
    renderMemo();
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const [chip] = within(page).getAllByRole("button", {
      name: "6B_1234/2020 — Tribunal fédéral, 1er mars 2021",
    });
    act(() => chip.focus());
    const card = await screen.findByRole("dialog", {
      name: "6B_1234/2020 — Tribunal fédéral, 1er mars 2021",
    });
    expect(card).toHaveTextContent(/CHF 200 par jour constituent la base/);
    await user.tab();
    const open = within(card).getByRole("link", { name: /Ouvrir au passage/ });
    expect(open).toHaveFocus();
    expect(open).toHaveAttribute(
      "href",
      expect.stringMatching(
        /^\/decision\/bundesgericht\/FIXTURE_CH_BGer_6B-1234-2020\/\?q=un%20montant/,
      ),
    );
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(chip).toHaveFocus();
  });

  it("offers a way back to the text after following a citation", async () => {
    const user = userEvent.setup();
    renderMemo();
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const [chip] = within(page).getAllByRole("button", {
      name: "6B_1234/2020 — Tribunal fédéral, 1er mars 2021",
    });
    await user.click(chip);
    await user.click(screen.getByRole("button", { name: "Retour au texte" }));
    expect(chip).toHaveFocus();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("renders a citation the memo does not contain as an inert marker", () => {
    renderMemo({
      ...researchMemoFixture,
      assessment: null,
      short_answer: "Voir [S9].",
    });
    const page = screen.getByRole("region", { name: "L'essentiel" });
    expect(within(page).getByText("S9")).toHaveClass("line-through");
  });

  it("renders no link for javascript: or data: URLs", () => {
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
  });
});

describe("memoToText", () => {
  it("follows the page's order, with references in place of markers", () => {
    const text = memoToText(v2Memo(), FIXTURE_QUESTION, {
      sourceLabels: SOURCE_LABELS,
      createdAt: "2026-11-30T10:00:00Z",
    });
    const labels = memoLabels("fr");
    const headings = [
      ...v2Sections(labels),
      labels.sections.annex,
      "A. Jurisprudence",
      "B. Textes légaux",
      "C. Tableau complet des montants",
      "D. Méthode et vérification",
      labels.sections.followUp,
    ].map((heading) => text.indexOf(`\n${heading.toUpperCase()}\n`));
    expect(headings.every((position) => position >= 0)).toBe(true);
    expect([...headings].sort((a, b) => a - b)).toEqual(headings);

    expect(text).toContain(
      "Canton du for : Genève · Recherche du 30 novembre 2026 · Droit en vigueur au 1er janvier 2024",
    );
    expect(text).toContain("détention (Art. 429 al. 1 let. c CPP).");
    expect(text).not.toMatch(/\[[LS]\d+\]|\bI\d\b|vd_tc|\*\*/);
    expect(text).not.toMatch(/\s{2}\(/);
    expect(text).toContain("(voir la question 1)");
    expect(text).toContain("1. Allouer à la prévenue CHF 27'400");
    expect(text).not.toMatch(/1\. 1\./);
  });

  it("copies an old memo in the same order", () => {
    const text = memoToText(researchMemoFixture, FIXTURE_QUESTION);
    expect(text.indexOf("L'ESSENTIEL")).toBeLessThan(text.indexOf("ANALYSE"));
    expect(text.indexOf("PROJET D'ACTE")).toBeLessThan(text.indexOf("ANNEXES"));
    expect(text).toContain(
      "2. Tort moral : CHF 200 par jour, subsidiairement CHF 100 par jour (6B_1234/2020; AARP/567/2021)",
    );
  });
});

/** A calculation whose figure the engine did not confirm. */
const UNCONFIRMED = {
  text: "137 jours × CHF 200 = CHF 27'400",
  days: 137,
  rate: { amount: 200, currency: "CHF", unit: "per_day" },
  low: 13700,
  high: 27400,
  currency: "CHF",
};

describe("Nothing left out of the page, the print or the copy", () => {
  it("shows the pleading outline beside the conclusions", () => {
    renderMemo(v2Memo());
    const section = screen.getByRole("region", { name: "Projet d'acte" });
    expect(section).toHaveTextContent(
      /Projet de conclusions.*Allouer à la prévenue.*Plan de plaidoirie.*Rappeler l'acquittement/,
    );
    expect(memoToText(v2Memo(), FIXTURE_QUESTION)).toMatch(
      /PROJET D'ACTE\n\nProjet de conclusions\n1\. Allouer[^\n]*\n2\. [^\n]*\n\nPlan de plaidoirie\n- Rappeler l'acquittement et la durée de la détention \(Art\. 429/,
    );
  });

  it("heads conclusions alone « Projet de conclusions »", () => {
    const memo = v2Memo();
    renderMemo({
      ...memo,
      court_preparation: { ...memo.court_preparation, pleading_outline: [] },
    });
    const section = screen.getByRole("region", {
      name: "Projet de conclusions",
    });
    expect(section).not.toHaveTextContent(/Plan de plaidoirie/);
  });

  it("keeps every point of a decision, its rule even when it quotes the main passage", () => {
    const [s1] = v2Memo().case_law;
    expect(otherPoints(s1).map((point) => [point.rule, point.quote])).toEqual([
      ["CHF 200 par jour pour une courte détention.", ""],
      [
        "Le taux diminue pour une longue détention.",
        "le montant journalier peut être réduit",
      ],
    ]);
    renderMemo(v2Memo());
    const card = document.getElementById("memo-ref-S1") as HTMLElement;
    expect(card).toHaveTextContent(
      "CHF 200 par jour pour une courte détention. (consid. 2.1)",
    );
    // The main passage is quoted once.
    expect(
      within(card).getAllByText(/un montant de 200 francs par jour/),
    ).toHaveLength(1);
    expect(memoToText(v2Memo(), FIXTURE_QUESTION)).toContain(
      [
        "Autres passages",
        "- CHF 200 par jour pour une courte détention. (consid. 2.1)",
        "- Le taux diminue pour une longue détention. (consid. 2.3)",
        "  « le montant journalier peut être réduit » — Extrait non vérifié",
      ].join("\n"),
    );
  });

  it.each([
    ["without determined", {}],
    ["whose determined is text", { determined: "true" }],
  ])("shows no figure for a calculation %s", (_name, extra) => {
    const memo = normalizeMemo({
      language: "fr",
      short_answer: "Réponse.",
      amounts: { calculation: { ...UNCONFIRMED, ...extra } },
    });
    renderMemo(memo);
    const page = screen.getByRole("region", { name: "L'essentiel" });
    expect(page).toHaveTextContent(/Montant\s*Montant non déterminé/);
    expect(page).not.toHaveTextContent(/27.400|13.700/);
    expect(memoToText(memo, FIXTURE_QUESTION)).not.toMatch(/27.400|13.700/);
  });

  it("prints the whole article and copies it", () => {
    renderMemo(v2Memo());
    const l1 = document.getElementById("memo-ref-L1") as HTMLElement;
    const whole = within(l1).getByText(/b\. une indemnité pour le dommage/);
    expect(whole).not.toBeVisible();
    expect(whole.closest(".print\\:hidden")).toBeNull();
    expect(memoToText(v2Memo(), FIXTURE_QUESTION)).toMatch(
      /Texte complet de l'article\n1 Si le prévenu est acquitté[^\n]*\na\. une indemnité/,
    );
  });

  it("prints and copies the searches, semantic and dropped ones included", () => {
    renderMemo(v2Memo());
    const method = screen.getByRole("region", {
      name: "D. Méthode et vérification",
    });
    for (const heading of [
      "Requêtes (1)",
      "Recherches sémantiques (1)",
      "Requêtes non lancées (plafond) (1)",
    ]) {
      const label = within(method).getByText(heading);
      expect(label.closest(".print\\:hidden")).toBeNull();
    }
    const text = memoToText(v2Memo(), FIXTURE_QUESTION);
    expect(text).toContain(
      "Requêtes (1)\n- FR · Règle · indemnité détention provisoire injustifiée tort moral · question 1",
    );
    expect(text).toContain(
      "Recherches sémantiques (1)\n- FR · Sémantique · Indemnité pour 137 jours de détention provisoire après un acquittement",
    );
    expect(text).toContain(
      "Requêtes non lancées (plafond) (1)\n- DE · For · Genugtuung Untersuchungshaft Tagessatz · question 1",
    );
  });

  it("labels the searches run after the reading", () => {
    const memo = normalizeMemo({
      ...v2Fixture,
      search_trace: {
        ...v2Fixture.search_trace,
        queries: [
          ...v2Fixture.search_trace.queries,
          {
            language: "fr",
            query: "429 CPP activité lucrative salaire hypothétique",
            kind: "after_reading",
            issues: ["I1"],
          },
        ],
      },
    });
    expect(memo.search_trace.queries.at(-1)?.kind).toBe("after_reading");
    expect(memoToText(memo, FIXTURE_QUESTION)).toContain(
      "- FR · Après lecture · 429 CPP activité lucrative salaire hypothétique · question 1",
    );
  });

  it("keeps outcome, facts, stance and former law in the other decisions' table", () => {
    renderMemo(v2Memo());
    const row = document.getElementById("memo-ref-S3") as HTMLElement;
    expect(row).toHaveTextContent("recours rejeté");
    expect(row).toHaveTextContent(
      "Faits : Dix jours de détention, procédure classée.",
    );
    expect(row).toHaveTextContent(
      "défavorable · ancien droit : art. 429 CPP, modifié le 1.1.2024",
    );
    // The holding is whole (three lines on screen, all of it on paper).
    expect(row).toHaveTextContent("dans la presse locale.");
    const text = memoToText(v2Memo(), FIXTURE_QUESTION);
    expect(text).toContain(
      "telles qu'une large diffusion de l'arrestation dans la presse locale.",
    );
    expect(text).toContain(
      "Appréciation : défavorable · ancien droit : art. 429 CPP, modifié le 1.1.2024",
    );
  });

  it("keeps the articles found but not cited in appendix B", () => {
    const memo = v2Memo();
    const uncited = memo.legal_bases.filter((basis) => basis.id === "L5");
    expect(
      presentAnnexes({ ...memo, legal_bases: uncited }).map((a) => a.key),
    ).toContain("statutes");
    expect(memoToText(memo, FIXTURE_QUESTION)).toContain(
      "Autres dispositions trouvées, non citées\n- Art. 431 al. 2 CPP — Mesures de contrainte illicites — Non cité dans le mémo.",
    );
  });

  it("counts each figure an older memo marked unverified once", () => {
    const labels = memoLabels("fr");
    const amount = labels.unverifiedMarkers.amount;
    const duration = labels.unverifiedMarkers.duration;
    const line = verificationLine({
      ...v2Memo(),
      short_answer: `Perte de gain CHF 11'200 ${amount} ; en sus CHF 0–33'600 ${amount}.`,
      risks: [
        `CHF 5'600 × deux = CHF 11'200 [S1] ${amount}.`,
        `Plafond CHF 33'600 ${amount}, puis CHF 0–33'600 ${amount}.`,
        `Deux à trois jours ${duration} ; deux à trois jours ${duration}.`,
      ],
      verification: { ...CLEAN, removed: null, unverified: null },
    });
    expect(line.parts).toContain("À vérifier : 3 montants, 1 durée");
  });

  it("writes an object in a list as its values, never « [object Object] »", () => {
    const memo = normalizeMemo({
      language: "fr",
      short_answer: "Réponse.",
      risks: [{ text: "Risque A", note: "grave" }, "Risque B", 3, null, true],
      gaps: [["x", "y"]],
    });
    expect(memo.risks).toEqual(["Risque A — grave", "Risque B", "3"]);
    expect(memo.gaps).toEqual(["x, y"]);
    renderMemo(memo);
    expect(document.body.textContent).not.toContain("[object Object]");
    expect(memoToText(memo, "Q")).not.toContain("[object Object]");
  });

  it("keeps a table a table once stacked, and does not announce the checklist count", () => {
    renderMemo(v2Memo());
    const table = screen.getByRole("table", { name: "Chiffrage" });
    const [cell] = within(table).getAllByRole("cell");
    // The column name, shown once stacked, when the header row is hidden.
    expect(cell.firstElementChild).toHaveTextContent("Poste");
    expect(cell.firstElementChild).toHaveClass("hidden", "stack:inline");
    const evidence = screen.getByRole("region", {
      name: "Faits : établi et à démontrer",
    });
    const counter = within(evidence).getByText(/^0\/\d+$/);
    expect(counter).toHaveAttribute("aria-hidden", "true");
    expect(counter).not.toHaveAttribute("aria-live");
  });

  it("marks a step that forfeits a right even without a deadline", () => {
    const memo = v2Memo();
    const text = memoToText(
      { ...memo, next_steps: [{ ...memo.next_steps[0], deadline: "" }] },
      FIXTURE_QUESTION,
    );
    expect(text).toMatch(
      /- Chiffrer et documenter les prétentions[^\n]* — droit pouvant être perdu si le délai est manqué/,
    );
  });

  it("resolves the markers of a scenario's range", () => {
    const memo = v2Memo();
    const withRange: ResearchMemo = {
      ...memo,
      assessment: memo.assessment && {
        ...memo.assessment,
        scenarios: [
          {
            id: "A",
            condition: "Acquittement",
            outcome: "Indemnité",
            rating: "" as const,
            amount_range: "CHF 13'700 – 27'400 [S1]",
            citations: [],
          },
        ],
      },
    };
    renderMemo(withRange);
    // Page 1's tables show no sources; the copy keeps them.
    const scenarios = screen.getByRole("table", { name: "Scénarios" });
    expect(scenarios).not.toHaveTextContent("[S1]");
    expect(scenarios).not.toHaveTextContent("6B_1111/2022");
    expect(scenarios).toHaveTextContent("CHF 13'700 – 27'400");
    expect(memoToText(withRange, FIXTURE_QUESTION)).toContain(
      "(CHF 13'700 – 27'400 (6B_1111/2022))",
    );
  });

  it("shows a calculation on one line in the quantum", () => {
    const memo = normalizeMemo({
      language: "fr",
      short_answer: "Réponse.",
      amounts: {
        calculation: {
          ...UNCONFIRMED,
          low_rate: { amount: 100, currency: "CHF", unit: "per_day" },
          determined: true,
          citations: ["S1"],
        },
      },
    });
    const [row, ...rest] = quantumRows(memo, memoLabels("fr"));
    expect(rest).toEqual([]);
    expect(row).toMatchObject({
      label: "Montant",
      calculation: "137 jours × CHF 100 – 200 par jour",
      low: 13700,
      high: 27400,
    });
    renderMemo(memo);
    expect(screen.getByRole("region", { name: "Chiffrage" })).toHaveTextContent(
      /Montant.*137 jours × CHF 100 – 200 par jour/,
    );
  });

  it("gives a chip whose label may be cut its whole label as a tooltip", () => {
    renderMemo(v2Memo());
    const label = document.querySelector("[data-citation='S1'] span[title]");
    expect(label).toHaveAttribute("title", "6B_1111/2022");
  });

  it("lists the method appendix for searches alone, as the Word file does", () => {
    const similar = normalizeMemo({
      search_trace: {
        similar: [{ language: "fr", query: "q", kind: "similar" }],
      },
    });
    expect(presentAnnexes(similar).map((a) => a.key)).toEqual(["method"]);
    const dropped = normalizeMemo({
      search_trace: { dropped: [{ language: "fr", query: "q" }] },
    });
    expect(presentAnnexes(dropped).map((a) => a.key)).toEqual(["method"]);
  });
});
