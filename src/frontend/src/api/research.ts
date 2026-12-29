import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type InfiniteData,
  type Query,
  type QueryClient,
} from "@tanstack/react-query";
import { useCallback, useEffect, useRef } from "react";

import {
  normalizeLinks,
  normalizeOutcome,
  normalizeSections,
  type DecisionLink,
  type DecisionOutcome,
  type DecisionSections,
} from "@/api/decisions";
import { useAppContext } from "@/hooks/use-app-context";
import { api } from "@/lib/api-client";
import type { ApiUrls } from "@/lib/context";
import { storeDraft } from "@/lib/composer-draft";
import { isSessionError, retryDelay, retryTransient } from "@/lib/errors";
import { redirectToLogin } from "@/lib/session";
import { normalizeQuestion } from "@/lib/question";
import { routes } from "@/lib/routes";
import { httpUrl } from "@/lib/safe-url";

/*
 * Legal research assistant API. Types mirror `docs/legal-research.md` (the
 * binding contract) field for field; the memo normalizer below only fills in
 * defaults so a partially written memo can never crash the page.
 */

export type ResearchStatus = "pending" | "running" | "completed" | "failed";

/** Pipeline stages in execution order; `done` is reported once finished. */
export const RESEARCH_STAGES = [
  "planning",
  "statutes",
  "case_law",
  "reading",
  "writing",
  "verifying",
] as const;

export type ResearchPipelineStage = (typeof RESEARCH_STAGES)[number];
export type ResearchStage = ResearchPipelineStage | "done";

/**
 * Level of the body that decided (`lr_contracts.research.CourtLevel`): the
 * court levels, then the practice levels of bodies that are not courts
 * (governments and administrative authorities, private arbitral tribunals).
 */
export type CourtLevel =
  | "federal"
  | "cantonal"
  | "international"
  | "administrative"
  | "arbitration";
export type PracticeLevel = Extract<
  CourtLevel,
  "administrative" | "arbitration"
>;
export type IssueConfidence = "high" | "medium" | "low";
export type AmountUnit = "per_day" | "per_month" | "total" | "percent";

/** A decision the lawyer chose to read or set aside. */
export interface LawyerDecision {
  source: string;
  record_key: string;
  citation: string;
}

/** « Mettre à jour avec ma sélection »: decisions to read first, and set aside. */
export interface LawyerSelection {
  read: LawyerDecision[];
  exclude: LawyerDecision[];
}

export interface ResearchOptions extends LawyerSelection {
  sources: string[];
  languages: string[];
}

/** List item returned by `GET /api/project/research/`. */
export interface ResearchSummary {
  id: number;
  question: string;
  title: string;
  status: ResearchStatus;
  /** The running stage, for the progress shown in the list (null when unknown). */
  stage: ResearchStage | null;
  /** 0–100. */
  progress: number;
  created_at: string;
  parent: number | null;
  /** The owner's username when the dossier is shared with the user. */
  shared_by?: string | null;
}

/** One page of `GET /api/project/research/?page=&q=`. */
export interface ResearchListPage {
  /** Research matching the filter, across all pages. */
  count: number;
  /** `before` of the next page (the last row's id), null on the last. */
  next: number | null;
  /** The user's pending or running research, whatever the filter. */
  active: number;
  results: ResearchSummary[];
}

/** Full research object (`GET /api/project/research/<id>/`). */
/** The lawyer's answer to a key question asked before the run. */
export interface ResearchFact {
  question: string;
  answer: string;
}

/** A fact to ask the lawyer before the run, and what its answer decides. */
export interface KeyQuestion {
  question: string;
  why: string;
}

export interface Research {
  id: number;
  question: string;
  /** The lawyer's answers to the key questions (« Préciser les faits »). */
  facts: ResearchFact[];
  title: string;
  status: ResearchStatus;
  /** Null when the server reports a stage this client does not know. */
  stage: ResearchStage | null;
  progress: number;
  message: string;
  error: string;
  parent: number | null;
  options: ResearchOptions;
  created_at: string;
  updated_at: string;
  /** What the engine has checked so far; only while running. */
  preview: ResearchPreview | null;
  result: ResearchMemo | null;
  /** Its corpus analysis (map and questions), null until one is started. */
  analysis: ResearchAnalysis | null;
  /** The owner's username when the dossier is shared with the user. */
  shared_by?: string | null;
}

export interface MemoFacts {
  /** The facts the question states, as the engine kept them. */
  established: string[];
  summary: string;
  assumptions: string[];
  missing_facts: string[];
}

export interface MemoIssue {
  id: string;
  question: string;
  analysis: string;
  conclusion: string;
  confidence: IssueConfidence;
  citations: string[];
}

export interface MemoLegalBasis {
  id: string;
  label: string;
  sr: string;
  act: string;
  article: string;
  paragraph: string;
  letter: string;
  heading: string;
  text: string;
  url: string;
  /** `GE` for a Geneva article (`sr` is then its rsGE number), else "". */
  canton: string;
  relevance: string;
}

/**
 * What an extracted amount is: awarded by the court, claimed by a party,
 * costs (fees, VAT), or other (penalties and restitutions). Null in memos
 * stored before the reading stage classified amounts.
 */
export type AmountKind = "awarded" | "claimed" | "costs" | "other";

export interface DecisionAmount {
  amount: number;
  currency: string;
  unit: AmountUnit;
  kind: AmountKind | null;
  context: string;
  /** Days of detention the amount covers, when the decision says. */
  days: number | null;
  /** Months of salary the amount amounts to, when the decision says. */
  months: number | null;
  /** Legal basis of the award, e.g. "art. 429 al. 1 let. c CPP". */
  basis: string;
}

/** A rule of practice a decision states, with the passage supporting it. */
export interface DecisionPoint {
  rule: string;
  quote: string;
  pinpoint: string;
  quote_verified: boolean;
}

export type ChancesRating = "good" | "uncertain" | "poor";

/** One branch of the answer, on a fact the question leaves open. */
export interface AssessmentScenario {
  id: string;
  condition: string;
  outcome: string;
  /** The client's chances in that scenario; "" in older memos. */
  rating: ChancesRating | "";
  amount_range: string;
  citations: string[];
}

/** The bottom line: scenarios, an estimate of the chances, the next step. */
export interface MemoAssessment {
  scenarios: AssessmentScenario[];
  chances: { rating: ChancesRating; reason: string } | null;
  /** How far the research can be relied on, and why; null in older memos. */
  confidence: { level: IssueConfidence; reason: string } | null;
  next_action: { action: string; deadline: string; citations: string[] } | null;
}

/** One thing to do, with its deadline, what starts it and before whom. */
export interface MemoNextStep {
  action: string;
  deadline: string;
  /**
   * The time limit alone, in a few words (« 10 jours »); optional in the
   * contract: "" when the engine did not write one (then `deadline` shows).
   */
  deadline_short: string;
  trigger: string;
  authority: string;
  /** Missing the deadline loses a right (art. 429 al. 2 CPP): shown first. */
  forfeiture: boolean;
  citations: string[];
}

/** A rate of the calculation, with the sources it comes from. */
export interface CalculationRate {
  amount: number;
  currency: string;
  unit: AmountUnit;
  citations: string[];
}

/**
 * What the decisions read awarded on a line's basis, in its unit (« 1 – 6
 * mois »): lowest, highest, median (three decisions or more), how many
 * decisions, their ids (lowest award first).
 */
export interface PracticeSummary {
  low: number;
  high: number;
  median: number | null;
  decisions: number;
  citations: string[];
}

/** The practice of a line, with the forum canton's courts apart. */
export interface CalculationPractice extends PracticeSummary {
  forum: (PracticeSummary & { canton: string }) | null;
}

/** One head of claim of the calculation: quantity × rate. */
export interface CalculationComponent {
  label: string;
  basis: string;
  quantity: number | null;
  quantity_high: number | null;
  unit: "day" | "month";
  rate: CalculationRate | null;
  /** The lower rate of a range, when the sources give one. */
  low_rate: CalculationRate | null;
  /**
   * The base the line is counted in when the question does not give it
   * (« salaire »: `quantity`–`quantity_high` months of salary, no rate and
   * no figure); "" for a line with a rate.
   */
  base: string;
  /** What the decisions read awarded on its basis, for a base line. */
  practice?: CalculationPractice | null;
  low: number | null;
  high: number | null;
  citations: string[];
}

