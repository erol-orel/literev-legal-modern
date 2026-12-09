import type {
  AmountUnit,
  CourtLevel,
  ResearchPipelineStage,
} from "@/api/research";
import table from "@/lib/memo-labels.json";

/*
 * Memo section headings and field labels follow the memo's own language
 * (fr/de/it, English as the fallback), so a French question yields a memo a
 * Geneva lawyer can hand over as is. They live in one table,
 * `memo-labels.json`, which the Word export (`report.py`) reads too: the
 * page and the Word file show the same sections, in the same order, under
 * the same labels. The surrounding app chrome (navigation, progress) stays
 * in the app's language.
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

/** Body sections in reading order, page 1 first (shared with Word). */
export const MEMO_SECTIONS = table.sections as ReadonlyArray<
  Exclude<keyof MemoLabels["sections"], "draft" | "annex" | "followUp">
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
  return new Intl.DateTimeFormat(labels.locale, {
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(date);
}

/** A number in the memo's locale (`13 700`, `34,63`). */
export function formatMemoNumber(value: number, labels: MemoLabels): string {
  return new Intl.NumberFormat(labels.locale, {
    maximumFractionDigits: 2,
  }).format(value);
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

/** The six pipeline stages as shown in the progress stepper (app chrome). */
export const RESEARCH_STAGE_INFO: ReadonlyArray<{
  stage: ResearchPipelineStage;
  label: string;
  description: string;
}> = [
  {
    stage: "planning",
    label: "Planning",
    description: "Reading the question: facts, legal issues and searches",
  },
  {
    stage: "statutes",
    label: "Statutes",
    description: "Resolving the legal bases and their text",
  },
  {
    stage: "case_law",
    label: "Case law",
    description: "Searching federal, cantonal and ECHR decisions",
  },
  {
    stage: "reading",
    label: "Reading",
    description: "Extracting holdings, quotes and amounts",
  },
  {
    stage: "writing",
    label: "Writing",
    description: "Drafting the memo",
  },
  {
    stage: "verifying",
    label: "Verifying",
    description: "Checking every citation and quote",
  },
];

export const LANGUAGE_NAMES: Record<string, string> = {
  fr: "French",
  de: "German",
  it: "Italian",
  en: "English",
};

export const COURT_LEVEL_NAMES: Record<CourtLevel, string> = {
  federal: "Federal",
  cantonal: "Cantonal",
  international: "International",
  administrative: "Administrative practice · not a court",
  arbitration: "Arbitration · not a state court",
};

/** Query languages the research engine searches in. */
export const QUERY_LANGUAGES = ["fr", "de", "it"] as const;
