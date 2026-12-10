import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { normalizeMemo, type ResearchMemo } from "@/api/research";
import { MemoView } from "@/components/research/memo-view";
import { __setAppContextForTests } from "@/lib/context";
import {
  closestIssue,
  essentialTodo,
  isProcedureIssue,
  issueArguments,
  issueProvisions,
  memoToText,
  presentSections,
  shortDeadline,
  todoRows,
  toCompleteSection,
} from "@/lib/research-memo";
import { TestProviders } from "@/test/research-test-utils";

/*
 * The rules the page shares with the note (docs/legal-research.md, « The
 * note and the full dossier »), on a small hand-written memo. TEST FIXTURE:
 * the decisions are fictitious.
 */

const QUESTION = "Indemnité pour une détention provisoire suivie d'un acquittement";

const article = (
  id: string,
  label: string,
  article: string,
  paragraph: string,
  text: string,
) => ({
  id,
  label,
  act: "CPP",
  article,
  paragraph,
  letter: "",
  heading: "",
  text,
  url: `https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_${article}`,
  relevance: "",
});

const decision = (id: string, citation: string, holding: string) => ({
  id,
  source: "bundesgericht",
  record_key: `FIXTURE_${id}`,
  court: "Tribunal fédéral",
  level: "federal",
  citation,
  decision_date: "2021-03-01",
  holding,
});

/** Three issues — the third restates the procedure — and five next steps. */
const RAW = {
  language: "fr",
  title: "Indemnité pour détention",
  short_answer: "L'acquittement ouvre le droit à une indemnité [L1].",
  issues: [
    {
      id: "I1",
      question: "Droit à l'indemnité",
      analysis: "L'acquittement ouvre le droit [L1] ; le taux baisse [S1].",
      conclusion: "Indemnité due [L1].",
      confidence: "high",
      citations: ["L1", "S1"],
    },
    {
      id: "I2",
      question: "Montant",
      analysis: "CHF 200 par jour [S1], moins à Genève [S2].",
      conclusion: "CHF 100 à 200 par jour [S2].",
      confidence: "medium",
      citations: ["S1", "S2"],
    },
    {
      id: "I3",
      question: "Délais",
      analysis: "Le recours se forme dans les dix jours [L4].",
      conclusion: "Recourir dans les dix jours [L4].",
      confidence: "high",
      citations: ["L4"],
    },
  ],
  legal_bases: [
    article(
      "L1",
      "Art. 429 al. 1 CPP",
      "429",
      "1",
      "1 Le prévenu acquitté a droit à une indemnité.",
    ),
    article(
      "L2",
      "Art. 429 al. 2 CPP",
      "429",
      "2",
      "2 L'autorité pénale examine d'office les prétentions du prévenu.",
    ),
    article(
      "L4",
      "Art. 396 al. 1 CPP",
      "396",
      "1",
      "1 Le recours est adressé dans le délai de dix jours.",
    ),
  ],
  case_law: [
    decision("S1", "6B_1/2020", "CHF 200 par jour, moins pour une longue détention."),
    decision("S2", "6B_2/2021", "CHF 100 par jour à Genève."),
  ],
  arguments: {
    for: [
      { text: "Acquittement complet.", citations: ["L1"] },
      { text: "Pratique genevoise constante [S2].", citations: [] },
      { text: "Prétentions chiffrées à temps.", citations: ["L2"] },
    ],
    against: [
      // S1 is shared with I1 and I2 alike: the first one takes it.
      { text: "Taux réduit pour une longue détention.", citations: ["S1"] },
      { text: "Le Ministère public contestera la durée.", citations: [] },
    ],
  },
  risks: [
    "Prétention perdue si elle n'est pas chiffrée à temps [L2].",
    "Taux réduit à Genève [S2].",
    "Frais mis à la charge de la cliente.",
    // The same words as an argument against under I1: listed once.
    "Taux réduit pour une longue détention [S1].",
  ],
  procedure: [
    {
      step: "1. Recourir contre l'ordonnance",
      details: "Motiver le recours par écrit.",
      deadline: "dans le délai de dix jours dès la notification [L4]",
      deadline_short: "10 jours",
      trigger: "notification de l'ordonnance",
      authority: "Chambre pénale de recours",
      citations: ["L4"],
    },
  ],
  next_steps: [
    {
      action: "Réunir les pièces",
      deadline: "",
      trigger: "",
      authority: "",
      forfeiture: false,
      citations: [],
    },
    {
      action: "Demander le dossier",
      deadline: "sans délai",
      trigger: "",
      authority: "Ministère public",
      forfeiture: false,
      citations: [],
    },
    {
      action: "Recourir contre l'ordonnance",
      deadline: "10 jours",
      trigger: "",
      authority: "",
      forfeiture: false,
      citations: ["L4"],
    },
    {
      action: "Chiffrer les prétentions",
      deadline: "dans le délai fixé par le Ministère public [L2]",
      deadline_short: "délai fixé par l'autorité",
      trigger: "invitation du Ministère public",
      authority: "Ministère public",
      forfeiture: true,
      citations: ["L2"],
    },
    {
      action: "Informer la cliente",
      deadline: "avant l'audience",
      trigger: "convocation",
      authority: "Tribunal de police",
      forfeiture: false,
      citations: [],
    },
  ],
  facts: {
    summary: "",
    assumptions: ["La détention n'a pas été imputée sur une peine."],
    missing_facts: ["Les dates exactes ?", "Les revenus ?"],
  },
  court_preparation: { evidence: ["Ordres de détention"] },
  to_complete: [
    {
      theme: "Détention",
      questions: ["Les dates exactes ?"],
      documents: ["Ordres de détention"],
    },
    { theme: "Revenus", questions: ["Les revenus ?"], documents: [] },
    { theme: "Vide", questions: [], documents: [] },
  ],
};

