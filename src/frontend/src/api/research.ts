import {
  useMutation,
  useQuery,
  useQueryClient,
  type Query,
} from "@tanstack/react-query";
import { useCallback, useRef } from "react";

import { useAppContext } from "@/hooks/use-app-context";
import { api } from "@/lib/api-client";
import { getAppContext, type ApiUrls } from "@/lib/context";
import { isSessionError, isTransientError } from "@/lib/errors";
import { assignLocation, currentPath } from "@/lib/navigation";
import { normalizeQuestion } from "@/lib/question";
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

export type CourtLevel = "federal" | "cantonal" | "international";
export type IssueConfidence = "high" | "medium" | "low";
export type AmountUnit = "per_day" | "total" | "percent";

export interface ResearchOptions {
  sources: string[];
  languages: string[];
}

/** List item returned by `GET /api/project/research/`. */
export interface ResearchSummary {
  id: number;
  question: string;
  title: string;
  status: ResearchStatus;
  created_at: string;
  parent: number | null;
}

/** Full research object (`GET /api/project/research/<id>/`). */
export interface Research {
  id: number;
  question: string;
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
  result: ResearchMemo | null;
}

export interface MemoFacts {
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
  relevance: string;
}

export interface DecisionAmount {
  amount: number;
  currency: string;
  unit: AmountUnit;
  context: string;
  /** Days of detention the amount covers, when the decision says. */
  days: number | null;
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
  amount_range: string;
  citations: string[];
}

/** The bottom line: scenarios, an estimate of the chances, the next step. */
export interface MemoAssessment {
  scenarios: AssessmentScenario[];
  chances: { rating: ChancesRating; reason: string } | null;
  next_action: { action: string; deadline: string; citations: string[] } | null;
}

/** One row of the engine-built table of comparable awards. */
export interface AmountComparable {
  source_id: string;
  court: string;
  year: number | null;
  amount: number;
  currency: string;
  unit: AmountUnit;
  days: number | null;
  daily_rate: number | null;
  basis: string;
  context: string;
}

/** Outline of the filing the memo prepares. */
export interface MemoDraft {
  title: string;
  outline: string[];
}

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
  relevance: string;
  pinpoint: string;
  quote: string;
  quote_verified: boolean;
  /** Rules the decision states (optional in the contract; [] when absent). */
  points: DecisionPoint[];
  /** Leading decisions it relies on, as plain citations (not retrieved). */
  cited: string[];
  amounts: DecisionAmount[];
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
  citations: string[];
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
  unsupported_statements: string[];
  warnings: string[];
}

/** What a case-law search looked for (see docs/legal-research.md). */
export const SEARCH_KINDS = ["forum", "rule", "adverse", "echr"] as const;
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

export interface MemoSearchTrace {
  queries: SearchTraceQuery[];
  /** Searches the cap on the number of searches left out. */
  dropped: SearchTraceQuery[];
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
  risks: string[];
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
}

export interface CreateResearchPayload {
  question: string;
  sources?: string[];
  languages?: string[];
  parent?: number;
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

/** Failed requests from a poll are retried this many times, with backoff. */
export const TRANSIENT_RETRIES = 5;

/** Backoff between retries: 2 s, 4 s, 8 s, 16 s, then 30 s. */
export function retryDelay(attempt: number): number {
  return Math.min(RESEARCH_POLL_INTERVAL_MS * 2 ** attempt, 30_000);
}

function retryTransient(failureCount: number, error: unknown): boolean {
  return isTransientError(error) && failureCount < TRANSIENT_RETRIES;
}

// ---------------------------------------------------------------------------
// Normalization: never trust an LLM-written document to have every key.
// ---------------------------------------------------------------------------

type Loose = Record<string, unknown>;

function asRecord(value: unknown): Loose {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Loose)
    : {};
}

function str(value: unknown): string {
  if (value == null) return "";
  return typeof value === "string" ? value : String(value);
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
    unsupported_statements: strList(v.unsupported_statements),
    warnings: strList(v.warnings),
  };
}

const RATINGS = ["good", "uncertain", "poor"] as const;

function normalizeAssessment(raw: unknown): MemoAssessment | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const assessment = raw as Loose;
  const chances = asRecord(assessment.chances);
  const next = asRecord(assessment.next_action);
  const result: MemoAssessment = {
    scenarios: list(assessment.scenarios, (scenario) => ({
      id: str(scenario.id),
      condition: str(scenario.condition),
      outcome: str(scenario.outcome),
      amount_range: str(scenario.amount_range),
      citations: strList(scenario.citations),
    })).filter((scenario) => scenario.condition || scenario.outcome),
    chances: RATINGS.includes(chances.rating as ChancesRating)
      ? { rating: chances.rating as ChancesRating, reason: str(chances.reason) }
      : null,
    next_action: str(next.action)
      ? {
          action: str(next.action),
          deadline: str(next.deadline),
          citations: strList(next.citations),
        }
      : null,
  };
  return result.scenarios.length || result.chances || result.next_action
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
    days: count(item.days),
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