/**
 * The amount the client can claim, as the engine checked it: one component
 * per head of claim, the range and interest; `determined` false says why
 * there is no figure (`reason`).
 */
export interface AmountCalculation {
  text: string;
  basis: string;
  components: CalculationComponent[];
  /** First component in days, repeated for single-line calculations. */
  days: number | null;
  rate: CalculationRate | null;
  low_rate: CalculationRate | null;
  low: number | null;
  high: number | null;
  currency: string;
  interest: string;
  citations: string[];
  determined: boolean;
  reason: string;
  /** The bases the figure needs that the question does not give. */
  missing_bases: string[];
  /**
   * The figure applies the rate of a short detention before the reduction
   * the case law makes for several months (« CHF 27'400 avant réduction »):
   * no award read for a comparable duration. It is no ceiling the case law
   * sets. Absent (false) otherwise.
   */
  ceiling: boolean;
}

/** One row of the engine-built table of comparable awards. */
export interface AmountComparable {
  source_id: string;
  court: string;
  year: number | null;
  amount: number;
  currency: string;
  unit: AmountUnit;
  /** The decision's canton ("" in older memos). */
  canton: string;
  /** Awarded, claimed, costs or other; null in older memos (kind unknown). */
  kind: AmountKind | null;
  days: number | null;
  months: number | null;
  daily_rate: number | null;
  basis: string;
  context: string;
}

/** Outline of the filing the memo prepares. */
export interface MemoDraft {
  title: string;
  outline: string[];
}

/** The reader's view of a decision for the client (a model judgment). */
export type DecisionStance = "favourable" | "adverse" | "mixed" | "neutral";
export type RelevanceLevel = "high" | "medium" | "low";

export interface MemoCaseLaw {
  id: string;
  source: string;
  record_key: string;
  court: string;
  level: CourtLevel;
  canton: string;
  citation: string;
  decision_date: string | null;
  language: string;
  url: string;
  holding: string;
  /** The decision's outcome in the memo language ("" when unknown). */
  outcome: string;
  /** The facts that make it comparable or not ("" when unknown). */
  facts: string;
  relevance: string;
  pinpoint: string;
  quote: string;
  quote_verified: boolean;
  /** Rules the decision states (optional in the contract; [] when absent). */
  points: DecisionPoint[];
  /** Leading decisions it relies on, as plain citations (not retrieved). */
  cited: string[];
  amounts: DecisionAmount[];
  /** The reading stage's assessment; null/[]/false when the memo has none. */
  stance: DecisionStance | null;
  relevance_level: RelevanceLevel | null;
  /** Ids of the memo's issues (`I1`) the decision addresses. */
  issues: string[];
  leading: boolean;
  former_law: boolean;
  /**
   * The provision that changed and when (« art. 429 CPP, modifié le
   * 1.1.2024 »); "" in older memos, which flag former law without a note.
   */
  former_law_note: string;
  /**
   * Whether the memo's body cites it (computed by the engine); null in older
   * memos, where the page works it out from the text.
   */
  cited_in_body: boolean | null;
}

export interface MemoAmountItem {
  label: string;
  value: string;
  citations: string[];
  days: number | null;
  basis: string;
}

export interface MemoAmounts {
  summary: string;
  /** Null in older memos and when the question is not about money. */
  calculation: AmountCalculation | null;
  items: MemoAmountItem[];
  comparables: AmountComparable[];
}

export interface MemoArgument {
  text: string;
  citations: string[];
}

export interface MemoArguments {
  for: MemoArgument[];
  against: MemoArgument[];
}

export interface MemoProcedureStep {
  step: string;
  details: string;
  deadline: string;
  /** The time limit alone, as for `MemoNextStep` ("" when none). */
  deadline_short: string;
  /** The event that starts the deadline ("" in older memos). */
  trigger: string;
  /** The authority to address ("" in older memos). */
  authority: string;
  citations: string[];
}

/**
 * What the lawyer must still obtain on one theme: the questions to ask and
 * the documents to gather.
 */
export interface MemoToComplete {
  theme: string;
  /** The claim or point the theme decides. */
  stakes: string;
  questions: string[];
  documents: string[];
}

export interface MemoCourtPreparation {
  checklist: string[];
  evidence: string[];
  client_questions: string[];
  pleading_outline: string[];
}

export interface MemoVerification {
  citations_total: number;
  citations_verified: number;
  quotes_total: number;
  quotes_verified: number;
  /** What the checks deleted; null in older memos. */
  removed: number | null;
  /** Figures, deadlines and a calculation left unverified; null in older memos. */
  unverified: number | null;
  unsupported_statements: string[];
  warnings: string[];
}

/**
 * What a case-law search looked for (see docs/legal-research.md): `leading`
 * runs on the leading decisions alone, `similar` is a semantic search of the
 * dense leg, `after_reading` a query written after the reading for an issue
 * still without a source.
 */
export const SEARCH_KINDS = [
  "forum",
  "leading",
  "rule",
  "adverse",
  "echr",
  "after_reading",
  "similar",
] as const;
export type SearchKind = (typeof SEARCH_KINDS)[number];

export interface SearchTraceQuery {
  language: string;
  query: string;
  /** Null in memos stored before searches recorded their kind. */
  kind: SearchKind | null;
  /** Ids of the issues the search serves. */
  issues: string[];
}

/** The date from which the law governing the issues applies. */
export interface RegimeChange {
  act: string;
  since: string;
}

/** Decisions per court level: found by the searches, read, kept in the memo. */
export interface LevelCoverage {
  found: number | null;
  read: number | null;
  retained: number | null;
}

/** What a run made of the lawyer's selection (« À lire », « Écarter »). */
export interface LawyerTrace {
  /** Citations of the decisions read first. */
  read: string[];
  /** Citations of the decisions to read that no search found. */
  not_found: string[];
  /** How many decisions were set aside. */
  excluded: number;
}

export interface MemoSearchTrace {
  /** Null when the research was run without a selection. */
  lawyer: LawyerTrace | null;
  queries: SearchTraceQuery[];
  /** Searches the cap on the number of searches left out. */
  dropped: SearchTraceQuery[];
  /** Semantic searches of the dense leg; empty when it was off. */
  similar: SearchTraceQuery[];
  /** Canton whose courts the forum searches covered; "" for none. */
  forum_canton: string;
  regime_changes: RegimeChange[];
  sources_searched: string[];
  /** Searched sources that returned nothing (coverage gaps). */
  sources_without_results: string[];
  levels: Partial<Record<CourtLevel, LevelCoverage>>;
  /** Null when the engine did not report the count. */
  decisions_considered: number | null;
  statutes_considered: number | null;
  /**
   * Every decision the searches found, best first (the « Jurisprudence »
   * tab); in memos stored before the list, the first decisions found
   * (`candidates.ranked`, without court, date or title); else [].
   */
  found: FoundDecision[];
}

/** A decision the research's searches found (`search_trace.found`). */
export interface FoundDecision {
  citation: string;
  source: string;
  record_key: string;
  court: string;
  /** Null when the server reports a level this client does not know. */
  level: CourtLevel | null;
  canton: string;
  /** "" when undated or unknown. */
  decision_date: string;
  language: string;
  title: string;
  /** Its place among the decisions found, from 1; null when unknown. */
  rank: number | null;
  /** The issues (`I1`…) it was found for. */
  issues: string[];
  /** Whether the research read it in depth. */
  read: boolean;
}

/** The corpus analysis of a research's decisions (ADR 0008). */
export interface ResearchAnalysis {
  project_id: number;
  /** `found`: the decisions the research found; `keywords`: a query. */
  mode: "found" | "keywords";
  /** The Boolean query of a keyword analysis, else empty. */
  query: string;
  is_finish: boolean;
  is_running: boolean;
  step: string;
  total_documents: number;
  collected_documents: number;
}