const noteMemo = (changes: Record<string, unknown> = {}): ResearchMemo =>
  normalizeMemo({ ...RAW, ...changes });

function renderMemo(memo: ResearchMemo) {
  return render(
    <TestProviders>
      <MemoView memo={memo} question={QUESTION} />
    </TestProviders>,
  );
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
    search: { sources: [] },
  });
});

describe("normalizing the note's optional fields", () => {
  it("defaults deadline_short and to_complete, and drops empty themes", () => {
    const bare = normalizeMemo({
      procedure: [{ step: "Recourir", deadline: "10 jours" }],
      next_steps: [{ action: "Recourir", deadline: "10 jours" }],
    });
    expect(bare.procedure[0].deadline_short).toBe("");
    expect(bare.next_steps[0].deadline_short).toBe("");
    expect(bare.to_complete).toEqual([]);
    expect(
      normalizeMemo({ to_complete: "x" }).to_complete,
    ).toEqual([]);
    expect(noteMemo().to_complete.map((entry) => entry.theme)).toEqual([
      "Détention",
      "Revenus",
    ]);
  });
});

describe("arguments and risks under their issue", () => {
  it("picks the issue sharing the most sources, the first on a tie", () => {
    const issues = [new Set(["L1", "S1"]), new Set(["S1", "S2"])];
    expect(closestIssue(["S1"], issues)).toBe(0);
    expect(closestIssue(["S2", "S1"], issues)).toBe(1);
    // A source repeated counts once.
    expect(closestIssue(["S1", "S1", "S2"], issues)).toBe(1);
    expect(closestIssue(["L9"], issues)).toBeNull();
    expect(closestIssue([], issues)).toBeNull();
  });

  it("puts each under its issue, the rest where it was", () => {
    const args = issueArguments(noteMemo());
    const texts = (items: Array<{ text: string }>) =>
      items.map((item) => item.text);
    expect(args.issues.map((issue) => texts(issue.for))).toEqual([
      ["Acquittement complet."],
      ["Pratique genevoise constante [S2]."],
      [],
    ]);
    // « Contre »: the arguments against, then the risks, without repeats;
    // the first risk stays on page 1.
    expect(args.issues.map((issue) => texts(issue.against))).toEqual([
      ["Taux réduit pour une longue détention."],
      ["Taux réduit à Genève [S2]."],
      [],
    ]);
    expect(texts(args.for)).toEqual(["Prétentions chiffrées à temps."]);
    expect(texts(args.risks)).toEqual([
      "Frais mis à la charge de la cliente.",
      "Le Ministère public contestera la durée.",
    ]);
  });

  it("leaves « Risques et arguments adverses » out when nothing remains", () => {
    const memo = noteMemo({
      risks: RAW.risks.slice(0, 2),
      arguments: { ...RAW.arguments, against: RAW.arguments.against.slice(0, 1) },
    });
    expect(issueArguments(memo).risks).toEqual([]);
    expect(presentSections(memo, QUESTION)).not.toContain("risks");
  });

  it("shows « Pour » and « Contre » after the issue's conclusion", () => {
    renderMemo(noteMemo());
    const analysis = screen.getByRole("region", { name: "Analyse" });
    const [first] = within(analysis).getAllByRole("article");
    expect(first).toHaveTextContent(
      /Indemnité due.*Pour.*Acquittement complet\..*Contre.*Taux réduit pour une longue détention\./,
    );
    expect(within(first).getAllByText(/Taux réduit/)).toHaveLength(1);
    // The argument for that goes under no issue follows the issues.
    expect(analysis).toHaveTextContent(
      /Arguments en faveur.*Prétentions chiffrées à temps\./,
    );
    expect(
      screen.getByRole("region", { name: "Risques et arguments adverses" }),
    ).toHaveTextContent(
      /Frais mis à la charge de la cliente\..*Le Ministère public contestera la durée\./,
    );
  });

  it("lists the statutes an issue cites, decisions apart", () => {
    const memo = noteMemo();
    expect(
      memo.issues.map((issue) =>
        issueProvisions(memo, issue).map((basis) => basis.id),
      ),
    ).toEqual([["L1"], [], ["L4"]]);
  });
});

