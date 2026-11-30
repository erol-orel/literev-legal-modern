import {
  useMutation,
  useQuery,
  useQueryClient,
  type Query,
} from "@tanstack/react-query";

import { useAppContext } from "@/hooks/use-app-context";
import { api, ApiError } from "@/lib/api-client";
import type { ApiUrls } from "@/lib/context";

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
  stage: ResearchStage;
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
  amounts: DecisionAmount[];
}

export interface MemoAmountItem {
  label: string;
  value: string;
  citations: string[];
}

export interface MemoAmounts {
  summary: string;
  items: MemoAmountItem[];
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

export interface SearchTraceQuery {
  language: string;
  query: string;
}

export interface MemoSearchTrace {
  queries: SearchTraceQuery[];
  sources_searched: string[];
  decisions_considered: number;
  statutes_considered: number;
}

/** The research memo (`result`). Text fields are Markdown with [L1]/[S1] markers. */
export interface ResearchMemo {
  language: string;
  title: string;
  short_answer: string;
  facts: MemoFacts;
  issues: MemoIssue[];
  legal_bases: MemoLegalBasis[];
  case_law: MemoCaseLaw[];
  amounts: MemoAmounts;
  arguments: MemoArguments;
  procedure: MemoProcedureStep[];
  court_preparation: MemoCourtPreparation;
  risks: string[];
  follow_up_questions: string[];
  verification: MemoVerification;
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
  text: string;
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

/** Where each pipeline stage stands given a research's status and stage. */
export function stageStates(
  status: ResearchStatus,
  stage: ResearchStage,
): StageState[] {
  if (status === "completed" || stage === "done") {
    return RESEARCH_STAGES.map(() => "done");
  }
  if (status === "pending") {
    return RESEARCH_STAGES.map(() => "upcoming");
  }
  const current = RESEARCH_STAGES.indexOf(stage);
  return RESEARCH_STAGES.map((_, index) =>
    index < current ? "done" : index === current ? "current" : "upcoming",
  );
}

/** How often an active research is polled. */
export const RESEARCH_POLL_INTERVAL_MS = 2000;

/** How often the history list refreshes while any of its entries is active. */
export const RESEARCH_LIST_POLL_INTERVAL_MS = 5000;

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

function num(value: unknown): number {
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function strList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map(str).filter((entry) => entry.trim().length > 0);
}

function list<T>(value: unknown, map: (item: Loose) => T): T[] {
  return Array.isArray(value) ? value.map((item) => map(asRecord(item))) : [];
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

/** Fill every missing memo field with an empty default of the right shape. */
export function normalizeMemo(raw: unknown): ResearchMemo {
  const memo = asRecord(raw);
  const facts = asRecord(memo.facts);
  const amounts = asRecord(memo.amounts);
  const args = asRecord(memo.arguments);
  const prep = asRecord(memo.court_preparation);
  const verification = asRecord(memo.verification);
  const trace = asRecord(memo.search_trace);

  return {
    language: str(memo.language) || "fr",
    title: str(memo.title),
    short_answer: str(memo.short_answer),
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
      url: str(basis.url),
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
      url: str(decision.url),
      holding: str(decision.holding),
      relevance: str(decision.relevance),
      pinpoint: str(decision.pinpoint),
      quote: str(decision.quote),
      quote_verified: decision.quote_verified === true,
      amounts: list(decision.amounts, (amount) => ({
        amount: num(amount.amount),
        currency: str(amount.currency),
        unit: oneOf(amount.unit, UNITS, "total"),
        context: str(amount.context),
      })),
    })),
    amounts: {
      summary: str(amounts.summary),
      items: list(amounts.items, (item) => ({
        label: str(item.label),
        value: str(item.value),
        citations: strList(item.citations),
      })),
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
    follow_up_questions: strList(memo.follow_up_questions),
    verification: {
      citations_total: num(verification.citations_total),
      citations_verified: num(verification.citations_verified),
      quotes_total: num(verification.quotes_total),
      quotes_verified: num(verification.quotes_verified),
      unsupported_statements: strList(verification.unsupported_statements),
      warnings: strList(verification.warnings),
    },
    search_trace: {
      queries: list(trace.queries, (query) => ({
        language: str(query.language),
        query: str(query.query),
      })).filter((query) => query.query.trim().length > 0),
      sources_searched: strList(trace.sources_searched),
      decisions_considered: num(trace.decisions_considered),
      statutes_considered: num(trace.statutes_considered),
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
    stage: oneOf(research.stage, STAGES, "planning"),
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

// ---------------------------------------------------------------------------
// URLs and fetchers
// ---------------------------------------------------------------------------

/** Encode a record key for a URL path, keeping `/` as a separator. */
export function encodeRecordKey(recordKey: string): string {
  return recordKey.split("/").map(encodeURIComponent).join("/");
}

export function researchReportUrl(apiUrls: ApiUrls, id: number): string {
  return `${apiUrls.researchBase}${id}/report.docx/`;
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
  const data = await api.get<unknown>(apiUrls.researchBase);
  // The contract returns a bare list; tolerate a paginated DRF envelope too.
  const rows = Array.isArray(data) ? data : asRecord(data).results;
  return Array.isArray(rows) ? rows.map(normalizeSummary) : [];
}

export async function fetchResearch(
  apiUrls: ApiUrls,
  id: number,
): Promise<Research> {
  return normalizeResearch(
    await api.get<unknown>(`${apiUrls.researchBase}${id}/`),
  );
}

export async function createResearch(
  apiUrls: ApiUrls,
  payload: CreateResearchPayload,
): Promise<Research> {
  const body: CreateResearchPayload = { question: payload.question.trim() };
  if (payload.sources?.length) body.sources = payload.sources;
  if (payload.languages?.length) body.languages = payload.languages;
  if (payload.parent != null) body.parent = payload.parent;
  return normalizeResearch(await api.post<unknown>(apiUrls.researchBase, body));
}

export function deleteResearch(apiUrls: ApiUrls, id: number): Promise<null> {
  return api.delete<null>(`${apiUrls.researchBase}${id}/`);
}

export function fetchDecision(
  apiUrls: ApiUrls,
  source: string,
  recordKey: string,
): Promise<Decision> {
  return api.get<Decision>(
    `${apiUrls.decisionsBase}${encodeURIComponent(source)}/${encodeRecordKey(
      recordKey,
    )}/`,
  );
}

export function fetchStatute(
  apiUrls: ApiUrls,
  act: string,
  article: string,
  lang: string,
): Promise<StatuteArticle> {
  const params = new URLSearchParams({ lang });
  return api.get<StatuteArticle>(
    `${apiUrls.statutesBase}${encodeURIComponent(act)}/${encodeURIComponent(
      article,
    )}/?${params.toString()}`,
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
 * or when it no longer exists (404/403). Transient errors keep polling.
 */
export function researchRefetchInterval(
  query: Query<Research, Error, Research, readonly unknown[]>,
): number | false {
  const error = query.state.error;
  if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
    return false;
  }
  const status = query.state.data?.status;
  if (status === undefined) {
    return error ? RESEARCH_POLL_INTERVAL_MS : false;
  }
  return isResearchActive(status) ? RESEARCH_POLL_INTERVAL_MS : false;
}

export function useResearchList() {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: researchKeys.list(),
    queryFn: () => fetchResearchList(apiUrls),
    refetchInterval: (query) =>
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
    refetchInterval: researchRefetchInterval,
  });
}

export function useCreateResearch() {
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreateResearchPayload) =>
      createResearch(apiUrls, payload),
    onSuccess: (research) => {
      queryClient.setQueryData(researchKeys.detail(research.id), research);
      void queryClient.invalidateQueries({ queryKey: researchKeys.list() });
    },
  });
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
