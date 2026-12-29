import type {
  AmountCalculation,
  AmountComparable,
  AmountKind,
  AmountUnit,
  AssessmentScenario,
  CalculationComponent,
  CourtLevel,
  DecisionStance,
  IssueConfidence,
  MemoArgument,
  MemoCaseLaw,
  MemoDraft,
  MemoIssue,
  MemoLegalBasis,
  MemoProcedureStep,
  MemoToComplete,
  MemoVerification,
  PracticeLevel,
  ResearchMemo,
  SearchTraceQuery,
} from "@/api/research";
import { decisionPath, ECHR_CREDIT, ECHR_SOURCE } from "@/api/research";
import { markdownToText } from "@/lib/markdown";
import {
  cantonName,
  fill,
  formatAmount,
  formatMemoDate,
  formatMemoNumber,
  formatRange,
  issueNumbersLabel,
  MEMO_ANNEX_SECTIONS,
  MEMO_SECTIONS,
  memoLabels,
  memoLanguage,
  plural,
  VERIFIER_REMOVALS,
  VERIFIER_TECHNICAL,
  VERIFIER_UNVERIFIED,
  type MemoLabels,
} from "@/lib/research-labels";

/*
 * What the memo page and its plain-text copy show, section by section, in
 * the order of the note (docs/legal-research.md, « The note and the full
 * dossier »: « L'essentiel », body, appendix). The Word and PDF exports
 * (`literev/libs/research/report.py`) apply the same rules to the same
 * fields: change one, change the other. The page shows everything; what the
 * note leaves out is collapsed on screen, printed and copied in full.
 */

export type VerificationState = "unavailable" | "verified" | "incomplete";

/**
 * Whether the verifier vouches for the memo: at least one citation, every
 * citation and quote matched, nothing flagged.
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
  /** Readable reference: `Art. 429 al. 1 let. c CPP`, `ATF 143 IV 339`. */
  label: string;
  /** Accessible name: label plus heading, or court and date. */
  detail: string;
  /** Preview text: the decision's holding, or the article's cited part. */
  excerpt: string;
  /** A passage the verifier found in the decision ("" when none was). */
  quote: string;
  /** Where that passage is (`consid. 2.3`). */
  pinpoint: string;
  /** In-app viewer of the decision at that passage; "" for a statute. */
  passagePath: string;
  /** The Fedlex or silgeneve article, or the decision's original. */
  url: string;
  stance: DecisionStance | null;
  /** Article number and act of a statute ("" for a decision). */
  article: string;
  act: string;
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

/**
 * The official site an article's link opens, by its URL: silgeneve for a
 * Geneva act, else Fedlex. Names, the same in every language.
 */
export function statuteSite(url: string): string {
  if (url.startsWith("https://silgeneve.ch/")) return "SILGENEVE";
  let host: string;
  try {
    host = new URL(url).hostname;
  } catch {
    return "Fedlex";
  }
  // A canton's collection by its site; federal law is Fedlex's.
  return host && !host.endsWith("fedlex.admin.ch")
    ? host.replace(/^www\./, "")
    : "Fedlex";
}

/** The readable reference of a statute: its label, else `article act`. */
export function statuteLabel(basis: MemoLegalBasis): string {
  return (
    basis.label ||
    [basis.article && `Art. ${basis.article}`, basis.act]
      .filter(Boolean)
      .join(" ")
  );
}

/** The readable reference of a decision: its citation, else its key. */
export function decisionLabel(decision: MemoCaseLaw): string {
  return decision.citation || decision.record_key || decision.court;
}

/** Index every statute and decision the memo cites by its id. */
export function buildCitationIndex(
  memo: ResearchMemo,
): Map<string, CitationTarget> {
  const labels = memoLabels(memo.language);
  const index = new Map<string, CitationTarget>();
  for (const basis of memo.legal_bases) {
    if (!basis.id) continue;
    const label = statuteLabel(basis);
    index.set(basis.id, {
      id: basis.id,
      kind: "statute",
      label,
      detail: basis.heading ? `${label} — ${basis.heading}` : label,
      // The cited paragraph or letter: the issues list the article alone.
      excerpt: shorten(
        statuteExcerpt(basis).cited || markdownToText(basis.relevance),
      ),
      quote: "",
      pinpoint: "",
      passagePath: "",
      url: basis.url,
      stance: null,
      article: basis.article,
      act: basis.act,
    });
  }
  for (const decision of memo.case_law) {
    if (!decision.id) continue;
    const label = decisionLabel(decision);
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
      article: "",
      act: "",
    });
  }
  return index;
}

/** How far back a sentence is searched for the reference a marker repeats. */
const REDUNDANT_WINDOW = 120;