/** The research memo (`result`). Text fields are Markdown with [L1]/[S1] markers. */
export interface ResearchMemo {
  language: string;
  title: string;
  short_answer: string;
  /** Optional in the contract: null when the engine did not produce one. */
  assessment: MemoAssessment | null;
  facts: MemoFacts;
  issues: MemoIssue[];
  legal_bases: MemoLegalBasis[];
  case_law: MemoCaseLaw[];
  amounts: MemoAmounts;
  arguments: MemoArguments;
  procedure: MemoProcedureStep[];
  court_preparation: MemoCourtPreparation;
  /** What to do, in order; [] in older memos (see `assessment.next_action`). */
  next_steps: MemoNextStep[];
  /**
   * What is left to obtain, by theme; optional in the contract: [] when the
   * engine did not give it (then the missing facts and the evidence show).
   */
  to_complete: MemoToComplete[];
  risks: string[];
  /** Drafted, quantified prayers for relief; [] in older memos. */
  conclusions: string[];
  /** Optional: null when there is no outline. */
  draft: MemoDraft | null;
  /** What could not be found or checked. */
  gaps: string[];
  follow_up_questions: string[];
  /** Null when the verifier's report is missing or unreadable. */
  verification: MemoVerification | null;
  search_trace: MemoSearchTrace;
  disclaimer: string;
}

export type PreviewDecisionStatus = "pending" | "read" | "failed";

/** A provision found so far; `from_plan` false = keyword hit (provisional). */
export interface PreviewStatute {
  id: string;
  label: string;
  act: string;
  article: string;
  heading: string;
  url: string;
  from_plan: boolean;
}

/**
 * A decision selected for reading. Once `read`, it carries the checked
 * fields of a memo decision (`id` stays empty: ids come with the memo).
 */
export interface PreviewDecision extends MemoCaseLaw {
  status: PreviewDecisionStatus;
}

/**
 * Partial results of a running research (docs/legal-research.md). `issues`
 * and `missing_facts` are the research plan, which no source checks.
 */
export interface ResearchPreview {
  language: string;
  missing_facts: string[];
  issues: Array<{ id: string; question: string }>;
  statutes: PreviewStatute[];
  /** Decisions the searches found; null until the case-law search is done. */
  decisions_found: number | null;
  decisions: PreviewDecision[];
  /** Every decision the searches found, best first; empty until then. */
  found: FoundDecision[];
}

/** The lawyer's feedback on a memo (`/api/project/research/<id>/feedback/`). */
export interface ResearchFeedback {
  /** 1 useful, -1 not useful, null not rated. */
  rating: 1 | -1 | null;
  comment: string;
  /** Memo decision ids (`S3`) flagged as not relevant. */
  not_relevant: string[];
  updated_at: string | null;
}

export type ResearchFeedbackInput = Omit<ResearchFeedback, "updated_at">;

export const EMPTY_FEEDBACK: ResearchFeedback = {
  rating: null,
  comment: "",
  not_relevant: [],
  updated_at: null,
};

/** Decision object (`GET /api/project/decisions/<source>/<record_key>/`). */
export interface Decision {
  source: string;
  record_key: string;
  court: string;
  level: CourtLevel | string;
  canton: string;
  citation: string;
  decision_date: string | null;
  language: string;
  title: string;
  url: string;
  /** Attribution to display with the text ("© ECHR-CEDH", a translator…). */
  credit: string;
  /** The text comes from OCR of a scanned document. */
  ocr: boolean;
  /** An ECHR text not translated by the Court. */
  unofficial_translation: boolean;
  text: string;
  /** Cited decisions and statutes in `text` (code-point offsets). */
  links: DecisionLink[];
  /** Facts / reasoning / operative part of `text`; null when unknown. */
  sections: DecisionSections | null;
  /** What the decision did with the appeal or claim; null when unknown. */
  outcome: DecisionOutcome | null;
}

/** Source key of the European Court of Human Rights. */
export const ECHR_SOURCE = "echr";
/** The credit the Court's terms require wherever its text is reproduced. */
export const ECHR_CREDIT = "\u00a9 ECHR-CEDH";
/** HUDOC, the Court's database (linked next to the credit). */
export const HUDOC_URL = "https://hudoc.echr.coe.int/";

/**
 * The attribution line of a decision: its own credit, or the Court's credit
 * for ECHR texts that do not carry one.
 */
export function decisionCredit(
  decision: Pick<Decision, "source" | "credit">,
): string {
  return (
    decision.credit || (decision.source === ECHR_SOURCE ? ECHR_CREDIT : "")
  );
}

export interface StatuteParagraph {
  number: string;
  text: string;
  /** `[letter, text]` pairs, e.g. `["c", "une réparation du tort moral…"]`. */
  letters: [string, string][];
}

/**
 * A commentary on a statute article: onlinekommentar.ch, CC BY 4.0. In the
 * reader's language when the platform translated it (`translated`: a
 * machine translation; the original is in `original_language`).
 */
export interface StatuteCommentary {
  source: string;
  title: string;
  /** `article`, `preliminary` (remarks on a group of articles), … */
  kind: string;
  /** The part of the article commented (`al. 1`), empty for all of it. */
  subdivision: string;
  language: string;
  original_language: string;
  translated: boolean;
  authors: string[];
  editors: string[];
  /** Suggested short citation, without a margin number. */
  citation: string;
  citation_long: string;
  date: string;
  /** Number of margin paragraphs. */
  paragraphs: number;
  url: string;
  pdf_url: string;
  licence: string;
  licence_url: string;
}

/** Statute article (`GET /api/project/statutes/<act>/<article>/?lang=`). */
export interface StatuteArticle {
  sr: string;
  act_abbr: string;
  act_title: string;
  lang: string;
  article: string;
  heading: string;
  text: string;
  url: string;
  version_date: string;
  paragraphs: StatuteParagraph[];
  /** `GE` for a Geneva article (`sr` is then its rsGE number), else "". */
  canton?: string;
  /** Commentaries on the article (legal doctrine), possibly none. */
  commentaries: StatuteCommentary[];
}

export interface CreateResearchPayload {
  question: string;
  sources?: string[];
  languages?: string[];
  parent?: number;
  /** Only the answered key questions are sent. */
  facts?: ResearchFact[];
}

/** A research is still working until it reaches a terminal status. */
export function isResearchActive(
  status: ResearchStatus | null | undefined,
): boolean {
  return status === "pending" || status === "running";
}

export type StageState = "done" | "current" | "upcoming";

// Upper bound of each stage's progress range (docs/legal-research.md).
const STAGE_PROGRESS_END = [15, 30, 55, 80, 95, 100];

/**
 * Index of the running stage (0–5): the reported stage when it is known,
 * otherwise the stage whose progress range contains `progress`.
 */
export function stageIndex(
  stage: ResearchStage | null,
  progress: number,
): number {
  if (stage === "done") return RESEARCH_STAGES.length;
  if (stage !== null) return RESEARCH_STAGES.indexOf(stage);
  const index = STAGE_PROGRESS_END.findIndex((end) => progress < end);
  return index === -1 ? RESEARCH_STAGES.length - 1 : index;
}

/** Where each pipeline stage stands, given the index of the running stage. */
export function stageStates(
  status: ResearchStatus,
  currentIndex: number,
): StageState[] {
  if (status === "completed") return RESEARCH_STAGES.map(() => "done");
  if (status === "pending") return RESEARCH_STAGES.map(() => "upcoming");
  return RESEARCH_STAGES.map((_, index) =>
    index < currentIndex
      ? "done"
      : index === currentIndex
      ? "current"
      : "upcoming",
  );
}

/** How often an active research is polled. */
export const RESEARCH_POLL_INTERVAL_MS = 2000;

/** How often the history list refreshes while any of its entries is active. */
export const RESEARCH_LIST_POLL_INTERVAL_MS = 10_000;

/** History entries fetched per page. */
export const RESEARCH_LIST_PAGE_SIZE = 20;

// ---------------------------------------------------------------------------
// Normalization: never trust an LLM-written document to have every key.
// ---------------------------------------------------------------------------

type Loose = Record<string, unknown>;

function asRecord(value: unknown): Loose {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Loose)
    : {};
}

/**
 * Readable text of a memo value: a string as written, a number, the values
 * of a list or an object joined; never « [object Object] ».
 */
function str(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number")
    return Number.isFinite(value) ? String(value) : "";
  if (Array.isArray(value)) return value.map(str).filter(Boolean).join(", ");
  if (value && typeof value === "object") {
    return Object.values(value).map(str).filter(Boolean).join(" — ");
  }
  return "";
}

/** A finite number, or a string that is exactly one; otherwise null. */
function finite(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && /^\s*-?\d+(\.\d+)?\s*$/.test(value)) {
    return Number(value);
  }
  return null;
}

function count(value: unknown): number | null {
  const parsed = finite(value);
  return parsed !== null && parsed >= 0 ? parsed : null;
}

