import type { AmountUnit, ResearchPipelineStage } from "@/api/research";
import type { TextKey } from "@/i18n/catalog";
import type { researchMessages } from "@/i18n/messages/research";
import table from "@/lib/memo-labels.json";
import { frenchFirst } from "@/lib/utils";

/*
 * Memo section headings and field labels follow the memo's own language
 * (fr/de/it, English as the fallback), so a French question yields a memo a
 * Geneva lawyer can hand over as is. They live in one table,
 * `memo-labels.json`, which the Word export (`report.py`) reads too: the
 * page and the Word file show the same sections, in the same order, under
 * the same labels. The surrounding app chrome (navigation, progress) follows
 * the interface language instead (`i18n/messages/research.ts`).
 */

export type MemoLanguage = "fr" | "de" | "it" | "en";

/**
 * The labels of one language. Typed after the French entry: a key missing
 * from another language fails the type check.
 */
export type MemoLabels = (typeof table.labels)["fr"];

/** `{ one, other }` forms of a counted label; `{count}` is the number. */
export type PluralForms = { one: string; other: string };

const LABELS: Record<MemoLanguage, MemoLabels> = table.labels;

/**
 * Body sections in the note's reading order, page 1 first (shared with the
 * Word note; the full dossier keeps `fullSections`, with « À demander au
 * client » and « Pièces à réunir » where the note has « À compléter »).
 */
export const MEMO_SECTIONS = table.sections as ReadonlyArray<
  Exclude<
    keyof MemoLabels["sections"],
    "draft" | "annex" | "followUp" | "client" | "evidence"
  >
>;

/** Appendix sections in order (shared with Word). */
export const MEMO_ANNEX_SECTIONS = table.annexSections as ReadonlyArray<
  "caseLaw" | "statutes" | "amounts" | "method"
>;

/**
 * The verifier's messages for what it removed (amounts, pinpoints, quotes,
 * rules, citations, sentences), per kind, message key and language: the
 * texts of `lr_research.i18n`, which a backend test keeps identical.
 */
export const VERIFIER_REMOVALS = table.verifierRemovals as Record<
  string,
  Record<string, Record<MemoLanguage, string>>
>;

/**
 * The verifier's messages on what it left to check (figures without a
 * source, deadlines, an undetermined calculation), as in `lr_research.i18n`.
 */
export const VERIFIER_UNVERIFIED = table.verifierUnverified as Record<
  string,
  Record<string, Record<MemoLanguage, string>>
>;

/**
 * The verifier's messages on the engine's own workings (lists cut to a
 * limit, corrections made without anything to check), as in
 * `lr_research.i18n`: shown apart from what a lawyer must act on.
 */
export const VERIFIER_TECHNICAL = table.verifierTechnical as Record<
  string,
  Record<string, Record<MemoLanguage, string>>
>;

/** Map any language code (`fr`, `fr-CH`, `DE`) onto a supported memo language. */
export function memoLanguage(
  language: string | null | undefined,
): MemoLanguage {
  const code = (language ?? "").slice(0, 2).toLowerCase();
  return code === "fr" || code === "de" || code === "it" ? code : "en";
}

export function memoLabels(language: string | null | undefined): MemoLabels {
  return LABELS[memoLanguage(language)];
}

/** The canton's name in the memo language (`GE` → `Genève`); the code otherwise. */
export function cantonName(code: string, labels: MemoLabels): string {
  const names = (table.cantons as Record<string, Record<string, string>>)[
    code.toUpperCase()
  ];
  return names?.[memoLanguage(labels.locale)] ?? code;
}

/** Fill `{name}` placeholders of a label. */
export function fill(
  template: string,
  values: Record<string, string | number>,
): string {
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    name in values ? String(values[name]) : match,
  );
}

/** A counted label in the right form: `1 montant…`, `2 montants…`. */
export function plural(
  forms: PluralForms,
  count: number,
  labels: MemoLabels,
): string {
  const form =
    new Intl.PluralRules(labels.locale).select(count) === "one"
      ? forms.one
      : forms.other;
  return fill(form, { count });
}