function normalizeReference(text: string): string {
  return text
    .replace(/[\u00a0\u202f]/g, " ")
    .replace(/\b(?:BGE|DTF)\b/g, "ATF")
    .replace(/\s+/g, " ")
    .toLowerCase()
    .trim();
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Whether the sentence already names what the marker cites, just before it
 * (« ATF 142 IV 245 [S3] », « art. 429 CPP [L2] »): the marker then adds
 * nothing to read, and the Word file and the copied text leave it out.
 */
export function citationIsRedundant(
  target: Pick<CitationTarget, "kind" | "label" | "article" | "act">,
  before: string,
): boolean {
  const window = normalizeReference(before.slice(-REDUNDANT_WINDOW));
  if (!window) return false;
  if (target.kind === "statute" && target.article) {
    const act = target.act
      ? `[^;]{0,40}?\\b${escapeRegExp(target.act.toLowerCase())}(?![\\w])`
      : "";
    return new RegExp(
      `\\bart\\.?\\s*${escapeRegExp(target.article.toLowerCase())}(?![\\w])${act}`,
    ).test(window);
  }
  const label = normalizeReference(target.label);
  // « ATF 142 IV 245 » does not name « ATF 142 IV 24 ».
  return (
    label.length > 0 &&
    new RegExp(`(?<![\\p{L}\\p{N}])${escapeRegExp(label)}(?![\\p{L}\\p{N}])`, "u").test(
      window,
    )
  );
}

/**
 * A marker in plain text: the references it cites, in parentheses, minus
 * those the sentence already names (« … ATF 142 IV 245 » — not « ATF 142 IV
 * 245 [ATF 142 IV 245] »). Unknown ids are left out.
 */
export function citationText(
  ids: string[],
  before: string,
  index: ReadonlyMap<string, CitationTarget>,
): string {
  const labels = [
    ...new Set(
      ids
        .map((id) => index.get(id))
        .filter((target): target is CitationTarget => target !== undefined)
        .filter((target) => !citationIsRedundant(target, before))
        .map((target) => target.label),
    ),
  ];
  if (!labels.length) return "";
  // The space before the marker, if any, stays in the text.
  const space = before === "" || /\s$/.test(before) ? "" : " ";
  return `${space}(${labels.join("; ")})`;
}

/** Issue id (`I2`) → its number in the memo, as the analysis shows it. */
export function issueNumberMap(memo: ResearchMemo): Map<string, number> {
  const numbers = new Map<string, number>();
  memo.issues.forEach((issue, position) => {
    if (issue.id && !numbers.has(issue.id)) numbers.set(issue.id, position + 1);
  });
  return numbers;
}

/** `[L1] [L2]`: two markers side by side, merged into one. */
const ADJACENT_MARKERS =
  /(\[\s*[LS]\d+(?:\s*[,;]\s*[LS]\d+)*)\s*\]\s*\[\s*(?=[LS]\d+(?:\s*[,;]\s*[LS]\d+)*\s*\])/g;

/**
 * Text written for the engine, put in a lawyer's words: source keys
 * (`chambre_penale`) become court names, issue ids (`I3`) « question 3 »,
 * and doubled guillemets are merged. URLs are left as they are.
 */
export function cleanMemoText(
  text: string,
  sourceLabels: ReadonlyMap<string, string>,
  issueNumbers: ReadonlyMap<string, number>,
  labels: MemoLabels,
): string {
  if (!text) return text;
  let out = text.replace(/«\s*«/g, "«").replace(/»\s*»/g, "»");
  // `[S1] [S2]` → `[S1, S2]`: one parenthesis, not two.
  for (let previous = ""; previous !== out; ) {
    previous = out;
    out = out.replace(ADJACENT_MARKERS, "$1, ");
  }
  out = out.replace(
    /(https?:\/\/\S+)|(?<![\w/.-])([a-z][a-z0-9]*(?:_[a-z0-9]+)*)(?![\w/-])/g,
    (match, url: string | undefined, key: string | undefined) =>
      url || !key ? match : (sourceLabels.get(key) ?? match),
  );
  if (issueNumbers.size === 0) return out;
  const number = (id: string) => issueNumbers.get(id);
  if (labels.locale.startsWith("fr")) {
    out = out.replace(/\bl['’]issue\s+(I\d+)\b/g, (match, id: string) =>
      number(id) ? `la question ${number(id)}` : match,
    );
  }
  out = out.replace(
    /\b(questions?|issues?|Fragen?|Rechtsfragen?|questioni|questione)\s+(I\d+)\b/gi,
    (match, word: string, id: string) =>
      number(id) ? `${word} ${number(id)}` : match,
  );
  return out.replace(/\b(I\d+)\b/g, (match, id: string) =>
    number(id) ? fill(labels.issueInText, { n: number(id) ?? "" }) : match,
  );
}

/** A note that lists source keys (« Aucune décision trouvée dans : a, b, … »). */
export interface SourceListNote {
  prefix: string;
  keys: string[];
}

/** The note's prefix and keys, or null when the text is not such a list. */
export function sourceListNote(text: string): SourceListNote | null {
  const match = /^([\s\S]*?)\s*:\s*([\s\S]+?)\.?\s*$/.exec(text);
  if (!match) return null;
  const tokens = match[2].split(/\s*,\s*/).filter(Boolean);
  const keys = tokens.filter((token) => /^[a-z][a-z0-9_]*$/.test(token));
  if (tokens.length < 3 || keys.length < tokens.length * 0.8) return null;
  return { prefix: match[1], keys };
}

/**
 * Leading numbering the engine sometimes writes itself (« 1. … »), dropped
 * where the page and the Word file number the items (no « 1. 1. »).
 */
export function stripNumbering(text: string): string {
  return text.replace(/^\s*\d{1,2}[.)]\s+/, "");
}

/** Normalised text for de-duplicating items written twice. */
function dedupeKey(text: string): string {
  return text
    .replace(/\[[^\]]*\]/g, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}

/** Items in order, those already listed (same words) left out. */
export function dedupe<T>(items: T[], text: (item: T) => string): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    const key = dedupeKey(text(item));
    if (!key || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

const MARKERS = /\[\s*([LS]\d+(?:\s*[,;]\s*[LS]\d+)*)\s*\](?!\()/g;

/** Ids cited by `[L1]` / `[S1]` markers in a text. */
export function markerIds(text: string): string[] {
  const ids: string[] = [];
  for (const match of text.matchAll(MARKERS)) {
    ids.push(...match[1].split(/\s*[,;]\s*/).map((id) => id.trim()));
  }
  return ids;
}

/**
 * A text without its `[L…]`/`[S…]` markers: page 1's tables show no
 * sources (the answer above them and the body cite them). The space a
 * marker leaves before the punctuation goes; French keeps a space before
 * « : » and « ; ».
 */
export function bareText(text: string, labels: MemoLabels): string {
  return text
    .replace(MARKERS, "")
    .replace(
      labels.locale.startsWith("fr") ? /[ \t]+([.,])/g : /[ \t]+([.,;:])/g,
      "$1",
    )
    .replace(/(?<=\S)[ \t]{2,}(?=\S)/g, " ")
    .trim();
}

/** Citations of an item that its text does not already mark. */
export function extraCitations(ids: string[], ...texts: string[]): string[] {
  const marked = new Set(texts.flatMap(markerIds));
  return ids.filter((id) => !marked.has(id));
}

/**
 * The sources of an item: its `citations`, then the `[L…]`/`[S…]` markers
 * of its texts, without repeats.
 */
export function itemSources(citations: string[], ...texts: string[]): string[] {
  return [...new Set([...citations, ...texts.flatMap(markerIds)])];
}

/** The sources of an issue: its citations, the markers of its analysis and conclusion. */
export function issueSources(
  issue: Pick<MemoIssue, "citations" | "analysis" | "conclusion">,
): string[] {
  return itemSources(issue.citations, issue.analysis, issue.conclusion);
}

/** Whether two actions are the same step: the key of {@link dedupe}, numbering aside. */
function sameAction(a: string, b: string): boolean {
  return dedupeKey(stripNumbering(a)) === dedupeKey(stripNumbering(b));
}

/**
 * Every text of the memo's body (page 1 and sections 8–15), for the marker
 * counts of the verification line and the citations of the body.
 */
export function bodyTexts(memo: ResearchMemo): string[] {
  const a = memo.assessment;
  const calc = memo.amounts.calculation;
  const prep = memo.court_preparation;
  return [
    memo.short_answer,
    ...(a?.scenarios ?? []).flatMap((s) => [
      s.condition,
      s.outcome,
      s.amount_range,
    ]),
    a?.chances?.reason ?? "",
    a?.confidence?.reason ?? "",
    a?.next_action?.action ?? "",
    a?.next_action?.deadline ?? "",
    ...memo.next_steps.flatMap((s) => [
      s.action,
      s.deadline,
      s.deadline_short,
      s.trigger,
      s.authority,
    ]),
    calc?.text ?? "",
    calc?.reason ?? "",
    ...(calc?.components ?? []).flatMap((c) => [c.label, c.basis]),
    calc?.interest ?? "",
    memo.amounts.summary,
    ...memo.amounts.items.flatMap((i) => [i.label, i.value, i.basis]),
    memo.facts.summary,
    ...memo.facts.established,
    ...memo.facts.assumptions,
    ...memo.facts.missing_facts,
    ...memo.issues.flatMap((i) => [i.question, i.analysis, i.conclusion]),
    ...memo.arguments.for.map((arg) => arg.text),
    ...memo.arguments.against.map((arg) => arg.text),
    ...memo.risks,
    ...memo.procedure.flatMap((s) => [
      s.step,
      s.details,
      s.deadline,
      s.deadline_short,
      s.trigger,
      s.authority,
    ]),
    ...memo.to_complete.flatMap((t) => [
      t.theme,
      t.stakes,
      ...t.questions,
      ...t.documents,
    ]),
    ...prep.evidence,
    ...prep.checklist,
    ...prep.client_questions,
    ...prep.pleading_outline,
    ...memo.conclusions,
    memo.draft?.title ?? "",
    ...(memo.draft?.outline ?? []),
    ...memo.gaps,
  ].filter(Boolean);
}

/** Every source the calculation cites: its own, its components', its rates'. */
function calculationCitations(calc: AmountCalculation | null): string[] {
  if (!calc) return [];
  const rates = [calc.rate, calc.low_rate];
  return [
    ...calc.citations,
    ...calc.components.flatMap((c) => {
      rates.push(c.rate, c.low_rate);
      return c.citations;
    }),
    ...rates.flatMap((rate) => rate?.citations ?? []),
  ];
}

/** Ids the memo's body cites, by marker or in a `citations` list. */
export function bodyCitationIds(memo: ResearchMemo): Set<string> {
  const a = memo.assessment;
  return new Set([
    ...bodyTexts(memo).flatMap(markerIds),
    ...(a?.scenarios ?? []).flatMap((s) => s.citations),
    ...(a?.next_action?.citations ?? []),
    ...memo.next_steps.flatMap((s) => s.citations),
    ...calculationCitations(memo.amounts.calculation),
    ...memo.amounts.items.flatMap((i) => i.citations),
    ...memo.issues.flatMap((i) => i.citations),
    ...memo.arguments.for.flatMap((arg) => arg.citations),
    ...memo.arguments.against.flatMap((arg) => arg.citations),
    ...memo.procedure.flatMap((s) => s.citations),
  ]);
}

/**
 * The newest statute version the memo's articles were read in
 * (`?version=20250401` on their Fedlex links), as `2025-04-01`; "" if none.
 */
export function lawAsOf(memo: ResearchMemo): string {
  const versions = memo.legal_bases
    .map((basis) => /[?&]version=(\d{8})\b/.exec(basis.url)?.[1] ?? "")
    .filter(Boolean)
    .sort();
  const latest = versions[versions.length - 1];
  return latest
    ? `${latest.slice(0, 4)}-${latest.slice(4, 6)}-${latest.slice(6, 8)}`
    : "";
}

/** Everything the sections need: labels, citations, text cleaning. */
export interface MemoContext {
  memo: ResearchMemo;
  labels: MemoLabels;
  index: Map<string, CitationTarget>;
  issueNumbers: Map<string, number>;
  sourceLabels: ReadonlyMap<string, string>;
  /** {@link cleanMemoText} with this memo's sources and issues. */
  clean: (text: string) => string;
}

export function memoContext(
  memo: ResearchMemo,
  sourceLabels: ReadonlyMap<string, string> = new Map(),
): MemoContext {
  const labels = memoLabels(memo.language);
  const issueNumbers = issueNumberMap(memo);
  return {
    memo,
    labels,
    index: buildCitationIndex(memo),
    issueNumbers,
    sourceLabels,
    clean: (text) => cleanMemoText(text, sourceLabels, issueNumbers, labels),
  };
}

/* ------------------------------------------------------------------ */
/* Header                                                               */
/* ------------------------------------------------------------------ */

/**
 * The header line under the title: forum canton, date of the research, law
 * in force at (in the memo language).
 */
export function headerFacts(
  memo: ResearchMemo,
  createdAt: string | null | undefined,
): string[] {
  const labels = memoLabels(memo.language);
  const canton = memo.search_trace.forum_canton;
  const asOf = lawAsOf(memo);
  return [
    canton
      ? `${labels.forumCanton}${labels.colon}${cantonName(canton, labels)}`
      : "",
    createdAt
      ? fill(labels.researchDate, { date: formatMemoDate(createdAt, labels) })
      : "",
    asOf ? fill(labels.lawAsOf, { date: formatMemoDate(asOf, labels) }) : "",
  ].filter(Boolean);
}

/* ------------------------------------------------------------------ */
/* Page 1 — L'essentiel                                                 */
/* ------------------------------------------------------------------ */

/** At most this many scenarios show before « show all »; page 1 lists this many to-dos. */
export const ESSENTIAL_SCENARIOS = 3;
export const ESSENTIAL_TODO = 3;

/** One row of « À faire » (next steps, or the older single next action). */
export interface TodoRow {
  action: string;
  deadline: string;
  /** The time limit alone (« 10 jours »); "" when the memo has none. */
  deadline_short: string;
  trigger: string;
  authority: string;
  /** Missing the deadline loses a right: the row comes first and stands out. */
  forfeiture: boolean;
  citations: string[];
}

/**
 * « À faire »: the memo's next steps, in the order the engine gives them
 * (what can be done now first, then the deadlines that forfeit a right).
 * Older memos have a single next action: it comes first, followed by
 * the procedure steps that carry a deadline, so a deadline that forfeits a
 * right still shows on page 1.
 */
export function todoRows(memo: ResearchMemo): TodoRow[] {
  if (memo.next_steps.length) {
    return memo.next_steps;
  }
  const next = memo.assessment?.next_action;
  const rows: TodoRow[] = next?.action
    ? [
        {
          ...next,
          deadline_short: "",
          trigger: "",
          authority: "",
          forfeiture: false,
        },
      ]
    : [];
  for (const step of memo.procedure) {
    if (!step.deadline || !step.step) continue;
    if (rows.some((row) => sameAction(row.action, step.step))) continue;
    rows.push({
      action: stripNumbering(step.step),
      deadline: step.deadline,
      deadline_short: step.deadline_short,
      trigger: step.trigger,
      authority: step.authority,
      forfeiture: false,
      citations: step.citations,
    });
  }
  return rows;
}

/** The deadline a short table shows: `deadline_short`, else `deadline`. */
export function shortDeadline(
  step: Pick<TodoRow, "deadline" | "deadline_short">,
): string {
  return step.deadline_short || step.deadline;
}

/** The words of four letters or more of texts, markers left out, lowercased. */
function contentWords(...texts: string[]): Set<string> {
  const words = new Set<string>();
  for (const text of texts) {
    for (const match of text
      .replace(MARKERS, " ")
      .toLowerCase()
      .matchAll(/\p{L}{4,}/gu)) {
      words.add(match[0]);
    }
  }
  return words;
}

const NUMBER_WORDS: Record<string, number> = Object.fromEntries(
  (
    [
      [2, "deux zwei zweier due two"],
      [3, "trois drei dreier tre three"],
      [4, "quatre vier quattro four"],
      [5, "cinq fünf cinque five"],
      [6, "six sechs sei"],
      [7, "sept sieben sette seven"],
      [8, "huit acht otto eight"],
      [9, "neuf neun nove nine"],
      [10, "dix zehn dieci ten"],
      [12, "douze zwölf dodici twelve"],
      [14, "quatorze vierzehn quattordici fourteen"],
      [15, "quinze fünfzehn quindici fifteen"],
      [20, "vingt zwanzig venti twenty"],
      [30, "trente dreissig dreißig trenta thirty"],
      [60, "soixante sechzig sessanta sixty"],
      [90, "neunzig novanta ninety"],
    ] as const
  ).flatMap(([value, words]) =>
    words.split(" ").map((word) => [word, value] as const),
  ),
);
/** A number written in words, before a unit of time (« dix jours »). */
const WRITTEN_DURATION =
  /(\p{L}+)\s+(?=(?:jours?|mois|semaines?|ans?|années?|tagen?|tage|monaten?|monate|wochen?|jahren?|jahre|giorn[oi]|mes[ei]|settiman[ae]|ann[oi]|days?|months?|weeks?|years?)(?!\p{L}))/gu;

/** The figures of texts, markers left out: digits, and durations in words. */
function figuresOf(...texts: string[]): Set<string> {
  const figures = new Set<string>();
  for (const text of texts) {
    const bare = text.replace(MARKERS, " ").toLowerCase();
    for (const match of bare.matchAll(/\d+/g)) figures.add(match[0]);
    for (const match of bare.matchAll(WRITTEN_DURATION)) {
      const value = NUMBER_WORDS[match[1]];
      if (value !== undefined) figures.add(String(value));
    }
  }
  return figures;
}

type StepTexts = Pick<
  MemoProcedureStep,
  "step" | "details" | "deadline" | "deadline_short"
> &
  Partial<Pick<MemoProcedureStep, "trigger" | "authority">>;
type NextTexts = Pick<TodoRow, "action" | "deadline" | "deadline_short"> &
  Partial<Pick<TodoRow, "trigger" | "authority">>;

/**
 * Whether a procedure step leaves out nothing a lawyer needs of a next
 * step: every figure of its action and time limit is among the step's
 * (« 30 jours » is never said by a step of « 10 jours »), and its starting
 * point and authority, when it has them, are given by the step too. As the
 * report's `says_as_much`.
 */
function saysAsMuch(
  step: StepTexts,
  next: NextTexts,
): boolean {
  const known = figuresOf(
    step.step,
    step.details,
    step.deadline,
    step.deadline_short,
  );
  const figures = figuresOf(next.action, next.deadline, next.deadline_short);
  return (
    [...figures].every((figure) => known.has(figure)) &&
    (!next.trigger || Boolean(step.trigger)) &&
    (!next.authority || Boolean(step.authority))
  );
}

/** Share of a next step's words a procedure step must hold to cover it. */
export const COVERED_BY_STEP = 0.5;
/** Fewest words a next step shares with the procedure step covering it. */
export const COVERED_BY_STEP_MIN_WORDS = 3;

/**
 * Whether a procedure step already covers a next step: at least three, and
 * at least half, of the words of four letters or more of the next step's
 * action and deadline are among one step's (its title, details and
 * deadline). G1 research 13 listed « Obtenir les décisions et leurs
 * notifications » under the step « Contrôler le stade et les
 * notifications », both on art. 396 and 399 CPP. The floor of three keeps a
 * short next step (« Réunir les pièces », « sans délai ») that shares two
 * common words with a step. A step with another figure, or without the next
 * step's starting point or authority, never covers it ({@link saysAsMuch}).
 * The Word export applies the same rule
 * (`report.covered_by_step`).
 */
export function coveredByStep(
  next: NextTexts,
  steps: StepTexts[],
): boolean {
  const words = contentWords(next.action, next.deadline, next.deadline_short);
  if (words.size === 0) return false;
  return steps.some((step) => {
    const covering = contentWords(
      step.step,
      step.details,
      step.deadline,
      step.deadline_short,
    );
    let shared = 0;
    for (const word of words) if (covering.has(word)) shared += 1;
    return (
      saysAsMuch(step, next) &&
      shared >= COVERED_BY_STEP_MIN_WORDS &&
      shared / words.size >= COVERED_BY_STEP
    );
  });
}

/**
 * Page 1's « À faire » and « Autres actions »: the first three rows of
 * {@link todoRows}; and every row, page 1's included, but those a procedure
 * step says as fully, by the same action or most of its words
 * ({@link coveredByStep}: that table already has it), so « Procédure et délais » holds every time limit,
 * starting point and authority once. A step that forfeits a right and is not
 * on page 1 always stays: nothing else flags it.
 */
export function essentialTodo(memo: ResearchMemo): {
  rows: TodoRow[];
  otherActions: TodoRow[];
} {
  const all = todoRows(memo);
  return {
    rows: all.slice(0, ESSENTIAL_TODO),
    otherActions: all.filter(
      (row, position) =>
        (row.forfeiture && position >= ESSENTIAL_TODO) ||
        (!memo.procedure.some(
          (step) => sameAction(step.step, row.action) && saysAsMuch(step, row),
        ) &&
          !coveredByStep(row, memo.procedure)),
    ),
  };
}

/**
 * Whether the memo has « Procédure et délais »: procedure steps, or next
 * steps (older memos: a next action) that are not one of them. Page 1 and a
 * procedure issue point to it only then.
 */
export function hasProcedureSection(memo: ResearchMemo): boolean {
  return (
    memo.procedure.length > 0 || essentialTodo(memo).otherActions.length > 0
  );
}

/** Amount items page 1 shows when the memo has no checked calculation. */
export const ESSENTIAL_AMOUNT_ITEMS = 3;

/**
 * « Montant » on page 1: the checked calculation; for older memos, the
 * first lines of the calculation table (each with its basis and sources).
 */
export function essentialAmount(
  memo: ResearchMemo,
):
  | { kind: "calculation"; calculation: AmountCalculation }
  | { kind: "items"; items: ResearchMemo["amounts"]["items"] }
  | null {
  if (memo.amounts.calculation) {
    return { kind: "calculation", calculation: memo.amounts.calculation };
  }
  const items = memo.amounts.items
    .filter((item) => item.value)
    .slice(0, ESSENTIAL_AMOUNT_ITEMS);
  return items.length ? { kind: "items", items } : null;
}

/** The verification line of page 1, and whether it may show as all clear. */
export interface VerificationLine {
  state: "unavailable" | "verified" | "attention" | "incomplete";
  parts: string[];
}

/** The number (or range) a figure ends with: `11'200`, `0–33'600`. */
const FIGURE_TAIL = /(\d[\d'’.,]*(?:\s*[–-]\s*\d[\d'’.,]*)?)$/;

/** What a marked figure is: its last number, else its last three words. */
function figureKey(before: string): string {
  const text = before
    .replace(/(\s*\[[^\]]*\])+\s*$/, "")
    .replace(/[*_]/g, "")
    .trim();
  const tail = FIGURE_TAIL.exec(text)?.[1];
  if (tail) {
    return tail
      .replace(/[\s'’]/g, "")
      .replace(/–/g, "-")
      .replace(/[.,]$/, "");
  }
  return text.toLowerCase().split(/\s+/).slice(-3).join(" ");
}

/**
 * How many distinct figures a marker flags (older memos): an amount the
 * answer, the calculation and a scenario all repeat is one figure to check.
 */
function countFigures(texts: string[], marker: string): number {
  const keys = new Set<string>();
  for (const text of texts) {
    let at = text.indexOf(marker);
    while (at !== -1) {
      keys.add(figureKey(text.slice(Math.max(0, at - 80), at)));
      at = text.indexOf(marker, at + marker.length);
    }
  }
  return keys.size;
}

type RemovalKind = keyof MemoLabels["removedKinds"];
type UnverifiedKind = "figure" | "rate" | "deadline" | "calculation";

/** The verifier's messages of one table as patterns, per kind. */
function messagePatterns<K extends string>(
  messages: typeof VERIFIER_REMOVALS,
  language: string,
): Array<{ kind: K; pattern: RegExp }> {
  const code = memoLanguage(language);
  return Object.entries(messages).flatMap(([kind, templates]) =>
    Object.values(templates).map((byLanguage) => ({
      kind: kind as K,
      pattern: new RegExp(
        `^${byLanguage[code]
          .split(/\{\w+\}/)
          .map(escapeRegExp)
          .join("[\\s\\S]+?")}$`,
      ),
    })),
  );
}

function countWarnings<K extends string>(
  memo: ResearchMemo,
  messages: typeof VERIFIER_REMOVALS,
): Partial<Record<K, number>> {
  const patterns = messagePatterns<K>(messages, memo.language);
  const counts: Partial<Record<K, number>> = {};
  for (const warning of memo.verification?.warnings ?? []) {
    const match = patterns.find(({ pattern }) => pattern.test(warning.trim()));
    if (match) counts[match.kind] = (counts[match.kind] ?? 0) + 1;
  }
  return counts;
}

/**
 * The verifier's remarks: `act`, what a lawyer has to check or know, first
 * the figures and deadlines without a source, last what was removed; and
 * `technical`, the engine's own workings (`VERIFIER_TECHNICAL`). A message
 * is recognised by its template, never by its words, so one this page does
 * not know is something to act on.
 */
export function verificationWarnings(memo: ResearchMemo): {
  act: string[];
  technical: string[];
} {
  const matcher = (messages: typeof VERIFIER_REMOVALS) => {
    const patterns = messagePatterns(messages, memo.language);
    return (warning: string) =>
      patterns.some(({ pattern }) => pattern.test(warning.trim()));
  };
  const isTechnical = matcher(VERIFIER_TECHNICAL);
  const isUnverified = matcher(VERIFIER_UNVERIFIED);
  const isRemoval = matcher(VERIFIER_REMOVALS);
  const rank = (warning: string) =>
    isUnverified(warning) ? 0 : isRemoval(warning) ? 2 : 1;
  const warnings = memo.verification?.warnings ?? [];
  return {
    act: warnings
      .filter((warning) => !isTechnical(warning))
      .sort((a, b) => rank(a) - rank(b)),
    technical: warnings.filter(isTechnical),
  };
}

/** How many amounts, pinpoints, quotes… the verifier removed (from its warnings). */
export function removalCounts(
  memo: ResearchMemo,
): Partial<Record<RemovalKind, number>> {
  return countWarnings<RemovalKind>(memo, VERIFIER_REMOVALS);
}

function sum(values: Array<number | undefined>): number {
  return values.reduce<number>((total, value) => total + (value ?? 0), 0);
}

/**
 * Page 1's line on verification, in plain words: what was found word for
 * word, what the verifier removed because the source did not contain it, and
 * what is left to check (figures marked unverified, references not found,
 * sentences without a source). It may show as all clear only when nothing
 * was removed and nothing is left to check.
 */
export function verificationLine(memo: ResearchMemo): VerificationLine {
  const labels = memoLabels(memo.language);
  const v = memo.verification;
  if (!v)
    return { state: "unavailable", parts: [labels.verificationUnavailable] };
  const texts = bodyTexts(memo);
  const quotes =
    v.quotes_total === 0
      ? labels.noQuotes
      : v.quotes_verified >= v.quotes_total
        ? plural(labels.quotesFound, v.quotes_verified, labels)
        : fill(labels.quotesPartial, {
            verified: v.quotes_verified,
            total: v.quotes_total,
          });
  const removedCounts = removalCounts(memo);
  const removed = (Object.keys(labels.removedKinds) as RemovalKind[])
    .filter((kind) => removedCounts[kind])
    .map((kind) =>
      plural(labels.removedKinds[kind], removedCounts[kind] ?? 0, labels),
    );
  // The engine's count (v2 memos) covers what the messages do not name.
  const removedRest = (v.removed ?? 0) - sum(Object.values(removedCounts));
  if (removedRest > 0) {
    removed.push(
      plural(
        removed.length ? labels.removedOther : labels.removedItems,
        removedRest,
        labels,
      ),
    );
  }
  const toVerifyCounts: Partial<
    Record<keyof MemoLabels["toVerifyKinds"], number>
  > = {};
  if (v.unverified === null) {
    // Older memos marked unverified figures in the text itself.
    toVerifyCounts.amount = countFigures(
      texts,
      labels.unverifiedMarkers.amount,
    );
    toVerifyCounts.duration = countFigures(
      texts,
      labels.unverifiedMarkers.duration,
    );
    toVerifyCounts.deadline = countFigures(
      texts,
      labels.unverifiedMarkers.deadline,
    );
  } else {
    const found = countWarnings<UnverifiedKind>(memo, VERIFIER_UNVERIFIED);
    toVerifyCounts.figure = found.figure ?? 0;
    toVerifyCounts.rate = found.rate ?? 0;
    toVerifyCounts.deadline = found.deadline ?? 0;
    // An undetermined calculation is said on the « Montant » line itself.
    const rest = v.unverified - sum(Object.values(found));
    if (rest > 0)
      toVerifyCounts[sum(Object.values(found)) ? "other" : "point"] = rest;
  }
  toVerifyCounts.citation = Math.max(
    0,
    v.citations_total - v.citations_verified,
  );
  toVerifyCounts.unsupported = v.unsupported_statements.length;
  const toVerify = (
    Object.keys(toVerifyCounts) as Array<keyof typeof toVerifyCounts>
  )
    .filter((kind) => (toVerifyCounts[kind] ?? 0) > 0)
    .map((kind) =>
      plural(labels.toVerifyKinds[kind], toVerifyCounts[kind] ?? 0, labels),
    );
  const parts = [
    quotes,
    removed.length
      ? `${labels.removedLead}${labels.colon}${removed.join(", ")}`
      : "",
    toVerify.length
      ? `${labels.toVerifyLead}${labels.colon}${toVerify.join(", ")}`
      : "",
  ].filter(Boolean);
  const state =
    removed.length || toVerify.length || (v.unverified ?? 0) > 0
      ? "attention"
      : verificationState(v) === "verified"
        ? "verified"
        : "incomplete";
  return { state, parts };
}

/* ------------------------------------------------------------------ */
/* Body                                                                 */
/* ------------------------------------------------------------------ */

/** Share of a summary's words a question must contain to make it redundant. */
const SUMMARY_OVERLAP = 0.5;

function words(text: string): string[] {
  return (text.toLowerCase().match(/\p{L}{4,}/gu) ?? []) as string[];
}

/**
 * « Faits : établi et à démontrer »: first the facts the question
 * establishes, then what the lawyer must still obtain. With `to_complete`,
 * one entry per theme (the claim it decides, its questions, then its
 * documents); without, one entry without a theme: the missing facts and
 * client questions, then the evidence and the checklist, each without
 * repeats. Then the assumptions, and the facts summary only when it adds
 * facts the question did not state.
 */
export function toCompleteSection(
  memo: ResearchMemo,
  question: string,
): {
  established: string[];
  /** `theme` "" for the entry an older memo's lists make. */
  entries: MemoToComplete[];
  assumptions: string[];
  factsSummary: string;
} {
  const summaryWords = words(memo.facts.summary);
  const questionWords = new Set(words(question));
  const known = summaryWords.filter((word) => questionWords.has(word)).length;
  const addsFacts =
    summaryWords.length > 0 &&
    (!question || known / summaryWords.length < SUMMARY_OVERLAP);
  const prep = memo.court_preparation;
  const lists = {
    theme: "",
    stakes: "",
    questions: dedupe(
      [...memo.facts.missing_facts, ...prep.client_questions],
      (item) => item,
    ),
    documents: dedupe([...prep.evidence, ...prep.checklist], (item) => item),
  };
  return {
    established: memo.facts.established,
    entries: memo.to_complete.length
      ? memo.to_complete
      : lists.questions.length || lists.documents.length
        ? [lists]
        : [],
    assumptions: memo.facts.assumptions,
    factsSummary: addsFacts ? memo.facts.summary : "",
  };
}

/** Comparables shown in the body (the rest are in the appendix). */
export const BODY_COMPARABLES = 5;

/** A decision's court with its canton when the name does not say it. */
export function courtWithCanton(
  court: string,
  canton: string,
  labels: MemoLabels,
): string {
  if (!canton || canton.toUpperCase() === "CH") return court;
  const name = cantonName(canton, labels);
  if (!court) return name;
  const named =
    court.includes(name) || court.includes(`(${canton.toUpperCase()})`);
  return named ? court : `${court}, ${name}`;
}

/**
 * « autre canton », « ancien droit » (with its reason, `formerLawLabel`): why
 * a comparable is not the forum's practice under the law in force. Its court
 * is a canton's other than the forum (a federal one is no other canton), or
 * its decision applied a former law: CPEN.2011.24, a Neuchâtel award of CHF
 * 200 a day under the former law, is no Geneva tariff. As the report's
 * `comparable_caveats`.
 */
export function comparableCaveats(
  row: Pick<AmountComparable, "source_id" | "canton">,
  memo: ResearchMemo,
  labels: MemoLabels,
): string[] {
  const decision = memo.case_law.find((d) => d.id === row.source_id);
  const forum = memo.search_trace.forum_canton.toUpperCase();
  const canton = (row.canton || decision?.canton || "").toUpperCase();
  const caveats: string[] = [];
  if (
    forum &&
    canton &&
    canton !== forum &&
    canton !== "CH" &&
    (!decision || decision.level === "cantonal")
  ) {
    caveats.push(labels.otherCanton);
  }
  if (decision?.former_law) caveats.push(formerLawLabel(decision, labels));
  return caveats;
}

/**
 * The court of a comparable with its canton, then its caveats
 * (`comparableCaveats`): « Tribunal cantonal, Neuchâtel — autre canton,
 * ancien droit ».
 */
export function comparableCourt(
  row: Pick<AmountComparable, "source_id" | "canton" | "court">,
  memo: ResearchMemo,
  labels: MemoLabels,
): string {
  const decision = memo.case_law.find((d) => d.id === row.source_id);
  const court = courtWithCanton(
    row.court,
    row.canton || (decision?.canton ?? ""),
    labels,
  );
  const caveats = comparableCaveats(row, memo, labels);
  return caveats.length ? `${court} \u2014 ${caveats.join(", ")}` : court;
}

/*
 * The article, paragraph and letter of a legal basis (« art. 429 al. 1 let. c
 * CPP », « Art. 429 Abs. 1 lit. c StPO », « art. 429 cpv. 1 lett. c CPP »).
 * The act is not compared: its abbreviation depends on the language.
 */
const BASIS_ARTICLE = /\b(?:art|article|artikel|articolo)s?\.?\s*(\d+[a-z]*)/i;
const BASIS_PARAGRAPH = /\b(?:al|abs|cpv|para|par)\.?\s*(\d+)/i;
const BASIS_LETTER = /\b(?:lett|let|lit)\.?\s*([a-z])\b/i;

/**
 * Durations within this factor of the client's are comparable (68 to 274
 * days for 137), as the engine's `COMPARABLE_DAYS_FACTOR`.
 */
export const COMPARABLE_FACTOR = 2;

/**
 * The article, paragraph and letter ("" when not named) of the first
 * provision a basis names; null without an article.
 */
export function basisParts(basis: string): [string, string, string] | null {
  const article = BASIS_ARTICLE.exec(basis);
  if (!article) return null;
  let rest = basis.slice(article.index + article[0].length);
  const following = BASIS_ARTICLE.exec(rest);
  if (following) rest = rest.slice(0, following.index);
  return [
    article[1].toLowerCase(),
    BASIS_PARAGRAPH.exec(rest)?.[1] ?? "",
    BASIS_LETTER.exec(rest)?.[1].toLowerCase() ?? "",
  ];
}

/**
 * How well an amount's basis fits a calculation line's: 0 the same
 * provision; 1 a basis unknown on either side, or the same article named
 * less precisely; 2 another provision (another article, or another
 * paragraph or letter: « let. a », the defence costs, for a line on
 * « let. c », the moral damages).
 */
export function basisMatch(row: string, line: string): number {
  const mine = basisParts(row);
  const theirs = basisParts(line);
  if (!mine || !theirs) return 1;
  if (
    mine[0] !== theirs[0] ||
    [1, 2].some((i) => mine[i] && theirs[i] && mine[i] !== theirs[i])
  ) {
    return 2;
  }
  return mine.every((part, i) => part === theirs[i]) ? 0 : 1;
}

/** One line of the client's calculation, as the comparables are ranked. */
export interface ClientLine {
  basis: string;
  unit: "day" | "month";
  /** Its quantity (days or months); null when unknown. */
  low: number | null;
  high: number | null;
}

/**
 * The client's lines: one per line of the calculation, an older memo's
 * single line from `days` and `basis`.
 */
export function calculationLines(memo: ResearchMemo): ClientLine[] {
  const calc = memo.amounts.calculation;
  if (!calc) return [];
  const lines: ClientLine[] = calc.components.map((line) => ({
    basis: line.basis || calc.basis,
    unit: line.unit,
    low: line.quantity,
    high: line.quantity_high ?? line.quantity,
  }));
  if (lines.length === 0 && (calc.days !== null || calc.basis)) {
    lines.push({
      basis: calc.basis,
      unit: "day",
      low: calc.days,
      high: calc.days,
    });
  }
  return lines;
}

/**
 * The client's heads of claim the comparables are matched to: the
 * calculation's lines, or, without them, one line per amount item whose
 * basis names an article (its quantity unknown). A memo on a dismissal
 * (research 218) had no calculation: its comparables showed an award of
 * unknown basis beside one for an abusive dismissal.
 */
export function clientHeads(memo: ResearchMemo): ClientLine[] {
  const lines = calculationLines(memo);
  if (lines.length > 0) return lines;
  const heads: ClientLine[] = [];
  for (const item of memo.amounts.items) {
    const { basis } = item;
    if (
      !basisParts(basis) ||
      heads.some((head) => basisMatch(basis, head.basis) === 0)
    ) {
      continue;
    }
    heads.push({ basis, unit: "day", low: null, high: null });
  }
  return heads;
}

/** Whether an amount's known basis is one of the heads' provisions. */
function fitsAHead(row: AmountComparable, heads: ClientLine[]): boolean {
  return (
    basisParts(row.basis) !== null &&
    heads.some((head) => basisMatch(row.basis, head.basis) < 2)
  );
}

/**
 * `[basis, duration, distance]` of an amount for a calculation line, each
 * the lower the closer: `basis` is {@link basisMatch}; `duration` 0 when the
 * amount's duration (days, or months for a line in months) is within half to
 * twice the line's quantity, 1 for another, 2 for none; `distance` how far it
 * is from the line's quantity, as a share of it.
 */
export function comparableFit(
  row: AmountComparable,
  line: ClientLine | null,
): [number, number, number] {
  if (!line) {
    return [1, row.days !== null || row.months !== null ? 1 : 2, 0];
  }
  const value = line.unit === "month" ? row.months : row.days;
  const basis = basisMatch(row.basis, line.basis);
  const { low, high } = line;
  if (value === null) return [basis, 2, 0];
  if (!low || high === null) return [basis, 1, 0];
  const inside =
    low / COMPARABLE_FACTOR <= value && value <= high * COMPARABLE_FACTOR;
  const distance =
    low <= value && value <= high
      ? 0
      : Math.min(Math.abs(value - low), Math.abs(value - high));
  return [basis, inside ? 0 : 1, distance / low];
}

function compareKeys(a: number[], b: number[]): number {
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) return a[i] - b[i];
  }
  return 0;
}

/**
 * The comparables of « Chiffrage »: awarded amounts only — claims, costs,
 * fees, VAT and percentages never are comparables — one per decision, at
 * most five. Ranked by their fit to the calculation line they fit best
 * ({@link comparableFit}): the line's basis, then a duration comparable to
 * the client's, then the forum canton, then the closest duration, then the
 * engine's order. Without a calculation, an amount is comparable only when
 * its basis is one of the amount items' ({@link clientHeads}): never a sum
 * for another head of claim. Older memos do not say which amounts were
 * awarded: their
 * amounts stay in the appendix (`unclassified` counts them) rather than show
 * court costs or claims as comparables.
 */
export function bodyComparables(memo: ResearchMemo): {
  rows: AmountComparable[];
  /** Amounts of unknown kind, listed in the appendix only. */
  unclassified: number;
  /** Other amounts in the appendix. */
  more: number;
} {
  const all = memo.amounts.comparables;
  const total = annexAmounts(memo).length;
  if (!all.some((row) => row.kind !== null)) {
    return { rows: [], unclassified: total, more: 0 };
  }
  const forum = memo.search_trace.forum_canton.toUpperCase();
  const cantons = new Map(memo.case_law.map((d) => [d.id, d.canton]));
  const canton = (row: AmountComparable) =>
    (row.canton || cantons.get(row.source_id) || "").toUpperCase();
  const calculated = calculationLines(memo).length > 0;
  const heads = clientHeads(memo);
  const lines: Array<ClientLine | null> = heads.length > 0 ? heads : [null];
  const rank = (row: AmountComparable, position: number): number[] => {
    const [basis, duration, distance] = lines
      .map((line) => comparableFit(row, line))
      .reduce((best, fit) => (compareKeys(fit, best) < 0 ? fit : best));
    const local = forum && canton(row) === forum ? 0 : 1;
    return [basis, duration, local, distance, position];
  };
  const ranked = all
    .map((row, position) => ({ row, key: rank(row, position) }))
    .filter(
      ({ row }) =>
        row.unit !== "percent" &&
        row.kind === "awarded" &&
        (calculated || heads.length === 0 || fitsAHead(row, heads)),
    )
    .sort((a, b) => compareKeys(a.key, b.key));
  const rows: AmountComparable[] = [];
  const seen = new Set<string>();
  for (const { row } of ranked) {
    if (row.source_id && seen.has(row.source_id)) continue;
    seen.add(row.source_id);
    rows.push(row);
    if (rows.length === BODY_COMPARABLES) break;
  }
  return { rows, unclassified: 0, more: total - rows.length };
}

/**
 * The statutes an issue cites (« Textes cités »), in memo order: a marker
 * each on the page, never their text, which is in appendix B.
 */
export function issueProvisions(
  memo: ResearchMemo,
  issue: MemoIssue,
): MemoLegalBasis[] {
  const sources = new Set(issueSources(issue));
  return memo.legal_bases.filter((basis) => basis.id && sources.has(basis.id));
}

/**
 * The issue (its position in `issues`) an argument or a risk goes under: the
 * one sharing the most sources with it, the first in memo order on a tie;
 * null when it shares no source with any issue.
 */
export function closestIssue(
  sources: string[],
  issues: ReadonlyArray<ReadonlySet<string>>,
): number | null {
  const unique = [...new Set(sources)];
  let best: number | null = null;
  let most = 0;
  for (const [position, cited] of issues.entries()) {
    const shared = unique.filter((id) => cited.has(id)).length;
    if (shared > most) {
      most = shared;
      best = position;
    }
  }
  return best;
}

/** What goes under one issue, after its conclusion. */
export interface IssueArguments {
  /** « Pour »: its arguments for the client. */
  for: MemoArgument[];
  /** « Contre »: its arguments against, then its risks, without repeats. */
  against: MemoArgument[];
}

/**
 * The arguments and risks under the issue they share the most sources with
 * ({@link closestIssue}): every argument for and against, and the risks but
 * the first (page 1's main risk). What goes under no issue stays where it
 * was: the arguments for after the issues (`for`), the risks and then the
 * arguments against in « Risques et arguments adverses » (`risks`, left out
 * when empty).
 */
export function issueArguments(memo: ResearchMemo): {
  /** Per issue, in the order of `memo.issues`. */
  issues: IssueArguments[];
  for: MemoArgument[];
  risks: MemoArgument[];
} {
  const issues = memo.issues.map((issue) => new Set(issueSources(issue)));
  const under = (item: MemoArgument) =>
    closestIssue(itemSources(item.citations, item.text), issues);
  const risks = memo.risks
    .slice(1)
    .map((text): MemoArgument => ({ text, citations: [] }));
  const kept = (items: MemoArgument[], position: number | null) =>
    items.filter((item) => under(item) === position);
  const byText = (item: MemoArgument) => item.text;
  return {
    issues: memo.issues.map((_issue, position) => ({
      for: kept(memo.arguments.for, position),
      against: dedupe(
        [...kept(memo.arguments.against, position), ...kept(risks, position)],
        byText,
      ),
    })),
    for: kept(memo.arguments.for, null),
    risks: dedupe(
      [...kept(risks, null), ...kept(memo.arguments.against, null)],
      byText,
    ),
  };
}

/**
 * « Limites de la recherche »: the gaps a lawyer acts on (forum practice
 * missing, cantonal law not covered, an issue left unanalysed), in a
 * lawyer's words. The list of courts that returned nothing is method, not
 * advice: it goes to the method appendix.
 */
export function limitsSection(memo: ResearchMemo): string[] {
  return memo.gaps.filter((gap) => sourceListNote(gap) === null);
}

/**
 * « Projet d'acte »: the drafted conclusions (older memos: the draft
 * outline), and beside them the pleading outline, whichever the memo has.
 */
export function conclusionsSection(
  memo: ResearchMemo,
):
  | { kind: "conclusions"; items: string[]; pleading: string[] }
  | { kind: "draft"; draft: MemoDraft | null; pleading: string[] }
  | null {
  const pleading = memo.court_preparation.pleading_outline;
  if (memo.conclusions.length) {
    return {
      kind: "conclusions",
      items: memo.conclusions.map(stripNumbering),
      pleading,
    };
  }
  if (!memo.draft?.outline.length && !memo.draft?.title && !pleading.length) {
    return null;
  }
  return { kind: "draft", draft: memo.draft, pleading };
}

/**
 * Heading of section 15: « Projet de conclusions » when the conclusions are
 * all it holds, else « Projet d'acte » (conclusions or draft outline, and
 * the pleading outline).
 */
export function conclusionsTitle(
  memo: ResearchMemo,
  labels: MemoLabels,
): string {
  return memo.conclusions.length &&
    !memo.court_preparation.pleading_outline.length
    ? labels.sections.conclusions
    : labels.sections.draft;
}

/** Body sections that have something to show, in order. */
export function presentSections(
  memo: ResearchMemo,
  question: string,
): Array<(typeof MEMO_SECTIONS)[number]> {
  const toComplete = toCompleteSection(memo, question);
  const has: Record<(typeof MEMO_SECTIONS)[number], boolean> = {
    essentials: true,
    analysis: memo.issues.length > 0 || memo.arguments.for.length > 0,
    amounts:
      Boolean(memo.amounts.summary) ||
      memo.amounts.calculation !== null ||
      memo.amounts.items.length > 0 ||
      bodyComparables(memo).rows.length > 0,
    risks: issueArguments(memo).risks.length > 0,
    procedure: hasProcedureSection(memo),
    toComplete:
      toComplete.established.length > 0 ||
      toComplete.entries.length > 0 ||
      toComplete.assumptions.length > 0 ||
      Boolean(toComplete.factsSummary),
    limits: limitsSection(memo).length > 0,
    conclusions: conclusionsSection(memo) !== null,
  };
  return MEMO_SECTIONS.filter((key) => has[key]);
}

/* ------------------------------------------------------------------ */
/* Appendix                                                             */
/* ------------------------------------------------------------------ */

/**
 * Decisions the body cites (cards) and the others consulted (a table). The
 * engine's `cited_in_body` decides when the memo has it.
 */
export function caseLawAnnex(memo: ResearchMemo): {
  cited: MemoCaseLaw[];
  others: MemoCaseLaw[];
} {
  const flagged = memo.case_law.some((d) => d.cited_in_body !== null);
  const ids = flagged ? null : bodyCitationIds(memo);
  const isCited = (d: MemoCaseLaw) =>
    ids ? ids.has(d.id) : d.cited_in_body === true;
  return {
    cited: memo.case_law.filter(isCited),
    others: memo.case_law.filter((d) => !isCited(d)),
  };
}

/**
 * Appendix B: the articles the body cites, in memo order, then the ones the
 * memo lists without citing them (older memos kept what the search found).
 */
export function statutesAnnex(memo: ResearchMemo): {
  cited: MemoLegalBasis[];
  uncited: MemoLegalBasis[];
} {
  const ids = bodyCitationIds(memo);
  return {
    cited: memo.legal_bases.filter((basis) => ids.has(basis.id)),
    uncited: memo.legal_bases.filter((basis) => !ids.has(basis.id)),
  };
}

/**
 * The cited part of an article: the paragraph (and letter) the reference
 * names, the whole text when it names none; `partial` when the article
 * holds more than that.
 */
export function statuteExcerpt(
  basis: Pick<MemoLegalBasis, "text" | "paragraph" | "letter">,
): {
  cited: string;
  partial: boolean;
} {
  const text = basis.text.trim();
  if (!text || !basis.paragraph) return { cited: text, partial: false };
  const paragraphs: Array<{ number: string; text: string }> = [];
  for (const line of text.split(/\n+/)) {
    const match = /^(\d+[a-z]{0,8})\s+/.exec(line.trim());
    if (match || paragraphs.length === 0) {
      paragraphs.push({ number: match?.[1] ?? "", text: line.trim() });
    } else {
      paragraphs[paragraphs.length - 1].text += `\n${line.trim()}`;
    }
  }
  const paragraph = paragraphs.find((p) => p.number === basis.paragraph);
  if (!paragraph) return { cited: text, partial: false };
  let cited = paragraph.text;
  if (basis.letter) cited = letterExcerpt(cited, basis.letter);
  return { cited, partial: cited !== text };
}

/** The paragraph's opening words and the named letter (`c. …`) only. */
function letterExcerpt(paragraph: string, letter: string): string {
  const markers = [...paragraph.matchAll(/(^|[\s:;])([a-z])\.\s/g)].map(
    (m) => ({
      letter: m[2],
      start: (m.index ?? 0) + m[1].length,
    }),
  );
  const first = markers.find((m) => m.letter === "a");
  const own = markers.find((m) => m.letter === letter);
  if (!first || !own) return paragraph;
  const next = markers.find(
    (m) =>
      m.start > own.start &&
      m.letter === String.fromCharCode(letter.charCodeAt(0) + 1),
  );
  const intro = paragraph.slice(0, first.start).trim();
  const body = paragraph.slice(own.start, next ? next.start : undefined).trim();
  return own === first ? `${intro} ${body}` : `${intro} […] ${body}`;
}

/** One row of the complete amounts table. */
export interface AnnexAmountRow {
  sourceId: string;
  court: string;
  year: number | null;
  amount: number;
  currency: string;
  unit: AmountUnit;
  kind: AmountKind | null;
  days: number | null;
  months: number | null;
  dailyRate: number | null;
  basis: string;
  context: string;
}

/**
 * Every amount the memo extracted: the comparables, then the decisions'
 * amounts the comparables do not already list.
 */
export function annexAmounts(memo: ResearchMemo): AnnexAmountRow[] {
  const key = (id: string, amount: number, unit: string, days: number | null) =>
    `${id}|${amount}|${unit}|${days ?? ""}`;
  const rows: AnnexAmountRow[] = memo.amounts.comparables.map((row) => ({
    sourceId: row.source_id,
    court: row.court,
    year: row.year,
    amount: row.amount,
    currency: row.currency,
    unit: row.unit,
    kind: row.kind,
    days: row.days,
    months: row.months,
    dailyRate: row.daily_rate,
    basis: row.basis,
    context: row.context,
  }));
  const listed = new Set(
    rows.map((row) => key(row.sourceId, row.amount, row.unit, row.days)),
  );
  for (const decision of memo.case_law) {
    for (const amount of decision.amounts) {
      const id = key(decision.id, amount.amount, amount.unit, amount.days);
      if (listed.has(id)) continue;
      listed.add(id);
      rows.push({
        sourceId: decision.id,
        court: decision.court,
        year: decision.decision_date
          ? Number(decision.decision_date.slice(0, 4)) || null
          : null,
        amount: amount.amount,
        currency: amount.currency,
        unit: amount.unit,
        kind: amount.kind,
        days: amount.days,
        months: amount.months,
        dailyRate: amount.unit === "per_day" ? amount.amount : null,
        basis: amount.basis,
        context: amount.context,
      });
    }
  }
  return rows;
}

/** The kind of an amount in the memo language (« non précisé » if unknown). */
export function amountKindLabel(
  kind: AmountKind | null,
  labels: MemoLabels,
): string {
  return labels.amountKinds[kind ?? "unknown"];
}

/** Sources searched and those without results, as court names. */
export function methodSources(ctx: MemoContext): {
  searched: string[];
  withoutResults: string[];
} {
  const trace = ctx.memo.search_trace;
  const name = (key: string) => ctx.sourceLabels.get(key) ?? key;
  const fromGaps = ctx.memo.gaps
    .map(sourceListNote)
    .flatMap((note) => note?.keys ?? []);
  return {
    searched: trace.sources_searched.map(name),
    withoutResults: [
      ...new Set([...trace.sources_without_results, ...fromGaps]),
    ].map(name),
  };
}

/**
 * The searches of appendix D, in groups: those run, the semantic searches
 * of the dense leg, those the cap left out.
 */
export function searchQueryGroups(
  memo: ResearchMemo,
  labels: MemoLabels,
): Array<{ label: string; queries: SearchTraceQuery[] }> {
  const trace = memo.search_trace;
  return [
    { label: labels.queries, queries: trace.queries },
    { label: labels.similarSearches, queries: trace.similar },
    { label: labels.droppedQueries, queries: trace.dropped },
  ].filter((group) => group.queries.length > 0);
}

/** One search on one line: `FR · Règle · indemnité détention · question 1`. */
export function searchQueryLine(
  query: SearchTraceQuery,
  labels: MemoLabels,
  issueNumbers: ReadonlyMap<string, number>,
): string {
  return [
    query.language.toUpperCase(),
    query.kind ? labels.searchKinds[query.kind] : "",
    query.query,
    issueNumbersLabel(query.issues, issueNumbers, labels),
  ]
    .filter(Boolean)
    .join(" · ");
}

/** Appendix sections that have something to show, with their letter. */
export function presentAnnexes(
  memo: ResearchMemo,
): Array<{ key: (typeof MEMO_ANNEX_SECTIONS)[number]; letter: string }> {
  const trace = memo.search_trace;
  const has: Record<(typeof MEMO_ANNEX_SECTIONS)[number], boolean> = {
    caseLaw: memo.case_law.length > 0,
    statutes: memo.legal_bases.length > 0,
    amounts: annexAmounts(memo).length > 0,
    method:
      memo.verification !== null ||
      trace.queries.length > 0 ||
      trace.similar.length > 0 ||
      trace.dropped.length > 0 ||
      trace.sources_searched.length > 0 ||
      memo.gaps.some((gap) => sourceListNote(gap) !== null),
  };
  return MEMO_ANNEX_SECTIONS.filter((key) => has[key]).map((key, position) => ({
    key,
    letter: String.fromCharCode(65 + position),
  }));
}

/** `A. Jurisprudence`: an appendix heading with its letter. */
export function annexTitle(
  key: (typeof MEMO_ANNEX_SECTIONS)[number],
  letter: string,
  memo: ResearchMemo,
  labels: MemoLabels,
): string {
  const title =
    key === "caseLaw"
      ? caseLawTitle(memo.case_law, labels)
      : labels.annexSections[key];
  return `${letter}. ${title}`;
}

/* ------------------------------------------------------------------ */
/* Case law                                                             */
/* ------------------------------------------------------------------ */

/**
 * The reader's assessment of a decision as short labels, in the memo
 * language: stance, relevance, the issues it addresses, leading case,
 * former law. Empty for memos written before the assessment was recorded.
 */
export function assessmentLabels(
  decision: Pick<
    MemoCaseLaw,
    "stance" | "relevance_level" | "issues" | "leading" | "former_law"
  > &
    Partial<Pick<MemoCaseLaw, "former_law_note">>,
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
    formerLawLabel(decision, labels),
  ].filter(Boolean);
}