function num(value: unknown): number {
  return finite(value) ?? 0;
}

/** A boolean field that may arrive as a bool, a number or text. */
function flag(value: unknown): boolean {
  if (typeof value === "boolean") return value;
  if (typeof value === "number") return value !== 0;
  return (
    typeof value === "string" &&
    ["true", "1", "yes"].includes(value.trim().toLowerCase())
  );
}

function strList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map(str).filter((entry) => entry.trim().length > 0);
}

/** Objects of an array mapped with `map`; anything that is not an object is skipped. */
function list<T>(value: unknown, map: (item: Loose) => T): T[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item) => item && typeof item === "object" && !Array.isArray(item))
    .map((item) => map(item as Loose));
}

function normalizeVerification(raw: unknown): MemoVerification | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const v = raw as Loose;
  const citationsTotal = count(v.citations_total);
  const citationsVerified = count(v.citations_verified);
  const quotesTotal = count(v.quotes_total);
  const quotesVerified = count(v.quotes_verified);
  if (
    citationsTotal === null ||
    citationsVerified === null ||
    quotesTotal === null ||
    quotesVerified === null
  ) {
    return null;
  }
  return {
    citations_total: citationsTotal,
    citations_verified: Math.min(citationsVerified, citationsTotal),
    quotes_total: quotesTotal,
    quotes_verified: Math.min(quotesVerified, quotesTotal),
    removed: count(v.removed),
    unverified: count(v.unverified),
    unsupported_statements: strList(v.unsupported_statements),
    warnings: strList(v.warnings),
  };
}

const RATINGS = ["good", "uncertain", "poor"] as const;

function normalizeAssessment(raw: unknown): MemoAssessment | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const assessment = raw as Loose;
  const chances = asRecord(assessment.chances);
  const confidence = asRecord(assessment.confidence);
  const next = asRecord(assessment.next_action);
  const result: MemoAssessment = {
    scenarios: list(assessment.scenarios, (scenario) => ({
      id: str(scenario.id),
      condition: str(scenario.condition),
      outcome: str(scenario.outcome),
      rating: RATINGS.find((rating) => rating === scenario.rating) ?? ("" as const),
      amount_range: str(scenario.amount_range),
      citations: strList(scenario.citations),
    })).filter((scenario) => scenario.condition || scenario.outcome),
    chances: RATINGS.includes(chances.rating as ChancesRating)
      ? { rating: chances.rating as ChancesRating, reason: str(chances.reason) }
      : null,
    confidence: CONFIDENCES.includes(confidence.level as IssueConfidence)
      ? {
          level: confidence.level as IssueConfidence,
          reason: str(confidence.reason),
        }
      : null,
    next_action: str(next.action)
      ? {
          action: str(next.action),
          deadline: str(next.deadline),
          citations: strList(next.citations),
        }
      : null,
  };
  return result.scenarios.length ||
    result.chances ||
    result.confidence ||
    result.next_action
    ? result
    : null;
}

function normalizeDraft(raw: unknown): MemoDraft | null {
  const draft = asRecord(raw);
  const outline = strList(draft.outline);
  return outline.length ? { title: str(draft.title), outline } : null;
}

function normalizeComparable(item: Loose): AmountComparable | null {
  const amount = finite(item.amount);
  if (amount === null) return null;
  return {
    source_id: str(item.source_id),
    court: str(item.court),
    year: count(item.year),
    amount,
    currency: str(item.currency),
    unit: oneOf(item.unit, UNITS, "total"),
    canton: str(item.canton),
    kind: oneOfOrNull(item.kind, KINDS),
    days: count(item.days),
    months: count(item.months),
    daily_rate: finite(item.daily_rate),
    basis: str(item.basis),
    context: str(item.context),
  };
}

function normalizeLevels(
  raw: unknown,
): Partial<Record<CourtLevel, LevelCoverage>> {
  const levels = asRecord(raw);
  const result: Partial<Record<CourtLevel, LevelCoverage>> = {};
  for (const level of LEVELS) {
    if (levels[level] && typeof levels[level] === "object") {
      const entry = asRecord(levels[level]);
      result[level] = {
        found: count(entry.found),
        read: count(entry.read),
        retained: count(entry.retained),
      };
    }
  }
  return result;
}

function oneOf<T extends string>(
  value: unknown,
  allowed: readonly T[],
  fallback: T,
): T {
  return allowed.includes(value as T) ? (value as T) : fallback;
}

/** `value` when it is one of `allowed`, otherwise null (absent in the contract). */
function oneOfOrNull<T extends string>(
  value: unknown,
  allowed: readonly T[],
): T | null {
  return allowed.includes(value as T) ? (value as T) : null;
}

const LEVELS = [
  "federal",
  "cantonal",
  "international",
  "administrative",
  "arbitration",
] as const;
const CONFIDENCES = ["high", "medium", "low"] as const;
const UNITS = ["per_day", "per_month", "total", "percent"] as const;
const RATE_UNITS = ["per_day", "per_month"] as const;
const QUANTITY_UNITS = ["day", "month"] as const;
const STANCES = ["favourable", "adverse", "mixed", "neutral"] as const;
const RELEVANCE_LEVELS = ["high", "medium", "low"] as const;
const KINDS = ["awarded", "claimed", "costs", "other"] as const;
const PREVIEW_STATUSES = ["pending", "read", "failed"] as const;

/** One decision of the memo (or of the preview, where `id` is empty). */
function normalizeCaseLaw(decision: Loose): MemoCaseLaw {
  return {
    id: str(decision.id),
    source: str(decision.source),
    record_key: str(decision.record_key),
    court: str(decision.court),
    level: oneOf(decision.level, LEVELS, "cantonal"),
    canton: str(decision.canton),
    citation: str(decision.citation),
    decision_date: str(decision.decision_date) || null,
    language: str(decision.language),
    url: httpUrl(decision.url),
    holding: str(decision.holding),
    outcome: str(decision.outcome),
    facts: str(decision.facts),
    relevance: str(decision.relevance),
    pinpoint: str(decision.pinpoint),
    quote: str(decision.quote),
    quote_verified: decision.quote_verified === true,
    points: list(decision.points, (point) => ({
      rule: str(point.rule),
      quote: str(point.quote),
      pinpoint: str(point.pinpoint),
      quote_verified: point.quote_verified === true,
    })).filter((point) => point.rule || point.quote),
    cited: strList(decision.cited),
    // An amount that is not a number is dropped, never shown as 0.
    amounts: list(decision.amounts, (amount) => ({
      amount: finite(amount.amount),
      currency: str(amount.currency),
      unit: oneOf(amount.unit, UNITS, "total"),
      kind: oneOfOrNull(amount.kind, KINDS),
      context: str(amount.context),
      days: count(amount.days),
      months: count(amount.months),
      basis: str(amount.basis),
    })).filter((amount): amount is DecisionAmount => amount.amount !== null),
    stance: oneOfOrNull(decision.stance, STANCES),
    relevance_level: oneOfOrNull(decision.relevance_level, RELEVANCE_LEVELS),
    issues: strList(decision.issues),
    // Only an explicit true counts: these are claims about the decision.
    leading: decision.leading === true,
    former_law: decision.former_law === true,
    former_law_note:
      decision.former_law === true ? str(decision.former_law_note) : "",
    cited_in_body:
      typeof decision.cited_in_body === "boolean"
        ? decision.cited_in_body
        : null,
  };
}

/** A rate of the calculation; null when it has no amount. */
function normalizeRate(raw: unknown): CalculationRate | null {
  const rate = asRecord(raw);
  const amount = finite(rate.amount);
  return amount === null
    ? null
    : {
        amount,
        currency: str(rate.currency),
        unit: oneOf(rate.unit, RATE_UNITS, "per_day"),
        citations: strList(rate.citations),
      };
}

/** One summary of a line's practice; null when absent or malformed. */
function normalizePracticeSummary(raw: unknown): PracticeSummary | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const summary = raw as Loose;
  const low = finite(summary.low);
  const high = finite(summary.high);
  const decisions = count(summary.decisions);
  if (low === null || high === null || !decisions) return null;
  return {
    low,
    high,
    median: finite(summary.median),
    decisions,
    citations: strList(summary.citations),
  };
}