describe("the procedure issue", () => {
  it("is an issue whose sources the procedure or the next steps all cite", () => {
    const memo = noteMemo();
    expect(memo.issues.map((issue) => isProcedureIssue(memo, issue))).toEqual(
      [false, false, true],
    );
    // A next step citing it is enough.
    const fromSteps = noteMemo({ procedure: [] });
    expect(isProcedureIssue(fromSteps, fromSteps.issues[2])).toBe(true);
    // An issue without sources is not one.
    const bare = noteMemo();
    expect(
      isProcedureIssue(bare, {
        ...bare.issues[2],
        analysis: "Sans source.",
        conclusion: "",
        citations: [],
      }),
    ).toBe(false);
  });

  it("shows its conclusion, collapses its analysis and points to the procedure", async () => {
    const user = userEvent.setup();
    renderMemo(noteMemo());
    const analysis = screen.getByRole("region", { name: "Analyse" });
    const issue = within(analysis).getAllByRole("article")[2];
    expect(issue).toHaveTextContent(
      /Délais.*Conclusion.*Recourir dans les dix jours.*Délais et voies de droit : voir « Procédure et délais »\./,
    );
    const text = within(issue).getByText(/Le recours se forme/);
    expect(text).not.toBeVisible();
    // Printed in full.
    expect(text.closest(".print\\:block\\!")).not.toBeNull();
    const toggle = within(issue).getByRole("button", { name: "Analyse" });
    await user.click(toggle);
    expect(text).toBeVisible();

    await user.click(
      within(issue).getByRole("link", { name: "Procédure et délais" }),
    );
    expect(
      screen.getByRole("region", { name: "Procédure et délais" }),
    ).toHaveFocus();
  });
});