/**
 * « ancien droit : art. 429 CPP, modifié le 1.1.2024 » — the flag with the
 * provision that changed; the bare flag only in the appendix, for older
 * memos that do not name it.
 */
export function formerLawLabel(
  decision: { former_law: boolean; former_law_note?: string },
  labels: MemoLabels,
): string {
  if (!decision.former_law) return "";
  return decision.former_law_note
    ? fill(labels.formerLawBecause, { note: decision.former_law_note })
    : labels.formerLaw;
}

/**
 * The assessment column of the other decisions' table, as text: the
 * reader's stance and the former law the court applied (« défavorable ·
 * ancien droit : art. 429 CPP, modifié le 1.1.2024 »).
 */
export function otherDecisionAssessment(
  decision: MemoCaseLaw,
  labels: MemoLabels,
): string {
  return [
    decision.stance ? labels.stances[decision.stance] : "",
    formerLawLabel(decision, labels),
  ]
    .filter(Boolean)
    .join(" · ");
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
export function groupCaseLaw<T extends { level: string }>(
  caseLaw: T[],
): Array<{ level: CourtLevel; decisions: T[] }> {
  return DECISION_LEVELS.map((level) => ({
    level,
    decisions: caseLaw.filter((decision) => decision.level === level),
  })).filter((group) => group.decisions.length > 0);
}

/**
 * Heading of the case-law appendix: practice is not case law, so a memo
 * citing any is headed « jurisprudence et pratique ».
 */
export function caseLawTitle(
  decisions: Array<{ level: string }>,
  labels: MemoLabels,
): string {
  return decisions.some((decision) => practiceLevel(decision.level))
    ? labels.annexSections.caseLawAndPractice
    : labels.annexSections.caseLaw;
}

/** `Tribunal fédéral, 6B_1234/2020, 1 mars 2021, consid. 2.3`. */
export function decisionReference(
  decision: Pick<MemoCaseLaw, "court" | "citation" | "decision_date"> & {
    pinpoint?: string;
  },
  labels: MemoLabels,
): string {
  // ECHR citations carry their date already (« …, 12.1.2021 »).
  const [year, month, day] = (decision.decision_date ?? "")
    .split("-")
    .map(Number);
  const dated =
    Boolean(year) && decision.citation.includes(`${day}.${month}.${year}`);
  return [
    decision.court,
    decision.citation,
    dated ? "" : formatMemoDate(decision.decision_date, labels),
    decision.pinpoint ?? "",
  ]
    .filter(Boolean)
    .join(", ");
}

/**
 * A decision's holding on one line, markers left out (the compact table),
 * whole unless `max` cuts it.
 */
export function holdingLine(
  holding: string,
  max = Number.POSITIVE_INFINITY,
): string {
  return shorten(
    markdownToText(
      holding,
      () => null,
      () => "",
    ).replace(/[ \t]+([.,;:])/g, "$1"),
    max,
  );
}

/**
 * The decision's points beyond its main passage: every rule the reader
 * recorded, with its quote unless the card already quotes it as the main
 * passage (the rule stays).
 */
export function otherPoints(decision: MemoCaseLaw): MemoCaseLaw["points"] {
  const passage = verifiedPassage(decision);
  return decision.points.flatMap((point) => {
    const quote = passage && point.quote === passage.quote ? "" : point.quote;
    if (!point.rule && !quote) return [];
    return [
      {
        ...point,
        quote,
        quote_verified: quote ? point.quote_verified : false,
      },
    ];
  });
}

/* ------------------------------------------------------------------ */
/* Plain text                                                           */
/* ------------------------------------------------------------------ */

/** `137 jours × CHF 100 – 200 par jour`: a component's quantity × rate. */
export function componentFormula(
  component: Pick<
    CalculationComponent,
    "quantity" | "quantity_high" | "unit" | "rate" | "low_rate"
  > &
    Partial<Pick<CalculationComponent, "base" | "practice">>,
  labels: MemoLabels,
): string {
  const unit = component.unit === "month" ? labels.monthsUnit : labels.daysUnit;
  const quantities = [
    ...new Set(
      [component.quantity, component.quantity_high]
        .filter((value): value is number => value !== null)
        .map((value) => formatMemoNumber(value, labels)),
    ),
  ];
  const quantity = quantities.length ? `${quantities.join(" – ")} ${unit}` : "";
  const { rate, low_rate: lowRate, base } = component;
  // « 2 – 4 mois de salaire »: a line counted in a base the question does
  // not give has no rate.
  if (!rate && base) {
    const practice = practiceText(component.practice, unit, labels);
    return [
      quantity ? fill(labels.baseMultiple, { quantity, base }) : "",
      practice ? `(${practice})` : "",
    ]
      .filter(Boolean)
      .join(" ");
  }
  const rateText = !rate
    ? ""
    : lowRate && lowRate.amount !== rate.amount
      ? `${formatRange(lowRate.amount, rate.amount, rate.currency, labels)} ${
          labels.amountUnits[rate.unit]
        }`
      : formatAmount(rate, labels);
  return [quantity, rateText].filter(Boolean).join(" × ");
}

/**
 * « pratique des décisions lues : 1 – 6 mois, médiane 4 ; GE : 6 mois »:
 * what the decisions read awarded on a base line's basis.
 */
function practiceText(
  practice: CalculationComponent["practice"],
  unit: string,
  labels: MemoLabels,
): string {
  if (!practice) return "";
  const span = (low: number, high: number) => {
    const bounds = new Set([low, high].map((v) => formatMemoNumber(v, labels)));
    return `${[...bounds].join(" – ")} ${unit}`;
  };
  let text = fill(labels.basePractice, {
    quantity: span(practice.low, practice.high),
  });
  if (practice.median !== null) {
    const median = formatMemoNumber(practice.median, labels);
    text += `, ${fill(labels.practiceMedian, { median })}`;
  }
  if (practice.forum) {
    text += fill(labels.practiceForum, {
      canton: practice.forum.canton,
      quantity: span(practice.forum.low, practice.forum.high),
    });
  }
  return text;
}

/** One row of the « Chiffrage » table. */
export interface QuantumRow {
  label: string;
  basis: string;
  /** Markdown: the component's formula, or the amount item's value. */
  calculation: string;
  days: number | null;
  low: number | null;
  high: number | null;
  currency: string;
  citations: string[];
}

/**
 * The row of a calculation written on one line (`days` × `rate`, no
 * components): its formula, or its text once determined; an undetermined
 * one says so and why, never with a figure.
 */
function singleLineRow(
  calc: AmountCalculation,
  labels: MemoLabels,
): QuantumRow {
  const formula = componentFormula(
    {
      quantity: calc.days,
      quantity_high: null,
      unit: "day",
      rate: calc.rate,
      low_rate: calc.low_rate,
    },
    labels,
  );
  const undetermined = [labels.amountUndetermined, calc.reason]
    .filter(Boolean)
    .join(labels.colon);
  return {
    label: labels.amount,
    basis: calc.basis,
    calculation: calc.determined
      ? formula || calc.text
      : [formula, undetermined].filter(Boolean).join(" — "),
    days: null,
    low: calc.low,
    high: calc.high,
    currency: calc.rate?.currency || calc.currency,
    citations: [
      ...new Set([
        ...calc.citations,
        ...(calc.rate?.citations ?? []),
        ...(calc.low_rate?.citations ?? []),
      ]),
    ],
  };
}

/**
 * « Chiffrage »: one row per head of claim of the checked calculation (one
 * row for a calculation on one line), then the amount items it does not
 * already cover (older memos: the items only).
 */
export function quantumRows(
  memo: ResearchMemo,
  labels: MemoLabels,
): QuantumRow[] {
  const calc = memo.amounts.calculation;
  const components = calc?.components ?? [];
  if (calc && components.length === 0) {
    return [
      singleLineRow(calc, labels),
      ...amountItemRows(memo.amounts.items, new Set()),
    ];
  }
  const rows: QuantumRow[] = components.map((component) => ({
    label: component.label,
    basis: component.basis,
    calculation: componentFormula(component, labels),
    days: null,
    low: component.low,
    high: component.high,
    currency: component.rate?.currency || calc?.currency || "",
    citations: [
      ...new Set([
        ...component.citations,
        ...(component.rate?.citations ?? []),
        ...(component.low_rate?.citations ?? []),
        ...(component.practice?.citations ?? []),
      ]),
    ],
  }));
  const covered = new Set(components.map((c) => dedupeKey(c.label)));
  return [...rows, ...amountItemRows(memo.amounts.items, covered)];
}

/** The amount items whose label no component already covers. */
function amountItemRows(
  items: ResearchMemo["amounts"]["items"],
  covered: ReadonlySet<string>,
): QuantumRow[] {
  return items
    .filter((item) => !covered.has(dedupeKey(item.label)))
    .map((item) => ({
      label: item.label,
      basis: item.basis,
      calculation: item.value,
      days: item.days,
      low: null,
      high: null,
      currency: "",
      citations: item.citations,
    }));
}

/**
 * Why an undetermined calculation has no figure: its `reason` only. Its text
 * may carry a figure the engine did not confirm, so it never stands in for
 * the reason.
 */
export function undeterminedReason(calc: AmountCalculation): string {
  return calc.determined ? "" : calc.reason;
}

/** `CHF 13 700 – 27 400`: the calculation's range ("" when none). */
export function calculationRange(
  calculation: AmountCalculation,
  labels: MemoLabels,
): string {
  return formatRange(
    calculation.low,
    calculation.high,
    calculation.currency,
    labels,
  );
}

/**
 * Page 1's « Montant » headline: the range when the calculation has two
 * ends (« CHF 13'700 – 27'400 »), `amountUnreduced` when its figure is
 * the rate of a short detention before its reduction (`ceiling`: « CHF
 * 27'400 avant réduction », never « au plus »), else the figure; "" without a checked
 * figure. The Word export writes the same (`report.amount_headline`).
 */
export function amountHeadline(
  calculation: AmountCalculation,
  labels: MemoLabels,
): string {
  if (!calculation.determined) return "";
  if (calculation.ceiling) {
    const top = formatRange(
      null,
      calculation.high ?? calculation.low,
      calculation.currency,
      labels,
    );
    return top ? fill(labels.amountUnreduced, { amount: top }) : "";
  }
  return calculationRange(calculation, labels);
}

/**
 * A memo text field as plain text: a lawyer's words, citation markers
 * spelled out unless the sentence already names them.
 */
export function plainText(ctx: MemoContext, source: string): string {
  return (
    markdownToText(
      ctx.clean(source),
      (id) => ctx.index.get(id)?.label ?? null,
      (ids, before) => citationText(ids, before, ctx.index),
    )
      // A marker left out leaves its space before the punctuation; French
      // keeps a space before « : » and « ; ».
      .replace(
        ctx.labels.locale.startsWith("fr")
          ? /[ \t]+([.,])/g
          : /[ \t]+([.,;:])/g,
        "$1",
      )
      .replace(/(?<=\S) {2,}(?=\S)/g, " ")
      .trim()
  );
}

/** Sentences on one line: « A. B. », or « a; b » when they are fragments. */
export function joinSentences(items: string[]): string {
  return items.every((item) => /[.!?…»]$/.test(item.trim()))
    ? items.join(" ")
    : items.map((item) => item.replace(/[;.]\s*$/, "")).join("; ");
}

/** One paragraph of a copied section; a falsy one is left out. */
type Part = string | number | false | null | undefined;

function bullets(items: string[]): string {
  return items.map((item) => `- ${item.replace(/\n/g, "\n  ")}`).join("\n");
}

/**
 * The whole memo as plain text, ready to paste into an e-mail or a brief,
 * in the order of the page and the Word file. Citation markers become the
 * references they cite, unless the sentence already names them.
 */
export function memoToText(
  memo: ResearchMemo,
  question: string,
  options: {
    sourceLabels?: ReadonlyMap<string, string>;
    createdAt?: string | null;
  } = {},
): string {
  const ctx = memoContext(memo, options.sourceLabels);
  const { labels, index, issueNumbers } = ctx;
  const c = labels.colon;
  const md = (source: string) => plainText(ctx, source);
  const refs = (ids: string[]) => citationText(ids, "", index).trim();
  // Citations the text does not already carry as markers.
  const withRefs = (text: string, ids: string[]) =>
    [md(text), refs(ids.filter((id) => !markerIds(text).includes(id)))]
      .filter(Boolean)
      .join(" ");
  const lines = (...parts: Array<string | false | null | undefined>) =>
    parts.filter(Boolean).join("\n");
  const warnings = verificationWarnings(memo);
  const blocks: string[] = [];
  const add = (heading: string, body: string) => {
    if (body.trim()) blocks.push(`${heading.toUpperCase()}\n\n${body.trim()}`);
  };

  blocks.push(
    lines(
      memo.title,
      question && `${labels.question}${c}${question}`,
      headerFacts(memo, options.createdAt).join(" · "),
    ),
  );

  // Page 1.
  const assessment = memo.assessment;
  const amount = essentialAmount(memo);
  const calc = amount?.kind === "calculation" ? amount.calculation : null;
  const itemLine = (item: ResearchMemo["amounts"]["items"][number]) =>
    [
      `${md(item.label)}${c}${md(item.value)}`,
      item.basis && `(${md(item.basis)})`,
      refs(item.citations),
    ]
      .filter(Boolean)
      .join(" ");
  const todo = essentialTodo(memo);
  const sections = presentSections(memo, question);
  const procedureLink = (template: string) =>
    sections.includes("procedure")
      ? fill(template, { section: labels.sections.procedure })
      : "";
  // `deadline_short` first; `deadline` in full after it.
  const deadlineText = (step: Pick<TodoRow, "deadline" | "deadline_short">) =>
    [step.deadline_short, step.deadline]
      .filter((text, position, all) => text && all.indexOf(text) === position)
      .map(md)
      .join(" — ");
  // Page 1: the action, its short deadline, whether missing it forfeits a
  // right; « Procédure et délais » has the rest.
  const essentialLine = (row: TodoRow) =>
    [
      withRefs(row.action, row.citations),
      shortDeadline(row)
        ? `${labels.columnDeadline}${c}${md(shortDeadline(row))}${
            row.forfeiture ? ` (${labels.forfeiture})` : ""
          }`
        : row.forfeiture && labels.forfeiture,
    ]
      .filter(Boolean)
      .join(" — ");
  const todoLine = (row: TodoRow) =>
    [
      withRefs(row.action, row.citations),
      row.deadline || row.deadline_short
        ? `${labels.columnDeadline}${c}${deadlineText(row)}${
            row.forfeiture ? ` (${labels.forfeiture})` : ""
          }`
        : row.forfeiture && labels.forfeiture,
      row.trigger && `${labels.columnTrigger}${c}${md(row.trigger)}`,
      row.authority && `${labels.columnAuthority}${c}${md(row.authority)}`,
    ]
      .filter(Boolean)
      .join(" — ");
  const check = verificationLine(memo);
  const essentials = [
    memo.short_answer && `${labels.answer}\n${md(memo.short_answer)}`,
    assessment?.scenarios.length &&
      `${labels.scenarios}\n${bullets(
        assessment.scenarios.map((s: AssessmentScenario) =>
          [
            md(s.condition),
            `→ ${s.rating ? `${labels.chancesRatings[s.rating]}${c}` : ""}${withRefs(s.outcome, s.citations)}`,
            s.amount_range && `(${md(s.amount_range)})`,
          ]
            .filter(Boolean)
            .join(" "),
        ),
      )}`,
    calc &&
      `${labels.amount}${c}${
        calc.determined
          ? [
              calculationRange(calc, labels),
              calculationRange(calc, labels) &&
                [labels.amountNote, md(calc.text)]
                  .filter(Boolean)
                  .join(labels.colon),
              !calculationRange(calc, labels) && md(calc.text),
            ]
              .filter(Boolean)
              .join(" — ")
          : [labels.amountUndetermined, md(undeterminedReason(calc))]
              .filter(Boolean)
              .join(labels.colon)
      }${calc.interest ? `\n${labels.interest}${c}${md(calc.interest)}` : ""}`,
    amount?.kind === "items" &&
      `${labels.amount}\n${bullets(amount.items.map(itemLine))}`,
    todo.rows.length &&
      lines(
        `${labels.todo}\n${bullets(todo.rows.map(essentialLine))}`,
        procedureLink(labels.allDeadlinesIn),
      ),
    memo.risks[0] && `${labels.mainRisk}${c}${md(memo.risks[0])}`,
    assessment?.chances &&
      `${labels.chances}${c}${labels.chancesRatings[assessment.chances.rating]} — ${md(
        assessment.chances.reason,
      )} (${labels.chancesNote})`,
    assessment?.confidence &&
      `${labels.reliability}${c}${
        labels.reliabilityLevels[assessment.confidence.level as IssueConfidence]
      } — ${md(assessment.confidence.reason)}`,
    check.parts.join(" · "),
  ];

  // Body.
  const comparables = bodyComparables(memo);
  const amounts = [
    md(memo.amounts.summary),
    bullets(
      quantumRows(memo, labels).map((row) =>
        [
          `${md(row.label)}${c}${md(row.calculation)}`,
          row.days !== null && `(${row.days} ${labels.daysUnit})`,
          (row.low !== null || row.high !== null) &&
            `= ${formatRange(row.low, row.high, row.currency, labels)}`,
          row.basis && `— ${md(row.basis)}`,
          refs(row.citations),
        ]
          .filter(Boolean)
          .join(" "),
      ),
    ),
    comparables.rows.length &&
      `${labels.comparables}\n${bullets(
        comparables.rows.map((row) =>
          [
            index.get(row.source_id)?.label ?? row.court,
            row.year,
            formatAmount(row, labels),
            row.days !== null && `${row.days} ${labels.daysUnit}`,
            row.basis,
          ]
            .filter((part) => part !== null && part !== false && part !== "")
            .join(", "),
        ),
      )}`,
    comparables.more > 0 &&
      plural(labels.moreAmountsInAnnex, comparables.more, labels),
    comparables.unclassified > 0 &&
      plural(labels.comparablesInAnnex, comparables.unclassified, labels),
  ];

  const args = issueArguments(memo);
  const argumentList = (label: string, items: MemoArgument[]) =>
    items.length > 0 &&
    `${label}\n${bullets(items.map((arg) => withRefs(arg.text, arg.citations)))}`;
  const analysis = [
    ...memo.issues.map((issue, position) => {
      const provisions = issueProvisions(memo, issue);
      const cited =
        provisions.length > 0 &&
        `${labels.citedProvisions}${c}${provisions.map(statuteLabel).join(" · ")}`;
      const conclusion =
        issue.conclusion && `${labels.conclusion}${c}${md(issue.conclusion)}`;
      return [
        `${position + 1}. ${md(stripNumbering(issue.question))}`,
        md(issue.analysis),
        cited,
        conclusion,
        `${labels.confidence}${c}${labels.confidenceLevels[issue.confidence]}`,
        argumentList(labels.issueFor, args.issues[position].for),
        argumentList(labels.issueAgainst, args.issues[position].against),
      ]
        .filter(Boolean)
        .join("\n\n");
    }),
    argumentList(labels.argumentsFor, args.for),
  ];

  const procedure = [
    memo.procedure
      .map((step, position) =>
        lines(
          `${position + 1}. ${withRefs(stripNumbering(step.step), step.citations)}`,
          (step.deadline || step.deadline_short) &&
            `${labels.columnDeadline}${c}${deadlineText(step)}`,
          step.trigger && `${labels.columnTrigger}${c}${md(step.trigger)}`,
          step.authority &&
            `${labels.columnAuthority}${c}${md(step.authority)}`,
          step.details && md(step.details),
        ),
      )
      .join("\n\n"),
    todo.otherActions.length &&
      `${labels.otherActions}\n${bullets(todo.otherActions.map(todoLine))}`,
  ];

  const toComplete = toCompleteSection(memo, question);
  const toCompleteParts = [
    toComplete.established.length &&
      `${labels.established}\n${bullets(toComplete.established.map(md))}`,
    toComplete.established.length &&
      toComplete.entries.length &&
      labels.toProve,
    ...toComplete.entries.map((entry) =>
      [
        lines(
          entry.theme
            ? md(entry.theme)
            : entry.questions.length > 0 && labels.questionsLabel,
          entry.stakes && `${labels.stakes}${c}${md(entry.stakes)}`,
          bullets(entry.questions.map(md)),
        ),
        entry.documents.length &&
          `${labels.documentsLabel}\n${bullets(entry.documents.map(md))}`,
      ]
        .filter(Boolean)
        .join("\n\n"),
    ),
    toComplete.assumptions.length &&
      `${labels.assumptions}${c}${joinSentences(toComplete.assumptions.map(md))}`,
    toComplete.factsSummary &&
      `${labels.factsSummary}${c}${md(toComplete.factsSummary)}`,
  ];

  const conclusions = conclusionsSection(memo);
  const numbered = (items: string[]) =>
    items.map((item, i) => `${i + 1}. ${md(stripNumbering(item))}`);
  const draft = conclusions && [
    conclusions.kind === "conclusions"
      ? lines(
          conclusions.pleading.length > 0 && labels.sections.conclusions,
          ...numbered(conclusions.items),
        )
      : conclusions.draft &&
        lines(conclusions.draft.title, ...numbered(conclusions.draft.outline)),
    conclusions.pleading.length &&
      `${labels.pleadingOutline}\n${bullets(conclusions.pleading.map(md))}`,
  ];

  const body: Record<(typeof MEMO_SECTIONS)[number], Part[] | null> = {
    essentials,
    analysis,
    amounts,
    risks: [
      bullets(args.risks.map((risk) => withRefs(risk.text, risk.citations))),
    ],
    procedure,
    toComplete: toCompleteParts,
    limits: [bullets(limitsSection(memo).map(md))],
    conclusions: draft,
  };
  for (const key of MEMO_SECTIONS) {
    const parts = body[key];
    if (!parts) continue;
    add(
      key === "conclusions"
        ? conclusionsTitle(memo, labels)
        : labels.sections[key],
      parts.filter(Boolean).join("\n\n"),
    );
  }

  // Appendix.
  const annexes = presentAnnexes(memo);
  if (annexes.length) blocks.push(labels.sections.annex.toUpperCase());
  for (const { key, letter } of annexes) {
    const title = annexTitle(key, letter, memo, labels);
    if (key === "caseLaw") {
      const { cited, others } = caseLawAnnex(memo);
      const card = (decision: MemoCaseLaw) => {
        const passage = verifiedPassage(decision);
        const flags = assessmentLabels(decision, labels, issueNumbers);
        // Every point the reader recorded, as the page shows it.
        const points = otherPoints(decision).map((point) =>
          lines(
            [md(point.rule), point.pinpoint && `(${point.pinpoint})`]
              .filter(Boolean)
              .join(" "),
            point.quote &&
              `« ${point.quote} » — ${
                point.quote_verified
                  ? labels.quoteVerified
                  : labels.quoteUnverified
              }`,
          ),
        );
        return lines(
          decisionReference(decision, labels),
          decision.outcome && `${labels.outcome}${c}${md(decision.outcome)}`,
          decision.facts && `${labels.decisionFacts}${c}${md(decision.facts)}`,
          decision.holding && `${labels.holding}${c}${md(decision.holding)}`,
          passage &&
            `« ${passage.quote} »${passage.pinpoint ? ` (${passage.pinpoint})` : ""}`,
          points.length > 0 && `${labels.otherPassages}\n${bullets(points)}`,
          flags.length > 0 && `${labels.assessment}${c}${flags.join(" · ")}`,
          decision.relevance &&
            `${labels.relevance}${c}${md(decision.relevance)}`,
          decision.cited.length > 0 &&
            `${labels.cited}${c}${decision.cited.join(" ; ")}`,
          decision.url,
          decision.source === ECHR_SOURCE && ECHR_CREDIT,
        );
      };
      add(
        title,
        [
          cited.length &&
            `${labels.citedDecisions}\n\n${groupCaseLaw(cited)
              .map(({ level, decisions }) =>
                [labels.levels[level], ...decisions.map(card)].join("\n\n"),
              )
              .join("\n\n")}`,
          others.length &&
            lines(
              `${labels.otherDecisions}\n${bullets(
                others.map((decision) => {
                  const appraisal = otherDecisionAssessment(decision, labels);
                  return lines(
                    [
                      decisionReference(decision, labels),
                      decision.outcome && md(decision.outcome),
                    ]
                      .filter(Boolean)
                      .join(" — "),
                    decision.holding &&
                      holdingLine(ctx.clean(decision.holding)),
                    decision.facts &&
                      `${labels.decisionFacts}${c}${md(decision.facts)}`,
                    appraisal && `${labels.columnAssessment}${c}${appraisal}`,
                  );
                }),
              )}`,
              others.some((decision) => decision.source === ECHR_SOURCE) &&
                ECHR_CREDIT,
            ),
        ]
          .filter(Boolean)
          .join("\n\n"),
      );
    } else if (key === "statutes") {
      const { cited, uncited } = statutesAnnex(memo);
      add(
        title,
        [
          ...cited.map((basis) => {
            const excerpt = statuteExcerpt(basis);
            return lines(
              `${statuteLabel(basis)}${basis.heading ? ` — ${basis.heading}` : ""}`,
              excerpt.cited,
              excerpt.partial && `${labels.fullArticle}\n${basis.text}`,
              basis.relevance &&
                `${labels.relevance}${c}${md(basis.relevance)}`,
              basis.url,
            );
          }),
          uncited.length > 0 &&
            `${labels.uncitedStatutes}\n${bullets(
              uncited.map((basis) =>
                [
                  statuteLabel(basis),
                  basis.heading,
                  basis.relevance && md(basis.relevance),
                ]
                  .filter(Boolean)
                  .join(" — "),
              ),
            )}`,
        ]
          .filter(Boolean)
          .join("\n\n"),
      );
    } else if (key === "amounts") {
      add(
        title,
        bullets(
          annexAmounts(memo).map((row) =>
            [
              index.get(row.sourceId)?.label ?? row.court,
              row.year,
              formatAmount(row, labels),
              amountKindLabel(row.kind, labels),
              row.days !== null && `${row.days} ${labels.daysUnit}`,
              row.basis,
              row.context && md(row.context),
            ]
              .filter((part) => part !== null && part !== false && part !== "")
              .join(", "),
          ),
        ),
      );
    } else {
      const v = memo.verification;
      const sources = methodSources(ctx);
      add(
        title,
        [
          sources.searched.length &&
            `${labels.sourcesSearched}${c}${sources.searched.join(", ")}`,
          sources.withoutResults.length &&
            `${labels.noResultsFrom}${c}${sources.withoutResults.join(", ")}`,
          v
            ? lines(
                fill(labels.citationsChecked, {
                  verified: v.citations_verified,
                  total: v.citations_total,
                }),
                fill(labels.quotesChecked, {
                  verified: v.quotes_verified,
                  total: v.quotes_total,
                }),
                labels.verificationExplain,
              )
            : labels.verificationUnavailable,
          v?.unsupported_statements.length &&
            `${labels.unsupportedStatements}\n${bullets(v.unsupported_statements.map(md))}`,
          warnings.act.length > 0 &&
            `${labels.warnings}\n${bullets(warnings.act.map(ctx.clean))}`,
          warnings.technical.length > 0 &&
            `${labels.warningsTechnical}\n${bullets(warnings.technical.map(ctx.clean))}`,
          ...searchQueryGroups(memo, labels).map(
            (group) =>
              `${group.label} (${group.queries.length})\n${bullets(
                group.queries.map((query) =>
                  searchQueryLine(query, labels, issueNumbers),
                ),
              )}`,
          ),
        ]
          .filter(Boolean)
          .join("\n\n"),
      );
    }
  }

  add(labels.sections.followUp, bullets(memo.follow_up_questions.map(md)));
  blocks.push(md(memo.disclaimer || labels.disclaimer));

  return blocks.filter(Boolean).join("\n\n———\n\n");
}
