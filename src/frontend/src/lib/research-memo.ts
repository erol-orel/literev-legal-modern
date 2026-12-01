import type {
  CourtLevel,
  MemoCaseLaw,
  MemoVerification,
  ResearchMemo,
} from "@/api/research";
import { markdownToText } from "@/lib/markdown";
import {
  formatAmount,
  formatMemoDate,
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
  /** Tooltip text: label plus heading, or court and date. */
  detail: string;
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
    index.set(decision.id, {
      id: decision.id,
      kind: "decision",
      label,
      detail: meta && meta !== label ? `${label} — ${meta}` : label,
    });
  }
  return index;
}

/** Court levels in reading order. */
export const COURT_LEVELS: CourtLevel[] = [
  "federal",
  "cantonal",
  "international",
];

/** Decisions grouped Federal → Cantonal → International, memo order kept. */
export function groupCaseLaw(
  caseLaw: MemoCaseLaw[],
): Array<{ level: CourtLevel; decisions: MemoCaseLaw[] }> {
  return COURT_LEVELS.map((level) => ({
    level,
    decisions: caseLaw.filter((decision) => decision.level === level),
  })).filter((group) => group.decisions.length > 0);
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

/**
 * The whole memo as plain text, ready to paste into an e-mail or a brief.
 * Section headings follow the memo language; citation markers are replaced by
 * the cited article or decision.
 */
export function memoToText(memo: ResearchMemo, question: string): string {
  const labels = memoLabels(memo.language);
  const index = buildCitationIndex(memo);
  const md = (source: string) =>
    markdownToText(source, (id) => index.get(id)?.label ?? null);
  const refs = (ids: string[]) =>
    ids.length
      ? ` [${ids.map((id) => index.get(id)?.label ?? id).join("; ")}]`
      : "";

  const sections: string[] = [];
  const add = (heading: string, body: string) => {
    if (body.trim())
      sections.push(`${heading.toUpperCase()}\n\n${body.trim()}`);
  };

  if (memo.title) sections.push(memo.title);
  if (question) sections.push(`${labels.question}${labels.colon}${question}`);

  add(labels.shortAnswer, md(memo.short_answer));

  add(
    labels.facts,
    [
      md(memo.facts.summary),
      memo.facts.assumptions.length
        ? `${labels.assumptions}\n${bulletList(memo.facts.assumptions, md)}`
        : "",
      memo.facts.missing_facts.length
        ? `${labels.missingFacts}\n${bulletList(memo.facts.missing_facts, md)}`
        : "",
    ]
      .filter(Boolean)
      .join("\n\n"),
  );

  add(
    labels.issues,
    memo.issues
      .map((issue, position) =>
        [
          `${position + 1}. ${issue.question}`,
          md(issue.analysis),
          issue.conclusion
            ? `${labels.conclusion}${labels.colon}${md(issue.conclusion)}`
            : "",
          `${labels.confidence}${labels.colon}${
            labels.confidenceLevels[issue.confidence]
          }`,
        ]
          .filter(Boolean)
          .join("\n\n"),
      )
      .join("\n\n"),
  );

  add(
    labels.legalBases,
    memo.legal_bases
      .map((basis) =>
        [
          `${basis.label}${basis.heading ? ` — ${basis.heading}` : ""}`,
          basis.text,
          basis.relevance
            ? `${labels.relevance}${labels.colon}${md(basis.relevance)}`
            : "",
          basis.url,
        ]
          .filter(Boolean)
          .join("\n"),
      )
      .join("\n\n"),
  );

  add(
    labels.caseLaw,
    groupCaseLaw(memo.case_law)
      .map(({ level, decisions }) =>
        [
          labels.levels[level],
          ...decisions.map((decision) =>
            [
              decisionReference(decision, labels),
              decision.holding
                ? `${labels.holding}${labels.colon}${md(decision.holding)}`
                : "",
              decision.relevance
                ? `${labels.relevance}${labels.colon}${md(decision.relevance)}`
                : "",
              decision.quote
                ? `« ${decision.quote} »${
                    decision.quote_verified
                      ? ""
                      : ` (${labels.quoteUnverified})`
                  }`
                : "",
              decision.amounts.length
                ? `${labels.amountsAwarded}${labels.colon}${decision.amounts
                    .map(
                      (amount) =>
                        `${formatAmount(amount, labels)}${
                          amount.context ? ` (${amount.context})` : ""
                        }`,
                    )
                    .join("; ")}`
                : "",
              decision.url,
            ]
              .filter(Boolean)
              .join("\n"),
          ),
        ].join("\n\n"),
      )
      .join("\n\n"),
  );

  add(
    labels.amounts,
    [
      md(memo.amounts.summary),
      memo.amounts.items
        .map(
          (item) =>
            `- ${item.label}${labels.colon}${item.value}${refs(
              item.citations,
            )}`,
        )
        .join("\n"),
    ]
      .filter(Boolean)
      .join("\n\n"),
  );

  add(
    labels.arguments,
    [
      memo.arguments.for.length
        ? `${labels.argumentsFor}\n${memo.arguments.for
            .map((arg) => `- ${md(arg.text)}${refs(arg.citations)}`)
            .join("\n")}`
        : "",
      memo.arguments.against.length
        ? `${labels.argumentsAgainst}\n${memo.arguments.against
            .map((arg) => `- ${md(arg.text)}${refs(arg.citations)}`)
            .join("\n")}`
        : "",
    ]
      .filter(Boolean)
      .join("\n\n"),
  );

  add(
    labels.procedure,
    memo.procedure
      .map((step, position) =>
        [
          `${position + 1}. ${step.step}${refs(step.citations)}`,
          step.deadline
            ? `${labels.deadline}${labels.colon}${step.deadline}`
            : "",
          md(step.details),
        ]
          .filter(Boolean)
          .join("\n"),
      )
      .join("\n\n"),
  );

  const prep = memo.court_preparation;
  add(
    labels.courtPreparation,
    (
      [
        [labels.checklist, prep.checklist],
        [labels.evidence, prep.evidence],
        [labels.clientQuestions, prep.client_questions],
        [labels.pleadingOutline, prep.pleading_outline],
      ] as const
    )
      .filter(([, items]) => items.length > 0)
      .map(([heading, items]) => `${heading}\n${bulletList(items, md)}`)
      .join("\n\n"),
  );

  add(labels.risks, bulletList(memo.risks, md));

  const v = memo.verification;
  add(
    labels.verification,
    v === null
      ? labels.verificationUnavailableDetail
      : [
          `${labels.citationsVerified}${labels.colon}${v.citations_verified}/${v.citations_total}`,
          `${labels.quotesVerified}${labels.colon}${v.quotes_verified}/${v.quotes_total}`,
          v.unsupported_statements.length
            ? `${labels.unsupportedStatements}\n${bulletList(
                v.unsupported_statements,
                md,
              )}`
            : "",
          v.warnings.length
            ? `${labels.warnings}\n${bulletList(v.warnings, (w) => w)}`
            : "",
        ]
          .filter(Boolean)
          .join("\n"),
  );

  if (memo.disclaimer) sections.push(md(memo.disclaimer));

  return sections.join("\n\n———\n\n");
}