/** A line's practice, with the forum's courts apart; null when absent. */
function normalizePractice(raw: unknown): CalculationPractice | null {
  const found = normalizePracticeSummary(raw);
  if (!found) return null;
  const forumRaw = (raw as Loose).forum;
  const forum = normalizePracticeSummary(forumRaw);
  return {
    ...found,
    forum: forum ? { ...forum, canton: str((forumRaw as Loose).canton) } : null,
  };
}

/** The checked amount calculation; null when absent or empty. */
function normalizeCalculation(raw: unknown): AmountCalculation | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const calculation = raw as Loose;
  // Only an explicit true counts: a figure is shown only once checked.
  const determined = calculation.determined === true;
  const result: AmountCalculation = {
    text: str(calculation.text),
    basis: str(calculation.basis),
    components: list(calculation.components, (component) => ({
      label: str(component.label),
      basis: str(component.basis),
      quantity: count(component.quantity),
      quantity_high: count(component.quantity_high),
      unit: oneOf(component.unit, QUANTITY_UNITS, "day"),
      rate: normalizeRate(component.rate),
      low_rate: normalizeRate(component.low_rate),
      base: str(component.base),
      practice: normalizePractice(component.practice),
      low: determined ? finite(component.low) : null,
      high: determined ? finite(component.high) : null,
      citations: strList(component.citations),
    })).filter((component) => component.label || component.rate),
    days: count(calculation.days),
    rate: normalizeRate(calculation.rate),
    low_rate: normalizeRate(calculation.low_rate),
    // An undetermined calculation never shows a figure.
    low: determined ? finite(calculation.low) : null,
    high: determined ? finite(calculation.high) : null,
    currency: str(calculation.currency),
    interest: str(calculation.interest),
    citations: strList(calculation.citations),
    determined,
    reason: str(calculation.reason),
    missing_bases: strList(calculation.missing_bases),
    // Only an explicit true counts, and only on a checked figure.
    ceiling: determined && calculation.ceiling === true,
  };
  return result.text ||
    result.reason ||
    result.components.length ||
    result.low !== null ||
    result.high !== null
    ? result
    : null;
}

function searchQueries(value: unknown): SearchTraceQuery[] {
  return list(value, (query) => ({
    language: str(query.language),
    query: str(query.query),
    kind: (SEARCH_KINDS as readonly unknown[]).includes(query.kind)
      ? (query.kind as SearchKind)
      : null,
    issues: strList(query.issues),
  })).filter((query) => query.query.trim().length > 0);
}

function foundDecision(entry: Loose): FoundDecision {
  return {
    citation: str(entry.citation),
    source: str(entry.source),
    record_key: str(entry.record_key),
    court: str(entry.court),
    level: oneOfOrNull(entry.level, LEVELS),
    canton: str(entry.canton),
    decision_date: str(entry.decision_date),
    language: str(entry.language),
    title: str(entry.title),
    rank: count(entry.rank),
    issues: strList(entry.issues),
    read: entry.read === true,
  };
}

/** `search_trace.found`, else the trace's `candidates.ranked`. */
function foundDecisions(trace: Loose): FoundDecision[] {
  const usable = (entry: FoundDecision) =>
    entry.source.length > 0 && entry.record_key.length > 0;
  const found = list(trace.found, foundDecision).filter(usable);
  if (found.length > 0) return found;
  return list(asRecord(trace.candidates).ranked, foundDecision).filter(usable);
}

/** The lawyer's selection as the run applied it; null without one. */
function normalizeLawyerTrace(raw: unknown): LawyerTrace | null {
  const trace = asRecord(raw);
  const result = {
    read: strList(trace.read),
    not_found: strList(trace.not_found),
    excluded: count(trace.excluded) ?? 0,
  };
  return result.read.length || result.not_found.length || result.excluded
    ? result
    : null;
}

/** The corpus analysis the server reports; null without one. */
export function normalizeAnalysis(raw: unknown): ResearchAnalysis | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const analysis = raw as Loose;
  const projectId = num(analysis.project_id);
  if (projectId <= 0) return null;
  return {
    project_id: projectId,
    mode: analysis.mode === "keywords" ? "keywords" : "found",
    query: str(analysis.query),
    is_finish: analysis.is_finish === true,
    is_running: analysis.is_running === true,
    step: str(analysis.step),
    total_documents: num(analysis.total_documents),
    collected_documents: num(analysis.collected_documents),
  };
}

/** Fill every missing memo field with an empty default of the right shape. */
export function normalizeMemo(raw: unknown): ResearchMemo {
  const memo = asRecord(raw);
  const facts = asRecord(memo.facts);
  const amounts = asRecord(memo.amounts);
  const args = asRecord(memo.arguments);
  const prep = asRecord(memo.court_preparation);
  const trace = asRecord(memo.search_trace);

  return {
    language: str(memo.language) || "fr",
    title: str(memo.title),
    short_answer: str(memo.short_answer),
    assessment: normalizeAssessment(memo.assessment),
    facts: {
      established: strList(facts.established),
      summary: str(facts.summary),
      assumptions: strList(facts.assumptions),
      missing_facts: strList(facts.missing_facts),
    },
    issues: list(memo.issues, (issue) => ({
      id: str(issue.id),
      question: str(issue.question),
      analysis: str(issue.analysis),
      conclusion: str(issue.conclusion),
      confidence: oneOf(issue.confidence, CONFIDENCES, "medium"),
      citations: strList(issue.citations),
    })),
    legal_bases: list(memo.legal_bases, (basis) => ({
      id: str(basis.id),
      label: str(basis.label),
      sr: str(basis.sr),
      act: str(basis.act),
      article: str(basis.article),
      paragraph: str(basis.paragraph),
      letter: str(basis.letter),
      heading: str(basis.heading),
      text: str(basis.text),
      url: httpUrl(basis.url),
      canton: str(basis.canton),
      relevance: str(basis.relevance),
    })),
    case_law: list(memo.case_law, normalizeCaseLaw),
    amounts: {
      summary: str(amounts.summary),
      calculation: normalizeCalculation(amounts.calculation),
      items: list(amounts.items, (item) => ({
        label: str(item.label),
        value: str(item.value),
        citations: strList(item.citations),
        days: count(item.days),
        basis: str(item.basis),
      })),
      comparables: list(amounts.comparables, normalizeComparable).filter(
        (row): row is AmountComparable => row !== null,
      ),
    },
    arguments: {
      for: list(args.for, (arg) => ({
        text: str(arg.text),
        citations: strList(arg.citations),
      })),
      against: list(args.against, (arg) => ({
        text: str(arg.text),
        citations: strList(arg.citations),
      })),
    },
    procedure: list(memo.procedure, (step) => ({
      step: str(step.step),
      details: str(step.details),
      deadline: str(step.deadline),
      deadline_short: str(step.deadline_short),
      trigger: str(step.trigger),
      authority: str(step.authority),
      citations: strList(step.citations),
    })),
    court_preparation: {
      checklist: strList(prep.checklist),
      evidence: strList(prep.evidence),
      client_questions: strList(prep.client_questions),
      pleading_outline: strList(prep.pleading_outline),
    },
    next_steps: list(memo.next_steps, (step) => ({
      action: str(step.action),
      deadline: str(step.deadline),
      deadline_short: str(step.deadline_short),
      trigger: str(step.trigger),
      authority: str(step.authority),
      forfeiture: step.forfeiture === true,
      citations: strList(step.citations),
    })).filter((step) => step.action),
    to_complete: list(memo.to_complete, (entry) => ({
      theme: str(entry.theme),
      stakes: str(entry.stakes),
      questions: strList(entry.questions),
      documents: strList(entry.documents),
    })).filter((entry) => entry.questions.length || entry.documents.length),
    risks: strList(memo.risks),
    conclusions: strList(memo.conclusions),
    draft: normalizeDraft(memo.draft),
    gaps: strList(memo.gaps),
    follow_up_questions: strList(memo.follow_up_questions),
    verification: normalizeVerification(memo.verification),
    search_trace: {
      queries: searchQueries(trace.queries),
      dropped: searchQueries(trace.dropped),
      similar: searchQueries(trace.similar),
      forum_canton: str(trace.forum_canton),
      lawyer: normalizeLawyerTrace(trace.lawyer),
      regime_changes: list(trace.regime_changes, (change) => ({
        act: str(change.act),
        since: str(change.since),
      })).filter((change) => change.since.length > 0),
      sources_searched: strList(trace.sources_searched),
      sources_without_results: strList(trace.sources_without_results),
      levels: normalizeLevels(trace.levels),
      decisions_considered: count(trace.decisions_considered),
      statutes_considered: count(trace.statutes_considered),
      found: foundDecisions(trace),
    },
    disclaimer: str(memo.disclaimer),
  };
}