const LEVELS = ["federal", "cantonal", "international"] as const;
const CONFIDENCES = ["high", "medium", "low"] as const;
const UNITS = ["per_day", "total", "percent"] as const;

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
      relevance: str(basis.relevance),
    })),
    case_law: list(memo.case_law, (decision) => ({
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
        context: str(amount.context),
        days: count(amount.days),
        basis: str(amount.basis),
      })).filter((amount): amount is DecisionAmount => amount.amount !== null),
    })),
    amounts: {
      summary: str(amounts.summary),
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
      citations: strList(step.citations),
    })),
    court_preparation: {
      checklist: strList(prep.checklist),
      evidence: strList(prep.evidence),
      client_questions: strList(prep.client_questions),
      pleading_outline: strList(prep.pleading_outline),
    },
    risks: strList(memo.risks),
    draft: normalizeDraft(memo.draft),
    gaps: strList(memo.gaps),
    follow_up_questions: strList(memo.follow_up_questions),
    verification: normalizeVerification(memo.verification),
    search_trace: {
      queries: searchQueries(trace.queries),
      dropped: searchQueries(trace.dropped),
      forum_canton: str(trace.forum_canton),
      regime_changes: list(trace.regime_changes, (change) => ({
        act: str(change.act),
        since: str(change.since),
      })).filter((change) => change.since.length > 0),
      sources_searched: strList(trace.sources_searched),
      sources_without_results: strList(trace.sources_without_results),
      levels: normalizeLevels(trace.levels),
      decisions_considered: count(trace.decisions_considered),
      statutes_considered: count(trace.statutes_considered),
    },
    disclaimer: str(memo.disclaimer),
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
    },
    created_at: str(research.created_at),
    updated_at: str(research.updated_at),
    result: research.result ? normalizeMemo(research.result) : null,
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
    created_at: str(summary.created_at),
    parent: parent == null || parent === "" ? null : num(parent),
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
  };
}

// ---------------------------------------------------------------------------
// Session expiry
// ---------------------------------------------------------------------------

/** Send the user to the login page, coming back to `next` afterwards. */
export function redirectToLogin(next: string = currentPath()): void {
  const { urls } = getAppContext();
  assignLocation(`${urls.login}?next=${encodeURIComponent(next)}`);
}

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

export function researchReportUrl(apiUrls: ApiUrls, id: number): string {
  return `${apiUrls.researchBase}${id}/report.docx/`;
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

export async function fetchResearchList(
  apiUrls: ApiUrls,
): Promise<ResearchSummary[]> {
  const data = await withSession(api.get<unknown>(apiUrls.researchBase));
  // The contract returns a bare list; tolerate a paginated DRF envelope too.
  const rows = Array.isArray(data) ? data : asRecord(data).results;
  return Array.isArray(rows) ? rows.map(normalizeSummary) : [];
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
  // After logging in again, come back to the composer with the question.
  const next = `/research/?${new URLSearchParams({ q: question }).toString()}`;
  return normalizeResearch(
    await withSession(api.post<unknown>(apiUrls.researchBase, body), next),
  );
}

export function deleteResearch(apiUrls: ApiUrls, id: number): Promise<null> {
  return withSession(api.delete<null>(`${apiUrls.researchBase}${id}/`));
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
  list: () => ["research", "list"] as const,
  detail: (id: number) => ["research", "detail", id] as const,
  decision: (source: string, recordKey: string) =>
    ["decision", source, recordKey] as const,
  statute: (act: string, article: string, lang: string) =>
    ["statute", act, article, lang] as const,
};

/**
 * Poll an active research every ~2 s; stop once it is completed or failed,
 * or once a request has failed for good: 404 (deleted), 401/403 (session
 * expired) or a server error that outlasted the retries with backoff.
 */
export function researchRefetchInterval(
  query: Query<Research, Error, Research, readonly unknown[]>,
): number | false {
  if (query.state.status === "error") return false;
  return isResearchActive(query.state.data?.status)
    ? RESEARCH_POLL_INTERVAL_MS
    : false;
}

export function useResearchList() {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: researchKeys.list(),
    queryFn: () => fetchResearchList(apiUrls),
    retry: retryTransient,
    retryDelay,
    // Refresh statuses while something is running (not in background tabs).
    refetchInterval: (query) =>
      query.state.status !== "error" &&
      query.state.data?.some((item) => isResearchActive(item.status))
        ? RESEARCH_LIST_POLL_INTERVAL_MS
        : false,
  });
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
  });
}

/**
 * Start a research. Each one is a paid job, so `start` ignores calls while a
 * request is in flight: a double click, or two chips tapped in a row, can
 * never create two jobs (the guard is synchronous, unlike `isPending`).
 */
export function useCreateResearch() {
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  const inFlight = useRef(false);
  const mutation = useMutation({
    mutationFn: (payload: CreateResearchPayload) =>
      createResearch(apiUrls, payload),
    onSuccess: (research) => {
      queryClient.setQueryData(researchKeys.detail(research.id), research);
      void queryClient.invalidateQueries({ queryKey: researchKeys.list() });
    },
  });
  const { mutate } = mutation;
  const start = useCallback(
    (
      payload: CreateResearchPayload,
      onSuccess?: (research: Research) => void,
    ) => {
      if (inFlight.current) return;
      inFlight.current = true;
      mutate(payload, {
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

export function useDeleteResearch() {
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteResearch(apiUrls, id),
    onSuccess: (_data, id) => {
      queryClient.setQueryData<ResearchSummary[]>(
        researchKeys.list(),
        (rows) => rows?.filter((row) => row.id !== id),
      );
      queryClient.removeQueries({ queryKey: researchKeys.detail(id) });
      void queryClient.invalidateQueries({ queryKey: researchKeys.list() });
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
