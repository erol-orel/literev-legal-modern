import type {
  CourtLevel,
  DecisionStance,
  MemoCaseLaw,
  MemoDraft,
  MemoVerification,
  PracticeLevel,
  ResearchMemo,
} from "@/api/research";
import { decisionPath, ECHR_CREDIT, ECHR_SOURCE } from "@/api/research";
import { markdownToText } from "@/lib/markdown";
import {
  formatAmount,
  formatMemoDate,
  issueNumbersLabel,
  memoLabels,
  type MemoLabels,
} from "@/lib/research-labels";

export type VerificationState = "unavailable" | "verified" | "incomplete";

/**
 * The one rule for "is this memo verified?", shared by the hero and the
 * verification panel: green only when the verifier reported at least one
 * citation, matched every citation and quote, and found nothing to flag.
 */
export function verificationState(
  verification: MemoVerification | null,
): VerificationState {
  if (!verification) return "unavailable";
  const v = verification;
  const verified =
    v.citations_total > 0 &&
    v.citations_verified >= v.citations_total &&
    v.quotes_verified >= v.quotes_total &&
    v.unsupported_statements.length === 0 &&
    v.warnings.length === 0;
  return verified ? "verified" : "incomplete";
}

/** What a `[L1]` / `[S1]` marker points to. */
export interface CitationTarget {
  id: string;
  kind: "statute" | "decision";
  /** Short label: `Art. 429 al. 1 let. c CPP`, `6B_1234/2020`. */
  label: string;
  /** Accessible name: label plus heading, or court and date. */
  detail: string;
  /** Preview text: the decision's holding, or the article's text. */
  excerpt: string;
  /** A passage the verifier found in the decision ("" when none was). */
  quote: string;
  /** Where that passage is (`consid. 2.3`). */
  pinpoint: string;
  /** In-app viewer of the decision at that passage; "" for a statute. */
  passagePath: string;
  /** The Fedlex article, or the decision's original. */
  url: string;
  stance: DecisionStance | null;
}

/** Preview excerpts stop after about this many characters. */
export const EXCERPT_MAX_CHARS = 300;

/** `text` cut at a word boundary near `max` characters, with an ellipsis. */
export function shorten(text: string, max = EXCERPT_MAX_CHARS): string {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= max) return clean;
  const cut = clean.slice(0, max);
  const space = cut.lastIndexOf(" ");
  return `${(space > max * 0.6 ? cut.slice(0, space) : cut).trimEnd()}…`;
}

/**
 * The passage that supports a decision, verified only: the main quote, else
 * the first verified quote of its points.
 */
export function verifiedPassage(
  decision: MemoCaseLaw,
): { quote: string; pinpoint: string } | null {
  if (decision.quote && decision.quote_verified) {
    return { quote: decision.quote, pinpoint: decision.pinpoint };
  }
  const point = decision.points.find((p) => p.quote && p.quote_verified);
  return point
    ? { quote: point.quote, pinpoint: point.pinpoint || decision.pinpoint }
    : null;
}

/** Index every statute and decision the memo cites by its id. */
export function buildCitationIndex(
  memo: ResearchMemo,
): Map<string, CitationTarget> {
  const labels = memoLabels(memo.language);
  const index = new Map<string, CitationTarget>();
  for (const basis of memo.legal_bases) {
    if (!basis.id) continue;
    const label =
      basis.label || [basis.article, basis.act].filter(Boolean).join(" ");
    index.set(basis.id, {
      id: basis.id,
      kind: "statute",
      label,
      detail: basis.heading ? `${label} — ${basis.heading}` : label,
      excerpt: shorten(basis.text || markdownToText(basis.relevance)),
      quote: "",
      pinpoint: "",
      passagePath: "",
      url: basis.url,
      stance: null,
    });
  }
  for (const decision of memo.case_law) {
    if (!decision.id) continue;
    const label = decision.citation || decision.court || decision.record_key;
    const meta = [
      decision.court,
      formatMemoDate(decision.decision_date, labels),
    ]
      .filter(Boolean)
      .join(", ");
    const passage = verifiedPassage(decision);
    const canOpen = Boolean(decision.source && decision.record_key);
    index.set(decision.id, {
      id: decision.id,
      kind: "decision",
      label,
      detail: meta && meta !== label ? `${label} — ${meta}` : label,
      excerpt: shorten(markdownToText(decision.holding)),
      quote: passage?.quote ?? "",
      pinpoint: passage?.pinpoint ?? decision.pinpoint,
      passagePath: canOpen
        ? decisionPath(decision.source, decision.record_key, passage?.quote)
        : "",
      url: decision.url,
      stance: decision.stance,
    });
  }
  return index;
}