/** The partial results of a running research; null when there are none. */
export function normalizePreview(raw: unknown): ResearchPreview | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const preview = raw as Loose;
  return {
    language: str(preview.language),
    missing_facts: strList(preview.missing_facts),
    issues: list(preview.issues, (issue) => ({
      id: str(issue.id),
      question: str(issue.question),
    })).filter((issue) => issue.question),
    statutes: list(preview.statutes, (statute) => ({
      id: str(statute.id),
      label: str(statute.label),
      act: str(statute.act),
      article: str(statute.article),
      heading: str(statute.heading),
      url: httpUrl(statute.url),
      from_plan: statute.from_plan !== false,
    })).filter((statute) => statute.label),
    decisions_found: count(preview.decisions_found),
    decisions: list(preview.decisions, (decision) => ({
      ...normalizeCaseLaw(decision),
      id: "",
      status: oneOf(decision.status, PREVIEW_STATUSES, "pending"),
    })),
    found: list(preview.found, foundDecision).filter(
      (entry) => entry.source.length > 0 && entry.record_key.length > 0,
    ),
  };
}

const STATUSES = ["pending", "running", "completed", "failed"] as const;
const STAGES = [...RESEARCH_STAGES, "done"] as const;

/** Normalize a research object; the memo is normalized when present. */
export function normalizeResearch(raw: unknown): Research {
  const research = asRecord(raw);
  const options = asRecord(research.options);
  const parent = research.parent;
  return {
    id: num(research.id),
    question: str(research.question),
    facts: list(research.facts, (fact) => ({
      question: str(fact.question),
      answer: str(fact.answer),
    })).filter((fact) => fact.answer),
    title: str(research.title),
    status: oneOf(research.status, STATUSES, "pending"),
    stage: STAGES.includes(research.stage as ResearchStage)
      ? (research.stage as ResearchStage)
      : null,
    progress: num(research.progress),
    message: str(research.message),
    error: str(research.error),
    parent: parent == null || parent === "" ? null : num(parent),
    options: {
      sources: strList(options.sources),
      languages: strList(options.languages),
      read: lawyerDecisions(options.read),
      exclude: lawyerDecisions(options.exclude),
    },
    created_at: str(research.created_at),
    updated_at: str(research.updated_at),
    preview: normalizePreview(research.preview),
    result: research.result ? normalizeMemo(research.result) : null,
    analysis: normalizeAnalysis(research.analysis),
    shared_by: str(research.shared_by) || null,
  };
}

function normalizeSummary(raw: unknown): ResearchSummary {
  const summary = asRecord(raw);
  const parent = summary.parent;
  return {
    id: num(summary.id),
    question: str(summary.question),
    title: str(summary.title),
    status: oneOf(summary.status, STATUSES, "pending"),
    stage: STAGES.includes(summary.stage as ResearchStage)
      ? (summary.stage as ResearchStage)
      : null,
    progress: num(summary.progress),
    created_at: str(summary.created_at),
    parent: parent == null || parent === "" ? null : num(parent),
    shared_by: str(summary.shared_by) || null,
  };
}

/** Normalize a feedback object; anything unreadable is left empty. */
export function normalizeFeedback(raw: unknown): ResearchFeedback {
  const feedback = asRecord(raw);
  const rating = feedback.rating;
  return {
    rating: rating === 1 || rating === -1 ? rating : null,
    comment: str(feedback.comment),
    not_relevant: [...new Set(strList(feedback.not_relevant))],
    updated_at: str(feedback.updated_at) || null,
  };
}

/** Normalize a decision object; its `url` is kept only when it is http(s). */
export function normalizeDecision(raw: unknown): Decision {
  const decision = asRecord(raw);
  return {
    source: str(decision.source),
    record_key: str(decision.record_key),
    court: str(decision.court),
    level: str(decision.level),
    canton: str(decision.canton),
    citation: str(decision.citation),
    decision_date: str(decision.decision_date) || null,
    language: str(decision.language),
    title: str(decision.title),
    url: httpUrl(decision.url),
    credit: str(decision.credit).trim(),
    ocr: flag(decision.ocr),
    unofficial_translation: flag(decision.unofficial_translation),
    text: str(decision.text),
    links: normalizeLinks(decision.links),
    sections: normalizeSections(decision.sections),
    outcome: normalizeOutcome(decision.outcome),
  };
}

// ---------------------------------------------------------------------------
// Session expiry
// ---------------------------------------------------------------------------

/**
 * Await an API call; a 401/403 means the session expired (DRF answers 403
 * to logged-out users), so the user is sent to log in again.
 */
async function withSession<T>(request: Promise<T>, next?: string): Promise<T> {
  try {
    return await request;
  } catch (error) {
    if (isSessionError(error)) redirectToLogin(next);
    throw error;
  }
}

// ---------------------------------------------------------------------------
// URLs and fetchers
// ---------------------------------------------------------------------------

/**
 * Encode a record key as ONE path segment: `/` becomes `%2F`, so keys with
 * slashes, `%` or `..` survive URL normalization and are decoded exactly
 * once on the other side.
 */
export function encodeRecordKey(recordKey: string): string {
  return encodeURIComponent(recordKey);
}

function decodeSegment(segment: string): string | null {
  try {
    return decodeURIComponent(segment);
  } catch {
    return null;
  }
}

/**
 * Source and record key of a decision viewer path
 * (`/decision/<source>/<record key>/`), decoding each segment once. Hand-typed
 * keys with plain slashes are accepted too.
 */
export function parseDecisionPath(
  pathname: string,
): { source: string; recordKey: string } | null {
  const segments = pathname.split("/");
  // ["", "decision", source, ...key segments, ""]
  if (segments[1] !== "decision" || segments.length < 4) return null;
  const keySegments = segments.slice(3);
  if (keySegments[keySegments.length - 1] === "") keySegments.pop();
  const source = decodeSegment(segments[2] ?? "");
  const parts = keySegments.map(decodeSegment);
  if (!source || parts.length === 0 || parts.some((part) => part === null)) {
    return null;
  }
  const recordKey = parts.join("/");
  return recordKey ? { source, recordKey } : null;
}

/** The exported memo's file format: Word, or PDF converted from it. */
export type ReportFormat = "docx" | "pdf";

/** The note, which says each thing once, or the full dossier. */
export type ReportMode = "note" | "full";

/** The export of a research memo (`report.docx/?mode=note`). */
export function researchReportUrl(
  apiUrls: ApiUrls,
  id: number,
  format: ReportFormat,
  mode: ReportMode,
): string {
  return `${apiUrls.researchBase}${id}/report.${format}/?mode=${mode}`;
}

/**
 * Router state set by in-app links to the decision viewer, so its Back button
 * knows it can return to the previous page (the memo) with `navigate(-1)`.
 */
export const DECISION_LINK_STATE = { fromApp: true } as const;

/** Whether router state says the viewer was opened from inside the app. */
export function openedFromApp(state: unknown): boolean {
  return (
    typeof state === "object" &&
    state !== null &&
    (state as { fromApp?: unknown }).fromApp === true
  );
}

/** In-app path of the decision viewer for one case-law document. */
export function decisionPath(
  source: string,
  recordKey: string,
  highlight?: string,
): string {
  const path = `/decision/${encodeURIComponent(source)}/${encodeRecordKey(
    recordKey,
  )}/`;
  const term = highlight?.trim();
  return term ? `${path}?q=${encodeURIComponent(term)}` : path;
}

/** One page of the history: the newest, or those older than `before`. */
export async function fetchResearchList(
  apiUrls: ApiUrls,
  { before = null, q = "" }: { before?: number | null; q?: string } = {},
): Promise<ResearchListPage> {
  const params = new URLSearchParams({
    page_size: String(RESEARCH_LIST_PAGE_SIZE),
  });
  if (before !== null) params.set("before", String(before));
  if (q) params.set("q", q);
  const envelope = asRecord(
    await withSession(
      api.get<unknown>(`${apiUrls.researchBase}?${params.toString()}`),
    ),
  );
  const results = Array.isArray(envelope.results)
    ? envelope.results.map(normalizeSummary)
    : [];
  const next = count(envelope.next);
  return {
    count: count(envelope.count) ?? results.length,
    next: next && next > 0 ? next : null,
    active: count(envelope.active) ?? 0,
    results,
  };
}