describe("page 1 and « Procédure et délais »", () => {
  it("lists three to-dos, forfeiture first, and leaves the rest to the procedure", () => {
    const memo = noteMemo();
    expect(todoRows(memo).map((row) => row.action)).toEqual([
      "Chiffrer les prétentions",
      "Réunir les pièces",
      "Demander le dossier",
      "Recourir contre l'ordonnance",
      "Informer la cliente",
    ]);
    const todo = essentialTodo(memo);
    expect(todo.rows.map((row) => row.action)).toEqual([
      "Chiffrer les prétentions",
      "Réunir les pièces",
      "Demander le dossier",
    ]);
    // The appeal is the procedure step « 1. Recourir contre l'ordonnance ».
    expect(todo.otherActions.map((row) => row.action)).toEqual([
      "Informer la cliente",
    ]);
    expect(todo.pointToProcedure).toBe(true);
  });

  it("points to the procedure only when there is more to read there", () => {
    const short = noteMemo({
      procedure: [],
      next_steps: RAW.next_steps.slice(0, 3),
    });
    expect(essentialTodo(short)).toMatchObject({
      otherActions: [],
      pointToProcedure: false,
    });
    expect(presentSections(short, QUESTION)).not.toContain("procedure");
    // Next steps alone, more than three: the others make the section.
    const steps = noteMemo({ procedure: [] });
    expect(essentialTodo(steps).otherActions).toHaveLength(2);
    expect(presentSections(steps, QUESTION)).toContain("procedure");
  });

  it("shows the short deadline on page 1, the rest one click away", () => {
    renderMemo(noteMemo());
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const table = within(page).getByRole("table", { name: "À faire" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(within(rows[0]).getByText("délai fixé par l'autorité").closest(
      "strong",
    )).not.toBeNull();
    expect(rows[0]).toHaveTextContent(/droit perdu si le délai est manqué/);
    const details = within(rows[0]).getByRole("button", {
      name: "Délai · Point de départ · Autorité",
    });
    expect(details).toHaveAttribute("aria-expanded", "false");
    expect(within(rows[0]).getByText(/dans le délai fixé par le Ministère public/))
      .not.toBeVisible();
    // Without a short form, the deadline itself.
    expect(rows[2]).toHaveTextContent(/Demander le dossier.*sans délai/);
    expect(
      within(rows[2]).getByRole("button", { name: "Autorité" }),
    ).toBeInTheDocument();
    expect(page).toHaveTextContent(
      "Tous les délais, autorités et points de départ : voir « Procédure et délais ».",
    );
    expect(
      within(page).getByRole("link", { name: "Procédure et délais" }),
    ).toHaveAttribute("href", "#memo-procedure");
  });

  it("gives each step its short deadline in bold, then the deadline in full", () => {
    renderMemo(noteMemo());
    const section = screen.getByRole("region", { name: "Procédure et délais" });
    const steps = within(section).getByRole("table", {
      name: "Procédure et délais",
    });
    const [row] = within(steps).getAllByRole("row").slice(1);
    expect(within(row).getByText("10 jours").closest("strong")).not.toBeNull();
    expect(row).toHaveTextContent(
      /10 jours.*dans le délai de dix jours dès la notification/,
    );
    const others = within(section).getByRole("table", {
      name: "Autres actions",
    });
    expect(
      within(section).getByRole("heading", { name: "Autres actions" }),
    ).toBeInTheDocument();
    const otherRows = within(others).getAllByRole("row").slice(1);
    expect(otherRows).toHaveLength(1);
    expect(otherRows[0]).toHaveTextContent(
      /Informer la cliente.*avant l'audience.*convocation.*Tribunal de police/,
    );
  });

  it("falls back to the deadline when there is no short form", () => {
    expect(shortDeadline({ deadline: "10 jours", deadline_short: "" })).toBe(
      "10 jours",
    );
    expect(
      shortDeadline({ deadline: "dans les dix jours", deadline_short: "10 jours" }),
    ).toBe("10 jours");
  });
});

describe("« À compléter »", () => {
  it("lists what to obtain by theme, the documents to tick", () => {
    renderMemo(noteMemo());
    const section = screen.getByRole("region", { name: "À compléter" });
    expect(
      within(section)
        .getAllByRole("heading", { level: 3 })
        .map((heading) => heading.textContent),
    ).toEqual(["Détention", "Revenus"]);
    expect(section).toHaveTextContent(
      /Détention.*Les dates exactes \?.*Pièces.*Ordres de détention.*Revenus.*Les revenus \?.*Hypothèses retenues/,
    );
    expect(section).not.toHaveTextContent(/Questions au client/);
    expect(
      within(section).getByRole("checkbox", { name: "Ordres de détention" }),
    ).toBeInTheDocument();
  });

  it("falls back to the client questions and the documents to gather", () => {
    const memo = noteMemo({ to_complete: [] });
    expect(toCompleteSection(memo, QUESTION).entries).toEqual([
      {
        theme: "",
        questions: ["Les dates exactes ?", "Les revenus ?"],
        documents: ["Ordres de détention"],
      },
    ]);
    renderMemo(memo);
    const section = screen.getByRole("region", { name: "À compléter" });
    expect(section).toHaveTextContent(
      /Questions au client.*Les dates exactes \?.*Les revenus \?.*Pièces.*Ordres de détention/,
    );
  });
});

describe("the copied text", () => {
  it("follows the note's order and leaves nothing out", () => {
    const text = memoToText(noteMemo(), QUESTION);
    const headings = [
      "L'ESSENTIEL",
      "ANALYSE",
      "RISQUES ET ARGUMENTS ADVERSES",
      "PROCÉDURE ET DÉLAIS",
      "À COMPLÉTER",
    ].map((heading) => text.indexOf(`\n${heading}\n`));
    expect(headings.every((position) => position >= 0)).toBe(true);
    expect([...headings].sort((a, b) => a - b)).toEqual(headings);

    // Page 1: the short deadline, then the full one, trigger and authority.
    expect(text).toContain(
      "- Chiffrer les prétentions (Art. 429 al. 2 CPP) — Délai : délai fixé par l'autorité — dans le délai fixé par le Ministère public (Art. 429 al. 2 CPP) (droit perdu si le délai est manqué) — Point de départ : invitation du Ministère public — Autorité : Ministère public",
    );
    expect(text).toContain(
      "Tous les délais, autorités et points de départ : voir « Procédure et délais ».",
    );
    // An issue: analysis, provisions, conclusion, « Pour », « Contre ».
    expect(text).toContain(
      [
        "1. Droit à l'indemnité",
        "L'acquittement ouvre le droit (Art. 429 al. 1 CPP) ; le taux baisse (6B_1/2020).",
        "Textes cités : Art. 429 al. 1 CPP",
        "Conclusion : Indemnité due (Art. 429 al. 1 CPP).",
        "Degré de confiance : élevé",
        "Pour\n- Acquittement complet. (Art. 429 al. 1 CPP)",
        "Contre\n- Taux réduit pour une longue détention. (6B_1/2020)",
      ].join("\n\n"),
    );
    // The procedure issue: its conclusion first, its analysis in full.
    expect(text).toContain(
      [
        "3. Délais",
        "Conclusion : Recourir dans les dix jours (Art. 396 al. 1 CPP).",
        "Délais et voies de droit : voir « Procédure et délais ».",
        "Le recours se forme dans les dix jours (Art. 396 al. 1 CPP).",
        "Textes cités : Art. 396 al. 1 CPP",
      ].join("\n\n"),
    );
    expect(text).toContain(
      "Délai : 10 jours — dans le délai de dix jours dès la notification (Art. 396 al. 1 CPP)",
    );
    expect(text).toContain(
      "Autres actions\n- Informer la cliente — Délai : avant l'audience — Point de départ : convocation — Autorité : Tribunal de police",
    );
    expect(text).toContain(
      "Détention\n- Les dates exactes ?\n\nPièces\n- Ordres de détention",
    );
    expect(text).toContain("Revenus\n- Les revenus ?");
  });

  it("copies an older memo's questions and documents under their labels", () => {
    const text = memoToText(noteMemo({ to_complete: [] }), QUESTION);
    expect(text).toContain(
      "À COMPLÉTER\n\nQuestions au client\n- Les dates exactes ?\n- Les revenus ?\n\nPièces\n- Ordres de détention",
    );
  });
});