/** A decision date in the memo's locale (`1 mars 2021`); raw value if unparseable. */
export function formatMemoDate(
  value: string | null | undefined,
  labels: MemoLabels,
): string {
  if (!value) return "";
  const isDateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value);
  const date = new Date(isDateOnly ? `${value}T00:00:00` : value);
  if (Number.isNaN(date.getTime())) return value;
  return frenchFirst(
    new Intl.DateTimeFormat(labels.locale, {
      day: "numeric",
      month: "long",
      year: "numeric",
    }).format(date),
    labels.locale,
  );
}

/*
 * Group separator, decimal separator and the fewest integer digits that are
 * grouped, per memo language: Swiss usage (`13'700`), written out rather
 * than left to the browser's Intl data, which differs between engines
 * (Chromium groups fr-CH with a narrow space). The Word export uses the
 * same table (`report._NUMBER_FORMATS`).
 */
const NUMBER_FORMATS: Record<MemoLanguage, [string, string, number]> = {
  fr: ["'", ",", 4],
  de: ["'", ".", 4],
  it: ["'", ".", 5],
  en: [",", ".", 4],
};

/** A number in the memo's language (`13'700`, `34,63`), two decimals at most. */
export function formatMemoNumber(value: number, labels: MemoLabels): string {
  const [group, decimal, minDigits] =
    NUMBER_FORMATS[memoLanguage(labels.locale)];
  const rounded = Math.round(value * 100) / 100;
  const [whole, cents = ""] = Math.abs(rounded).toFixed(2).split(".");
  const integer =
    whole.length >= minDigits
      ? whole.replace(/\B(?=(\d{3})+$)/g, group)
      : whole;
  const fraction = cents.replace(/0+$/, "");
  const text = fraction ? `${integer}${decimal}${fraction}` : integer;
  return rounded < 0 ? `-${text}` : text;
}

/** `CHF 200 par jour`, `CHF 25 000 au total`, `15 %`. */
export function formatAmount(
  amount: { amount: number; currency: string; unit: AmountUnit },
  labels: MemoLabels,
): string {
  const value = formatMemoNumber(amount.amount, labels);
  if (amount.unit === "percent") return `${value} %`;
  const money = amount.currency ? `${amount.currency} ${value}` : value;
  return `${money} ${labels.amountUnits[amount.unit]}`;
}

/** `CHF 13 700 – 27 400`, or one figure when only one bound is known. */
export function formatRange(
  low: number | null,
  high: number | null,
  currency: string,
  labels: MemoLabels,
): string {
  const bounds = [low, high]
    .filter((value): value is number => value !== null)
    .map((value) => formatMemoNumber(value, labels));
  const unique = [...new Set(bounds)];
  if (unique.length === 0) return "";
  return [currency, unique.join(" – ")].filter(Boolean).join(" ");
}

/**
 * `questions 1, 3`: the memo issues a decision addresses, by their number in
 * the memo; ids the memo does not list are left out.
 */
export function issueNumbersLabel(
  issueIds: string[],
  issueNumbers: ReadonlyMap<string, number>,
  labels: MemoLabels,
): string {
  const numbers = [
    ...new Set(
      issueIds
        .map((id) => issueNumbers.get(id))
        .filter((n): n is number => n !== undefined),
    ),
  ].sort((a, b) => a - b);
  if (numbers.length === 0) return "";
  const word =
    numbers.length === 1 ? labels.issueRef.one : labels.issueRef.other;
  return `${word} ${numbers.join(", ")}`;
}

type ResearchKey = TextKey<typeof researchMessages>;

/**
 * The six pipeline stages as shown in the progress stepper (app chrome, in
 * the interface language: `t(info.label)`).
 */
export const RESEARCH_STAGE_INFO: ReadonlyArray<{
  stage: ResearchPipelineStage;
  label: ResearchKey;
  description: ResearchKey;
}> = [
  {
    stage: "planning",
    label: "stagePlanning",
    description: "stagePlanningHint",
  },
  {
    stage: "statutes",
    label: "stageStatutes",
    description: "stageStatutesHint",
  },
  {
    stage: "case_law",
    label: "stageCaseLaw",
    description: "stageCaseLawHint",
  },
  {
    stage: "reading",
    label: "stageReading",
    description: "stageReadingHint",
  },
  {
    stage: "writing",
    label: "stageWriting",
    description: "stageWritingHint",
  },
  {
    stage: "verifying",
    label: "stageVerifying",
    description: "stageVerifyingHint",
  },
];

/** Query languages the research engine searches in. */
export const QUERY_LANGUAGES = ["fr", "de", "it"] as const;