/** Issue id (`I2`) → its number in the memo, as the issue cards show it. */
export function issueNumberMap(memo: ResearchMemo): Map<string, number> {
  const numbers = new Map<string, number>();
  memo.issues.forEach((issue, position) => {
    if (issue.id && !numbers.has(issue.id)) numbers.set(issue.id, position + 1);
  });
  return numbers;
}

/**
 * The reader's assessment of a decision as short labels, in the memo
 * language, in the order of the Word export: stance, relevance, the issues
 * it addresses, leading case, former law. Empty for memos written before
 * the assessment was recorded.
 */
export function assessmentLabels(
  decision: Pick<
    MemoCaseLaw,
    "stance" | "relevance_level" | "issues" | "leading" | "former_law"
  >,
  labels: MemoLabels,
  issueNumbers: ReadonlyMap<string, number>,
): string[] {
  return [
    decision.stance ? labels.stances[decision.stance] : "",
    decision.relevance_level
      ? labels.relevanceLevels[decision.relevance_level]
      : "",
    issueNumbersLabel(decision.issues, issueNumbers, labels),
    decision.leading ? labels.leading : "",
    decision.former_law ? labels.formerLaw : "",
  ].filter(Boolean);
}

/** Court levels in reading order. */
export const COURT_LEVELS: CourtLevel[] = [
  "federal",
  "cantonal",
  "international",
];

/** Levels of bodies that are not courts: their decisions are practice. */
export const PRACTICE_LEVELS: PracticeLevel[] = [
  "administrative",
  "arbitration",
];

/** Every level in reading order: the courts, then practice. */
export const DECISION_LEVELS: CourtLevel[] = [
  ...COURT_LEVELS,
  ...PRACTICE_LEVELS,
];

/** The practice level of a decision of a body that is not a court, or null. */
export function practiceLevel(level: string): PracticeLevel | null {
  return PRACTICE_LEVELS.find((practice) => practice === level) ?? null;
}

/**
 * Decisions grouped Federal → Cantonal → International, then the practice
 * of the authorities and the arbitral tribunals; memo order kept.
 */
export function groupCaseLaw(
  caseLaw: MemoCaseLaw[],
): Array<{ level: CourtLevel; decisions: MemoCaseLaw[] }> {
  return DECISION_LEVELS.map((level) => ({
    level,
    decisions: caseLaw.filter((decision) => decision.level === level),
  })).filter((group) => group.decisions.length > 0);
}

/**
 * Heading of the case-law section: practice is not case law, so a memo
 * citing any is headed "case law and practice".
 */
export function caseLawTitle(
  decisions: Array<{ level: string }>,
  labels: MemoLabels,
): string {
  return decisions.some((decision) => practiceLevel(decision.level))
    ? labels.caseLawAndPractice
    : labels.caseLaw;
}

/** `Tribunal fédéral, 6B_1234/2020, 1 mars 2021, consid. 2.3`. */
export function decisionReference(
  decision: Pick<MemoCaseLaw, "court" | "citation" | "decision_date"> & {
    pinpoint?: string;
  },
  labels: MemoLabels,
): string {
  return [
    decision.court,
    decision.citation,
    formatMemoDate(decision.decision_date, labels),
    decision.pinpoint ?? "",
  ]
    .filter(Boolean)
    .join(", ");
}

function bulletList(items: string[], render: (item: string) => string): string {
  return items
    .map((item) => `- ${render(item).replace(/\n/g, "\n  ")}`)
    .join("\n");
}

/** The draft outline as numbered plain text, citations spelled out. */
export function draftToText(
  draft: MemoDraft,
  index: Map<string, CitationTarget>,
): string {
  const md = (source: string) =>
    markdownToText(source, (id) => index.get(id)?.label ?? null);
  return [
    draft.title,
    ...draft.outline.map((part, position) => `${position + 1}. ${md(part)}`),
  ]
    .filter(Boolean)
    .join("\n");
}

/**
 * The whole memo as plain text, ready to paste into an e-mail or a brief, in
 * the same order as on screen. Section headings follow the memo language;
 * citation markers are replaced by the cited article or decision.
 */