export async function fetchResearch(
  apiUrls: ApiUrls,
  id: number,
): Promise<Research> {
  return normalizeResearch(
    await withSession(api.get<unknown>(`${apiUrls.researchBase}${id}/`)),
  );
}

export async function createResearch(
  apiUrls: ApiUrls,
  payload: CreateResearchPayload,
): Promise<Research> {
  const question = normalizeQuestion(payload.question);
  const body: CreateResearchPayload = { question };
  if (payload.sources?.length) body.sources = payload.sources;
  if (payload.languages?.length) body.languages = payload.languages;
  if (payload.parent != null) body.parent = payload.parent;
  const facts = (payload.facts ?? [])
    .map((fact) => ({ question: fact.question, answer: fact.answer.trim() }))
    .filter((fact) => fact.answer);
  if (facts.length) body.facts = facts;
  // After logging in again, come back to the composer with the question.
  const next = routes.newDossier(question);
  try {
    return normalizeResearch(
      await withSession(api.post<unknown>(apiUrls.researchBase, body), next),
    );
  } catch (error) {
    if (isSessionError(error)) {
      storeDraft({
        question,
        facts,
        sources: body.sources ?? [],
        languages: body.languages ?? [],
        parent: body.parent ?? null,
      });
    }
    throw error;
  }
}

/**
 * The three to five facts to ask before researching `question`
 * (« Préciser les faits »), in the question's language.
 */
export async function fetchKeyQuestions(
  apiUrls: ApiUrls,
  question: string,
): Promise<KeyQuestion[]> {
  const raw = asRecord(
    await withSession(
      api.post<unknown>(`${apiUrls.researchBase}intake/`, {
        question: normalizeQuestion(question),
      }),
    ),
  );
  return list(raw.questions, (item) => ({
    question: str(item.question),
    why: str(item.why),
  })).filter((item) => item.question);
}

export function deleteResearch(apiUrls: ApiUrls, id: number): Promise<null> {
  return withSession(api.delete<null>(`${apiUrls.researchBase}${id}/`));
}

/**
 * Start the same question again as a new research (same options); with
 * `selection`, reading the decisions the lawyer chose first and never the
 * ones set aside (without it, those of the research run again are kept).
 */
export async function rerunResearch(
  apiUrls: ApiUrls,
  id: number,
  selection?: LawyerSelection,
): Promise<Research> {
  return normalizeResearch(
    await withSession(
      api.post<unknown>(`${apiUrls.researchBase}${id}/rerun/`, selection),
    ),
  );
}

function lawyerDecisions(value: unknown): LawyerDecision[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (typeof item !== "object" || item === null) return [];
    const d = item as Record<string, unknown>;
    return typeof d.source === "string" && typeof d.record_key === "string"
      ? [
          {
            source: d.source,
            record_key: d.record_key,
            citation: typeof d.citation === "string" ? d.citation : "",
          },
        ]
      : [];
  });
}

/** Start the corpus analysis of a research's decisions, or get the one there is. */
/** A keyword search to analyse instead of the decisions found. */
export interface AnalysisKeywords {
  query: string;
  natural_language_query: string;
  selected_indices: string[];
  range_begin_date: string;
  range_end_date: string;
}

export interface AnalysisRequest {
  keywords?: AnalysisKeywords;
  /** Delete the analysis there is (map and questions) first. */
  replace?: boolean;
}

export async function startAnalysis(
  apiUrls: ApiUrls,
  id: number,
  request: AnalysisRequest = {},
): Promise<ResearchAnalysis | null> {
  const body = asRecord(
    await withSession(
      api.post<unknown>(`${apiUrls.researchBase}${id}/analysis/`, request),
    ),
  );
  return normalizeAnalysis(body.analysis);
}

function feedbackUrl(apiUrls: ApiUrls, id: number): string {
  return `${apiUrls.researchBase}${id}/feedback/`;
}

export async function fetchFeedback(
  apiUrls: ApiUrls,
  id: number,
): Promise<ResearchFeedback> {
  return normalizeFeedback(
    await withSession(api.get<unknown>(feedbackUrl(apiUrls, id))),
  );
}

export async function saveFeedback(
  apiUrls: ApiUrls,
  id: number,
  feedback: ResearchFeedbackInput,
): Promise<ResearchFeedback> {
  return normalizeFeedback(
    await withSession(
      api.put<unknown>(feedbackUrl(apiUrls, id), {
        rating: feedback.rating,
        comment: feedback.comment,
        not_relevant: feedback.not_relevant,
      }),
    ),
  );
}

export async function fetchDecision(
  apiUrls: ApiUrls,
  source: string,
  recordKey: string,
): Promise<Decision> {
  const url = `${apiUrls.decisionsBase}${encodeURIComponent(
    source,
  )}/${encodeRecordKey(recordKey)}/`;
  return normalizeDecision(await withSession(api.get<unknown>(url)));
}

export function fetchStatute(
  apiUrls: ApiUrls,
  act: string,
  article: string,
  lang: string,
): Promise<StatuteArticle> {
  const params = new URLSearchParams({ lang });
  return withSession(
    api.get<StatuteArticle>(
      `${apiUrls.statutesBase}${encodeURIComponent(act)}/${encodeURIComponent(
        article,
      )}/?${params.toString()}`,
    ),
  );
}

// ---------------------------------------------------------------------------
// Query keys and hooks
// ---------------------------------------------------------------------------

export const researchKeys = {
  all: ["research"] as const,
  /** Every history list, whatever its filter. */
  lists: () => ["research", "list"] as const,
  list: (q: string) => ["research", "list", q] as const,
  /** The first page of a history list, polled while a research runs. */
  listHead: (q: string) => ["research", "list-head", q] as const,
  detail: (id: number) => ["research", "detail", id] as const,
  feedback: (id: number) => ["research", "feedback", id] as const,
  decision: (source: string, recordKey: string) =>
    ["decision", source, recordKey] as const,
  statute: (act: string, article: string, lang: string) =>
    ["statute", act, article, lang] as const,
};

/** How long after its memo a research is read again for its themes. */
export const THEMES_START_WINDOW_MS = 60_000;

/**
 * Poll an active research every ~2 s; stop once it is completed or failed,
 * or once a request has failed for good: 404 (deleted), 401/403 (session
 * expired) or a server error that outlasted the retries with backoff.
 */
export function researchRefetchInterval(
  query: Query<Research, Error, Research, readonly unknown[]>,
): number | false {
  if (query.state.status === "error") return false;
  const research = query.state.data;
  if (isResearchActive(research?.status)) return RESEARCH_POLL_INTERVAL_MS;
  // The themes start once the memo is stored, just after the status the
  // last poll saw: keep reading the research a little until they show.
  return research?.status === "completed" &&
    !research.analysis &&
    Date.now() - Date.parse(research.updated_at) < THEMES_START_WINDOW_MS
    ? RESEARCH_POLL_INTERVAL_MS
    : false;
}

type ResearchListData = InfiniteData<ResearchListPage, number | null>;

/**
 * `data` with a fresh copy of its first page (`head`) merged in: the rows
 * the head covers (ids down to its oldest row, or all when it is the whole
 * list) come from it — new, changed or deleted —, older rows stay as
 * loaded, so the pages already shown are kept without fetching them again.
 */
export function withFreshHead(
  data: ResearchListData,
  head: ResearchListPage,
): ResearchListData {
  const [first, ...rest] = data.pages;
  if (!first || head.next === null)
    return { pages: [head], pageParams: [null] };
  const fresh = new Set(head.results.map((row) => row.id));
  const oldest = Math.min(...head.results.map((row) => row.id));
  const older = (page: ResearchListPage) =>
    page.results.filter((row) => row.id < oldest && !fresh.has(row.id));
  const results = [...head.results, ...older(first)];
  return {
    ...data,
    pages: [
      {
        ...head,
        results,
        next: first.next === null ? null : results[results.length - 1].id,
      },
      ...rest.map((page) => ({ ...page, results: older(page) })),
    ],
  };
}

