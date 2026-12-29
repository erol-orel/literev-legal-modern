import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { normalizeMemo, type ResearchMemo } from "@/api/research";
import { MemoView } from "@/components/research/memo-view";
import { __setAppContextForTests } from "@/lib/context";
import {
  citationIsRedundant,
  closestIssue,
  coveredByStep,
  essentialTodo,
  hasProcedureSection,
  issueArguments,
  issueProvisions,
  memoToText,
  presentSections,
  shortDeadline,
  toCompleteSection,
  todoRows,
  verificationWarnings,
} from "@/lib/research-memo";
import { TestProviders } from "@/test/research-test-utils";

/*
 * The rules the page shares with the note (docs/legal-research.md, « The
 * note and the full dossier »), on a small hand-written memo. TEST FIXTURE:
 * the decisions are fictitious.
 */

const QUESTION =
  "Indemnité pour une détention provisoire suivie d'un acquittement";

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

/** Three issues — the third on the procedure — and five next steps. */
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
      analysis:
        "Le recours se forme dans les dix jours [L4] dès la notification [S3].",
      conclusion: "Recourir dans les dix jours [L4].",
      confidence: "high",
      citations: ["L4", "S3"],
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
    decision(
      "S1",
      "6B_1/2020",
      "CHF 200 par jour, moins pour une longue détention.",
    ),
    decision("S2", "6B_2/2021", "CHF 100 par jour à Genève."),
    decision("S3", "6B_3/2022", "Le délai court dès la notification."),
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
      details: "Motiver le recours par écrit [S3].",
      deadline: "dans le délai de dix jours dès la notification [L4]",
      deadline_short: "10 jours",
      trigger: "notification de l'ordonnance",
      authority: "Chambre pénale de recours",
      citations: ["L4"],
    },
  ],
  next_steps: [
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
    expect(normalizeMemo({ to_complete: "x" }).to_complete).toEqual([]);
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
      arguments: {
        ...RAW.arguments,
        against: RAW.arguments.against.slice(0, 1),
      },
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

describe("the issue on the procedure", () => {
  it("keeps its analysis in place, like every issue", () => {
    // rep26 and rep1 (G7): an issue citing the sources of « Procédure et
    // délais » lost its analysis behind « voir Procédure et délais », though
    // the procedure table holds none of its reasoning.
    renderMemo(noteMemo());
    const analysis = screen.getByRole("region", { name: "Analyse" });
    const issue = within(analysis).getAllByRole("article")[2];
    // Its conclusion first, then its reasons.
    expect(issue).toHaveTextContent(
      /Délais.*Conclusion.*Recourir dans les dix jours.*Le recours se forme dans les dix jours.*Textes cités/,
    );
    expect(within(issue).getByText(/Le recours se forme/)).toBeVisible();
    expect(issue).not.toHaveTextContent(/Délais et voies de droit/);
    expect(within(issue).queryByRole("button", { name: "Analyse" })).toBeNull();
  });
});

describe("a next step a procedure step covers", () => {
  // G1 research 13: page 1's next step and the procedure's first step say
  // the same thing in other words, on the same articles.
  const step = {
    step: "Contrôler le stade et les notifications",
    details:
      "Obtenir les actes et identifier si une décision sujette à recours ou un jugement a été communiqué. Conserver les enveloppes et preuves de notification.",
    deadline:
      "Selon le prononcé : art. 396 al. 1 CPP, dix jours dès la notification pour le recours écrit motivé ; art. 399 al. 1 CPP, dix jours dès la communication pour l'annonce d'appel [L3].",
    deadline_short: "10 jours",
  };

  it("is listed once, under the step", () => {
    expect(
      coveredByStep(
        {
          action:
            "Obtenir immédiatement les décisions et leurs notifications ; si un prononcé défavorable vient d'être communiqué, identifier et exercer la voie de droit appropriée.",
          deadline:
            "Recours écrit motivé dans les dix jours dès la notification, selon l'art. 396 al. 1 CPP [L3] ; annonce d'appel dans les dix jours dès sa communication selon l'art. 399 al. 1 CPP.",
          deadline_short: "10 jours",
        },
        [step],
      ),
    ).toBe(true);
  });

  it("stays when the steps say something else", () => {
    expect(
      coveredByStep(
        {
          action:
            "Réunir les preuves du revenu, des charges et des frais de défense ; examiner avec la cliente les risques de divulgation avant production.",
          deadline: "Avant le délai de justification fixé par l'autorité.",
          deadline_short: "",
        },
        [step],
      ),
    ).toBe(false);
    // No word of four letters: nothing to compare.
    expect(
      coveredByStep({ action: "—", deadline: "", deadline_short: "" }, [step]),
    ).toBe(false);
  });

  it("stays when it is short and shares fewer than three words", () => {
    const short = {
      action: "Réunir les pièces",
      deadline: "sans délai",
      deadline_short: "",
    };
    const pieces = {
      step: "Déposer la demande d'indemnisation",
      details: "Joindre les pièces justificatives du revenu.",
      deadline: "Dans le délai fixé par le Ministère public.",
      deadline_short: "",
    };
    // Two of its four words (« pièces », « délai »): half, but only two.
    expect(coveredByStep(short, [pieces])).toBe(false);
    expect(
      coveredByStep(short, [
        { ...pieces, details: "Réunir les pièces justificatives." },
      ]),
    ).toBe(true);
  });
});

describe("page 1 and « Procédure et délais »", () => {
  it("lists three to-dos in the order given, and every next step in the procedure", () => {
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
    // Page 1's included; the appeal is the procedure step « 1. Recourir
    // contre l'ordonnance », whose table has it.
    expect(todo.otherActions.map((row) => row.action)).toEqual([
      "Chiffrer les prétentions",
      "Réunir les pièces",
      "Demander le dossier",
      "Informer la cliente",
    ]);
    expect(hasProcedureSection(memo)).toBe(true);
  });

  it("keeps a next step the procedure does not say in full", () => {
    const next = (over: object) => ({
      action: "Déposer le recours contre l'ordonnance de classement",
      deadline: "10 jours",
      ...over,
    });
    const memo = (steps: object[]) =>
      noteMemo({
        next_steps: steps,
        procedure: [
          {
            step: "Déposer un recours",
            details: "contre l'ordonnance de classement",
            deadline: "dix jours",
          },
        ],
      });
    const others = (steps: object[]) =>
      essentialTodo(memo(steps)).otherActions.map((row) => row.deadline);
    // The same time limit, in figures or in words: said once.
    expect(others([next({})])).toEqual([]);
    // Another one, or an authority the step does not name: both are read.
    expect(others([next({ deadline: "30 jours" })])).toEqual(["30 jours"]);
    expect(others([next({ authority: "Chambre pénale" })])).toEqual([
      "10 jours",
    ]);
    // Off page 1, nothing else says a right may be lost.
    expect(
      others([next({}), next({}), next({}), next({ forfeiture: true })]),
    ).toEqual(["10 jours"]);
  });

  it("names a decision whose number starts another's", () => {
    const target = {
      kind: "decision" as const,
      label: "ATF 142 IV 24",
      article: "",
      act: "",
    };
    expect(citationIsRedundant(target, "selon l'ATF 142 IV 24")).toBe(true);
    expect(citationIsRedundant(target, "selon l'ATF 142 IV 245")).toBe(false);
  });

  it("sets the engine's own remarks apart from those to act on", () => {
    const technical = [
      "Dispositions proposées limitées à 12 par question ; non retenues : art. 5 CO.",
      "ATF 143 IV 339 : 26 montants relevés, seuls 24 sont repris (les montants alloués d'abord).",
      "Chiffrage recalculé par le moteur : CHF 27'400.",
    ];
    const removed =
      "Renvoi [S9] supprimé : il ne correspond à aucune source récupérée.";
    const unknown = "Un message que cette page ne connaît pas.";
    const toVerify = "Délai sans base légale citée (« Recours ») : à vérifier.";
    const memo = noteMemo({
      verification: {
        citations_total: 1,
        citations_verified: 1,
        quotes_total: 0,
        quotes_verified: 0,
        warnings: [technical[0], removed, technical[1], unknown, toVerify, technical[2]],
      },
    });
    expect(verificationWarnings(memo)).toEqual({
      act: [toVerify, unknown, removed],
      technical,
    });
    expect(memoToText(memo, QUESTION)).toContain(
      "Remarques techniques du moteur, pour information",
    );
  });

  it("has « Procédure et délais » when the memo has steps or next steps", () => {
    // Next steps alone, fewer than page 1 shows, still make the section.
    const short = noteMemo({
      procedure: [],
      next_steps: RAW.next_steps.slice(0, 2),
    });
    expect(essentialTodo(short).otherActions).toHaveLength(2);
    expect(hasProcedureSection(short)).toBe(true);
    expect(presentSections(short, QUESTION)).toContain("procedure");
    // Procedure steps alone.
    const steps = noteMemo({ next_steps: [] });
    expect(essentialTodo(steps).otherActions).toEqual([]);
    expect(presentSections(steps, QUESTION)).toContain("procedure");
    // Neither: no section, page 1 points nowhere.
    const none = noteMemo({ procedure: [], next_steps: [] });
    expect(hasProcedureSection(none)).toBe(false);
    expect(presentSections(none, QUESTION)).not.toContain("procedure");
    // An older memo's next action counts as a next step.
    const older = noteMemo({
      procedure: [],
      next_steps: [],
      assessment: {
        next_action: { action: "Appeler la cliente", deadline: "demain" },
      },
    });
    expect(essentialTodo(older).otherActions.map((row) => row.action)).toEqual([
      "Appeler la cliente",
    ]);
    expect(hasProcedureSection(older)).toBe(true);
  });

  it("points to the procedure from page 1 only when the section exists", () => {
    const { unmount } = renderMemo(
      noteMemo({ procedure: [], next_steps: RAW.next_steps.slice(0, 1) }),
    );
    expect(
      screen.getByRole("region", { name: "L'essentiel" }),
    ).toHaveTextContent(/Tous les délais, autorités et points de départ/);
    unmount();
    renderMemo(
      noteMemo({
        procedure: [],
        next_steps: [],
        assessment: { short_answer: "Oui." },
      }),
    );
    expect(
      screen.getByRole("region", { name: "L'essentiel" }),
    ).not.toHaveTextContent(/Tous les délais/);
    expect(
      screen.queryByRole("region", { name: "Procédure et délais" }),
    ).toBeNull();
  });

  it("shows the action, short deadline and forfeiture on page 1, no sources", () => {
    renderMemo(noteMemo());
    const page = screen.getByRole("region", { name: "L'essentiel" });
    const table = within(page).getByRole("table", { name: "À faire" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(
      within(rows[0]).getByText("délai fixé par l'autorité").closest("strong"),
    ).not.toBeNull();
    expect(rows[0]).toHaveTextContent(
      /droit pouvant être perdu si le délai est manqué/,
    );
    // No sources on page 1: no « Base » column, no citation (L2 is cited in
    // « Procédure et délais »).
    expect(
      within(table).queryByRole("columnheader", { name: "Base" }),
    ).toBeNull();
    expect(within(table).queryByRole("button", { name: /Art\./ })).toBeNull();
    // The full deadline, trigger and authority are in « Procédure et délais ».
    expect(
      within(page).queryByText(/dans le délai fixé par le Ministère public/),
    ).toBeNull();
    expect(
      within(page).queryByText("invitation du Ministère public"),
    ).toBeNull();
    expect(
      within(table).queryByRole("button", { name: /Autorité/ }),
    ).toBeNull();
    // Without a short form, the deadline itself.
    expect(rows[2]).toHaveTextContent(/Demander le dossier.*sans délai/);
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
    expect(otherRows).toHaveLength(4);
    // Page 1's first row, in full here.
    expect(
      within(otherRows[0])
        .getByText("délai fixé par l'autorité")
        .closest("strong"),
    ).not.toBeNull();
    expect(otherRows[0]).toHaveTextContent(
      /Chiffrer les prétentions.*délai fixé par l'autorité.*dans le délai fixé par le Ministère public.*droit pouvant être perdu si le délai est manqué.*invitation du Ministère public.*Ministère public/,
    );
    expect(otherRows[3]).toHaveTextContent(
      /Informer la cliente.*avant l'audience.*convocation.*Tribunal de police/,
    );
  });

  it("falls back to the deadline when there is no short form", () => {
    expect(shortDeadline({ deadline: "10 jours", deadline_short: "" })).toBe(
      "10 jours",
    );
    expect(
      shortDeadline({
        deadline: "dans les dix jours",
        deadline_short: "10 jours",
      }),
    ).toBe("10 jours");
  });
});

describe("« Faits : établi et à démontrer »", () => {
  it("lists what to obtain by theme, the documents to tick", () => {
    renderMemo(noteMemo());
    const section = screen.getByRole("region", {
      name: "Faits : établi et à démontrer",
    });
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
        stakes: "",
        questions: ["Les dates exactes ?", "Les revenus ?"],
        documents: ["Ordres de détention"],
      },
    ]);
    renderMemo(memo);
    const section = screen.getByRole("region", {
      name: "Faits : établi et à démontrer",
    });
    expect(section).toHaveTextContent(
      /Questions au client.*Les dates exactes \?.*Les revenus \?.*Pièces.*Ordres de détention/,
    );
  });

  it("puts the facts the question states before what to prove", () => {
    // A lawyer's review of the G1 dossier: what is established apart from
    // what remains to be proven, each theme with the claim it decides.
    const memo = noteMemo({
      facts: {
        established: ["La cliente a fait 4,5 mois de détention préventive."],
      },
      to_complete: [
        {
          theme: "Revenus",
          stakes: "perte de gain",
          questions: ["Les revenus ?"],
        },
      ],
    });
    renderMemo(memo);
    const section = screen.getByRole("region", {
      name: "Faits : établi et à démontrer",
    });
    expect(section).toHaveTextContent(
      /Établi \(selon la question\).*4,5 mois de détention préventive.*À démontrer.*Revenus.*Enjeu : perte de gain.*Les revenus \?/,
    );
    expect(memoToText(memo, QUESTION)).toContain(
      "FAITS : ÉTABLI ET À DÉMONTRER\n\nÉtabli (selon la question)\n- La cliente a fait 4,5 mois de détention préventive.\n\nÀ démontrer\n\nRevenus\nEnjeu : perte de gain\n- Les revenus ?",
    );
  });
});