export function memoToText(memo: ResearchMemo, question: string): string {
  const labels = memoLabels(memo.language);
  const index = buildCitationIndex(memo);
  const issueNumbers = issueNumberMap(memo);
  const c = labels.colon;
  const md = (source: string) =>
    markdownToText(source, (id) => index.get(id)?.label ?? null);
  const refs = (ids: string[]) =>
    ids.length
      ? ` [${ids.map((id) => index.get(id)?.label ?? id).join("; ")}]`
      : "";
  const number = new Intl.NumberFormat(labels.locale, {
    maximumFractionDigits: 2,
  });

  const sections: string[] = [];
  const add = (heading: string, body: string) => {
    if (body.trim())
      sections.push(`${heading.toUpperCase()}\n\n${body.trim()}`);
  };
  const lines = (...parts: Array<string | false | null | undefined>) =>
    parts.filter(Boolean).join("\n");

  if (memo.title) sections.push(memo.title);
  if (question) sections.push(`${labels.question}${c}${question}`);

  // 1. Bottom line.
  const assessment = memo.assessment;
  add(
    labels.shortAnswer,
    [
      md(memo.short_answer),
      assessment?.chances &&
        lines(
          `${labels.chances}${c}${
            labels.chancesRatings[assessment.chances.rating]
          }`,
          md(assessment.chances.reason),
          `(${labels.chancesNote})`,
        ),
      assessment?.next_action &&
        lines(
          `${labels.nextAction}${c}${assessment.next_action.action}${refs(
            assessment.next_action.citations,
          )}`,
          assessment.next_action.deadline &&
            `${labels.deadline}${c}${md(assessment.next_action.deadline)}`,
        ),
    ]
      .filter(Boolean)
      .join("\n\n"),
  );

  // 2. Scenarios.
  add(
    labels.scenarios,
    (assessment?.scenarios ?? [])
      .map((scenario, position) =>
        lines(
          `${scenario.id || position + 1}. ${labels.scenarioIf} ${
            scenario.condition
          }`,
          scenario.outcome &&
            `${labels.scenarioThen}${c}${md(scenario.outcome)}`,
          scenario.amount_range &&
            `${labels.amountRange}${c}${scenario.amount_range}`,
          scenario.citations.length > 0 && refs(scenario.citations).trim(),
        ),
      )
      .join("\n\n"),
  );

  // 3. Facts, missing facts first.
  add(
    labels.facts,
    [
      memo.facts.missing_facts.length &&
        `${labels.missingFacts}\n${bulletList(memo.facts.missing_facts, md)}`,
      md(memo.facts.summary),
      memo.facts.assumptions.length &&
        `${labels.assumptions}\n${bulletList(memo.facts.assumptions, md)}`,
    ]
      .filter(Boolean)
      .join("\n\n"),
  );

  // 4. Calculation.
  add(
    labels.calculation,
    [
      md(memo.amounts.summary),
      memo.amounts.items
        .map((item) =>
          [
            `- ${item.label}${c}${item.value}`,
            item.days !== null ? ` (${item.days} ${labels.daysUnit})` : "",
            item.basis ? `, ${item.basis}` : "",
            refs(item.citations),
          ].join(""),
        )
        .join("\n"),
      memo.amounts.comparables.length > 0 &&
        `${labels.comparables}\n${memo.amounts.comparables
          .map((row) =>
            [
              `- ${index.get(row.source_id)?.label ?? row.court}`,
              row.year,
              formatAmount(row, labels),
              row.days !== null && `${row.days} ${labels.daysUnit}`,
              row.daily_rate !== null &&
                `${labels.columnDailyRate.toLowerCase()} ${
                  row.currency
                } ${number.format(row.daily_rate)}`,
              row.basis,
            ]
              .filter((part) => part !== null && part !== false && part !== "")
              .join(", "),
          )
          .join("\n")}`,
    ]
      .filter(Boolean)
      .join("\n\n"),
  );

  // 5. Analysis by issue.
  add(
    labels.issues,
    memo.issues
      .map((issue, position) =>
        [
          `${position + 1}. ${issue.question}`,
          md(issue.analysis),
          issue.conclusion && `${labels.conclusion}${c}${md(issue.conclusion)}`,
          `${labels.confidence}${c}${
            labels.confidenceLevels[issue.confidence]
          }`,
        ]
          .filter(Boolean)
          .join("\n\n"),
      )
      .join("\n\n"),
  );

  // 6. Arguments.
  add(
    labels.arguments,
    [
      memo.arguments.for.length &&
        `${labels.argumentsFor}\n${memo.arguments.for
          .map((arg) => `- ${md(arg.text)}${refs(arg.citations)}`)
          .join("\n")}`,
      memo.arguments.against.length &&
        `${labels.argumentsAgainst}\n${memo.arguments.against
          .map((arg) => `- ${md(arg.text)}${refs(arg.citations)}`)
          .join("\n")}`,
    ]
      .filter(Boolean)
      .join("\n\n"),
  );

  // 7. Procedure.
  add(
    labels.procedure,
    memo.procedure
      .map((step, position) =>
        lines(
          `${position + 1}. ${step.step}${refs(step.citations)}`,
          step.deadline && `${labels.deadline}${c}${step.deadline}`,
          md(step.details),
        ),
      )
      .join("\n\n"),
  );

  // 8. Court preparation.
  const prep = memo.court_preparation;
  add(
    labels.courtPreparation,
    (
      [
        [labels.pleadingOutline, prep.pleading_outline],
        [labels.evidence, prep.evidence],
        [labels.clientQuestions, prep.client_questions],
        [labels.checklist, prep.checklist],
      ] as const
    )
      .filter(([, items]) => items.length > 0)
      .map(([heading, items]) => `${heading}\n${bulletList(items, md)}`)
      .join("\n\n"),
  );

  // 9. Draft outline.
  if (memo.draft) add(labels.draft, draftToText(memo.draft, index));

  // 10. Legal bases.
  add(
    labels.legalBases,
    memo.legal_bases
      .map((basis) =>
        lines(
          `${basis.label}${basis.heading ? ` — ${basis.heading}` : ""}`,
          basis.text,
          basis.relevance && `${labels.relevance}${c}${md(basis.relevance)}`,
          basis.url,
        ),
      )
      .join("\n\n"),
  );

  // 11. Case law by level, then practice.
  const quote = (text: string, verified: boolean) =>
    `« ${text} »${verified ? "" : ` (${labels.quoteUnverified})`}`;
  add(
    caseLawTitle(memo.case_law, labels),
    groupCaseLaw(memo.case_law)
      .map(({ level, decisions }) =>
        [
          labels.levels[level],
          ...decisions.map((decision) => {
            const assessment = assessmentLabels(decision, labels, issueNumbers);
            return lines(
              decisionReference(decision, labels),
              assessment.length > 0 &&
                `${labels.assessment}${c}${assessment.join(" · ")}`,
              decision.holding &&
                `${labels.holding}${c}${md(decision.holding)}`,
              decision.relevance &&
                `${labels.relevance}${c}${md(decision.relevance)}`,
              decision.quote && quote(decision.quote, decision.quote_verified),
              ...decision.points.map((point) =>
                lines(
                  `- ${point.rule}${
                    point.pinpoint ? ` (${point.pinpoint})` : ""
                  }`,
                  point.quote &&
                    `  ${quote(point.quote, point.quote_verified)}`,
                ),
              ),
              decision.cited.length > 0 &&
                `${labels.cited}${c}${decision.cited.join(" ; ")}`,
              decision.amounts.length > 0 &&
                `${labels.amountsAwarded}${c}${decision.amounts
                  .map((amount) =>
                    [
                      formatAmount(amount, labels),
                      amount.days !== null &&
                        `${amount.days} ${labels.daysUnit}`,
                      amount.basis,
                      amount.context,
                    ]
                      .filter(Boolean)
                      .join(", "),
                  )
                  .join("; ")}`,
              decision.url,
              decision.source === ECHR_SOURCE && ECHR_CREDIT,
            );
          }),
        ].join("\n\n"),
      )
      .join("\n\n"),
  );

  // 12. Risks and gaps.
  add(
    labels.risksAndGaps,
    [
      memo.risks.length && `${labels.risks}\n${bulletList(memo.risks, md)}`,
      memo.gaps.length && `${labels.gaps}\n${bulletList(memo.gaps, md)}`,
    ]
      .filter(Boolean)
      .join("\n\n"),
  );

  // 13. Verification.
  const v = memo.verification;
  add(
    labels.verification,
    v === null
      ? labels.verificationUnavailableDetail
      : lines(
          `${labels.citationsVerified}${c}${v.citations_verified}/${v.citations_total}`,
          `${labels.quotesVerified}${c}${v.quotes_verified}/${v.quotes_total}`,
          v.unsupported_statements.length > 0 &&
            `${labels.unsupportedStatements}\n${bulletList(
              v.unsupported_statements,
              md,
            )}`,
          v.warnings.length > 0 &&
            `${labels.warnings}\n${bulletList(v.warnings, (w) => w)}`,
        ),
  );

  if (memo.disclaimer) sections.push(md(memo.disclaimer));

  return sections.join("\n\n———\n\n");
}