/**
 * The history, newest first, one server page at a time (`fetchNextPage`),
 * filtered on the server by `search`. Pages are cut by id, so research
 * created or deleted meanwhile never repeats or skips a row. While the
 * server reports a pending or running research, only the first page is
 * polled (every 10 s, not in background tabs) and merged into the list.
 */
export function useResearchList(search = "") {
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  const q = search.trim();
  const list = useInfiniteQuery({
    queryKey: researchKeys.list(q),
    queryFn: ({ pageParam }) =>
      fetchResearchList(apiUrls, { before: pageParam, q }),
    initialPageParam: null as number | null,
    getNextPageParam: (lastPage) => lastPage.next ?? undefined,
    // While the filter changes, keep showing the previous rows.
    placeholderData: keepPreviousData,
    retry: retryTransient,
    retryDelay,
  });
  const firstPage = list.isPlaceholderData ? undefined : list.data?.pages[0];
  const listUpdatedAt = list.dataUpdatedAt;
  const head = useQuery({
    queryKey: researchKeys.listHead(q),
    queryFn: () => fetchResearchList(apiUrls, { q }),
    enabled: (firstPage?.active ?? 0) > 0,
    // The list has just fetched this page: the first poll waits.
    initialData: firstPage,
    initialDataUpdatedAt: listUpdatedAt,
    staleTime: RESEARCH_LIST_POLL_INTERVAL_MS,
    refetchInterval: (query) =>
      query.state.status !== "error" && (query.state.data?.active ?? 0) > 0
        ? RESEARCH_LIST_POLL_INTERVAL_MS
        : false,
    retry: retryTransient,
    retryDelay,
  });
  const { data: headData, dataUpdatedAt: headUpdatedAt } = head;
  useEffect(() => {
    // Only a poll newer than the list changes it.
    if (!headData || headUpdatedAt <= listUpdatedAt) return;
    queryClient.setQueryData<ResearchListData>(
      researchKeys.list(q),
      (data) => data && withFreshHead(data, headData),
    );
  }, [headData, headUpdatedAt, listUpdatedAt, q, queryClient]);
  const { refetch: refetchHead } = head;
  return {
    ...list,
    /** Why the progress shown stopped refreshing, or null. */
    pollError: head.error,
    isPollRetrying: head.isFetching,
    retryPoll: () => void refetchHead(),
  };
}

/** A research summary from any history list already in the cache. */
export function cachedResearchSummary(
  queryClient: QueryClient,
  id: number,
): ResearchSummary | undefined {
  for (const [, data] of queryClient.getQueriesData<ResearchListData>({
    queryKey: researchKeys.lists(),
  })) {
    for (const page of data?.pages ?? []) {
      const found = page.results.find((row) => row.id === id);
      if (found) return found;
    }
  }
  return undefined;
}

export function useResearch(id: number | null) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: researchKeys.detail(id ?? 0),
    queryFn: () => fetchResearch(apiUrls, id as number),
    enabled: id != null && id > 0,
    // Results are immutable once completed, but a running one changes every
    // poll, so never serve a stale copy.
    staleTime: 0,
    retry: retryTransient,
    retryDelay,
    refetchInterval: researchRefetchInterval,
    // Polled in a hidden tab too: its title shows the progress, and the end
    // is notified there (`lib/notify.ts`).
    refetchIntervalInBackground: true,
  });
}

/**
 * A mutation that starts a research. Each one is a paid job, so `start`
 * ignores calls while a request is in flight: a double click, or two chips
 * tapped in a row, can never create two jobs (the guard is synchronous,
 * unlike `isPending`).
 */
function useStartResearch<TVariables>(
  request: (variables: TVariables) => Promise<Research>,
) {
  const queryClient = useQueryClient();
  const inFlight = useRef(false);
  const mutation = useMutation({
    mutationFn: request,
    onSuccess: (research) => {
      queryClient.setQueryData(researchKeys.detail(research.id), research);
      void queryClient.invalidateQueries({ queryKey: researchKeys.lists() });
    },
  });
  const { mutate } = mutation;
  const start = useCallback(
    (variables: TVariables, onSuccess?: (research: Research) => void) => {
      if (inFlight.current) return;
      inFlight.current = true;
      mutate(variables, {
        onSuccess,
        onSettled: () => {
          inFlight.current = false;
        },
      });
    },
    [mutate],
  );
  return { ...mutation, start };
}

/** Start a new research (`start(payload, onSuccess)`). */
export function useCreateResearch() {
  const { api: apiUrls } = useAppContext();
  return useStartResearch((payload: CreateResearchPayload) =>
    createResearch(apiUrls, payload),
  );
}

/** Ask for the key questions of a question (no research is started). */
export function useKeyQuestions() {
  const { api: apiUrls } = useAppContext();
  return useMutation({
    mutationFn: (question: string) => fetchKeyQuestions(apiUrls, question),
  });
}

/** Run a research again with its question and options (`start(id)`). */
export function useRerunResearch() {
  const { api: apiUrls } = useAppContext();
  return useStartResearch((id: number) => rerunResearch(apiUrls, id));
}

/** Run a research again with the lawyer's selection (`start({ id, selection })`). */
export function useRerunWithSelection() {
  const { api: apiUrls } = useAppContext();
  return useStartResearch(
    ({ id, selection }: { id: number; selection: LawyerSelection }) =>
      rerunResearch(apiUrls, id, selection),
  );
}

/**
 * Start a research's corpus analysis; the research in the cache gets it,
 * so every tab of the dossier sees the project at once.
 */
export function useStartAnalysis(id: number) {
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (request: AnalysisRequest = {}) =>
      startAnalysis(apiUrls, id, request),
    onSuccess: (analysis) => {
      queryClient.setQueryData<Research>(
        researchKeys.detail(id),
        (research) => research && { ...research, analysis },
      );
    },
  });
}

export function useDeleteResearch() {
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteResearch(apiUrls, id),
    onSuccess: (_data, id) => {
      queryClient.setQueriesData<ResearchListData>(
        { queryKey: researchKeys.lists() },
        (data) =>
          data && {
            ...data,
            pages: data.pages.map((page) => ({
              ...page,
              results: page.results.filter((row) => row.id !== id),
            })),
          },
      );
      queryClient.removeQueries({ queryKey: researchKeys.detail(id) });
      queryClient.removeQueries({ queryKey: researchKeys.feedback(id) });
      void queryClient.invalidateQueries({ queryKey: researchKeys.lists() });
    },
  });
}

/** The user's feedback on a completed memo. */
export function useResearchFeedback(id: number, enabled = true) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: researchKeys.feedback(id),
    queryFn: () => fetchFeedback(apiUrls, id),
    enabled: enabled && id > 0,
    staleTime: Infinity,
    retry: retryTransient,
    retryDelay,
  });
}

/**
 * Save the whole feedback object. The cache shows the change at once; saves
 * of one research run one after the other (so the server keeps the last
 * change made), and once the last one settles the cache takes the server's
 * answer, or is reloaded when that save failed.
 */
export function useSaveFeedback(id: number) {
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  const key = researchKeys.feedback(id);
  return useMutation({
    mutationKey: key,
    mutationFn: (feedback: ResearchFeedbackInput) =>
      saveFeedback(apiUrls, id, feedback),
    scope: { id: key.join(":") },
    onMutate: async (feedback) => {
      await queryClient.cancelQueries({ queryKey: key });
      queryClient.setQueryData<ResearchFeedback>(key, (current) => ({
        ...(current ?? EMPTY_FEEDBACK),
        ...feedback,
      }));
    },
    onSettled: (saved) => {
      // This save is still counted; a later one will settle the cache.
      if (queryClient.isMutating({ mutationKey: key }) > 1) return;
      if (saved) queryClient.setQueryData(key, saved);
      else void queryClient.invalidateQueries({ queryKey: key });
    },
  });
}

export function useDecision(source: string, recordKey: string) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: researchKeys.decision(source, recordKey),
    queryFn: () => fetchDecision(apiUrls, source, recordKey),
    enabled: Boolean(source && recordKey),
    staleTime: Infinity,
    retry: retryTransient,
    retryDelay,
  });
}

export function useStatute(
  act: string,
  article: string,
  lang: string,
  enabled = true,
) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: researchKeys.statute(act, article, lang),
    queryFn: () => fetchStatute(apiUrls, act, article, lang),
    enabled: enabled && Boolean(act && article && lang),
    staleTime: Infinity,
  });
}