describe("the copied text", () => {
  it("follows the note's order and leaves nothing out", () => {
    const text = memoToText(noteMemo(), QUESTION);
    const headings = [
      "L'ESSENTIEL",
      "FAITS : ÉTABLI ET À DÉMONTRER",
      "ANALYSE",
      "RISQUES ET ARGUMENTS ADVERSES",
      "PROCÉDURE ET DÉLAIS",
    ].map((heading) => text.indexOf(`\n${heading}\n`));
    expect(headings.every((position) => position >= 0)).toBe(true);
    expect([...headings].sort((a, b) => a - b)).toEqual(headings);

    // Page 1: the action and its short deadline; the procedure, all of it.
    const essentials = text.slice(
      0,
      text.indexOf("\nFAITS : ÉTABLI ET À DÉMONTRER\n"),
    );
    expect(essentials).toContain(
      "- Chiffrer les prétentions (Art. 429 al. 2 CPP) — Délai : délai fixé par l'autorité (droit pouvant être perdu si le délai est manqué)\n",
    );
    expect(essentials).toContain(
      "Tous les délais, autorités et points de départ : voir « Procédure et délais ».",
    );
    expect(essentials).not.toContain("invitation du Ministère public");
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
    // The issue on the procedure: its analysis, then its conclusion.
    expect(text).toContain(
      [
        "3. Délais",
        "Le recours se forme dans les dix jours (Art. 396 al. 1 CPP) dès la notification (6B_3/2022).",
        "Textes cités : Art. 396 al. 1 CPP",
        "Conclusion : Recourir dans les dix jours (Art. 396 al. 1 CPP).",
      ].join("\n\n"),
    );
    expect(text).not.toContain("Délais et voies de droit");
    expect(text).toContain(
      "Délai : 10 jours — dans le délai de dix jours dès la notification (Art. 396 al. 1 CPP)",
    );
    expect(text).toContain(
      [
        "Autres actions",
        "- Chiffrer les prétentions (Art. 429 al. 2 CPP) — Délai : délai fixé par l'autorité — dans le délai fixé par le Ministère public (Art. 429 al. 2 CPP) (droit pouvant être perdu si le délai est manqué) — Point de départ : invitation du Ministère public — Autorité : Ministère public",
        "- Réunir les pièces",
        "- Demander le dossier — Délai : sans délai — Autorité : Ministère public",
        "- Informer la cliente — Délai : avant l'audience — Point de départ : convocation — Autorité : Tribunal de police",
      ].join("\n"),
    );
    expect(text).toContain(
      "Détention\n- Les dates exactes ?\n\nPièces\n- Ordres de détention",
    );
    expect(text).toContain("Revenus\n- Les revenus ?");
  });

  it("copies an older memo's questions and documents under their labels", () => {
    const text = memoToText(noteMemo({ to_complete: [] }), QUESTION);
    expect(text).toContain(
      "FAITS : ÉTABLI ET À DÉMONTRER\n\nQuestions au client\n- Les dates exactes ?\n- Les revenus ?\n\nPièces\n- Ordres de détention",
    );
  });
});
