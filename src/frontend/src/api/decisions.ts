import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { useAppContext } from "@/hooks/use-app-context";
import { api } from "@/lib/api-client";
import type { ApiUrls } from "@/lib/context";
import { httpUrl } from "@/lib/safe-url";

/*
 * The decision viewer's own data: the links in a decision's text, its
 * sections, the decisions that cite it (« Cité par ») and its subsequent
 * history. Offsets are Unicode code points, as the server counts them;
 * `lib/decision-text` converts them to UTF-16 once, where they are drawn.
 */

/** A citation in the text that opens another decision in the viewer. */
export interface DecisionLinkToDecision {
  start: number;
  end: number;
  kind: "decision";
  source: string;
  record_key: string;
}

/**
 * A statute article cited in the text: federal (`art. 429 CPP`) or Geneva
 * (`art. 62 LPA` in a Geneva decision, `art. 62 LPA/GE`).
 */
export interface DecisionLinkToStatute {
  start: number;
  end: number;
  kind: "statute";
  /** The act as the text abbreviates it (`CPP`, `StPO`). */
  act: string;
  /**
   * SR number of the act, or rsGE number of a Geneva act: what the statute
   * endpoint is asked for.
   */
  sr: string;
  article: string;
  /** `GE` for a Geneva article, else "". */
  canton: string;
}

export type DecisionLink = DecisionLinkToDecision | DecisionLinkToStatute;

/** The parts of a decision, when known. */
export const SECTION_KEYS = ["facts", "reasoning", "operative"] as const;
export type SectionKey = (typeof SECTION_KEYS)[number];

/** `[start, end)` offsets of each known part; a part may be missing. */
export type DecisionSections = Partial<Record<SectionKey, [number, number]>>;

/**
 * How a citing decision treats the cited one, read from its wording.
 * Only labels whose rules were measured precise are sent; any other value
 * reads as "cited".
 */
export type CitationTreatment =
  | "cited"
  | "distinguished"
  | "criticized"
  | "overruled";

const TREATMENTS: readonly CitationTreatment[] = [
  "cited",
  "distinguished",
  "criticized",
  "overruled",
];

/** What a ruling on an appeal did to the decision under appeal. */
export type AppealOutcome = "set_aside" | "partly_set_aside" | "dismissed";

const APPEAL_OUTCOMES: readonly AppealOutcome[] = [
  "set_aside",
  "partly_set_aside",
  "dismissed",
];

/**
 * What a decision did with the appeal or claim before it
 * (`lr_legal.DecisionOutcome`).
 */
export type OutcomeValue =
  | "admitted"
  | "partly_admitted"
  | "dismissed"
  | "inadmissible"
  | "moot";

export const OUTCOME_VALUES: readonly OutcomeValue[] = [
  "admitted",
  "partly_admitted",
  "dismissed",
  "inadmissible",
  "moot",
];

/**
 * A decision's own outcome: read from its operative part (`basis`
 * "operative", `passage` its words), else the court's own classification
 * (`basis` "court", no passage). Absent when neither says it.
 */
export interface DecisionOutcome {
  value: OutcomeValue;
  basis: "operative" | "court";
  passage: string;
}

/** The outcome of an appeal and the operative words that decide it. */
export interface AppealRuling {
  outcome: AppealOutcome;
  passage: string;
}

/** A passage of a citing decision; `highlights` mark the citation. */
export interface CitingPassage {
  text: string;
  highlights: [number, number][];
  treatment: CitationTreatment;
}

export interface CitingDecision {
  source: string;
  record_key: string;
  court: string;
  level: string;
  canton: string;
  citation: string;
  decision_date: string | null;
  language: string;
  title: string;
  url: string;
  /** The most severe treatment among its passages. */
  treatment: CitationTreatment;
  passages: CitingPassage[];
  /** Set when this decision rules on an appeal against the cited one. */
  appeal: AppealRuling | null;
  /** The citing decision's own outcome, when its text says it. */
  outcome: DecisionOutcome | null;
}

/** The leading decision (ATF) that publishes a Federal Court judgment. */
export interface PublishedVersion {
  source: string;
  record_key: string;
  citation: string;
  decision_date: string | null;
}

/** `GET /api/project/decisions/<source>/<record_key>/cited-by/?page=`. */
export interface CitedBy {
  source: string;
  record_key: string;
  citation: string;
  /** The forms searched for in the other decisions' text. */
  phrases: string[];
  page: number;
  page_size: number;
  /** Citing decisions found (pages stop at the first 1,000). */
  total: number;
  has_more: boolean;
  results: CitingDecision[];
  /** Citing decisions whose wording may question this one: to check. */
  signals: CitingDecision[];
  published_as: PublishedVersion | null;
}

/** A later decision ruling on an appeal against this one. */
export interface SubsequentDecision {
  source: string;
  record_key: string;
  court: string;
  citation: string;
  decision_date: string | null;
  language: string;
  outcome: AppealOutcome;
  /** The operative words that decide the appeal. */
  passage: string;
}

/** `GET /api/project/decisions/<source>/<record_key>/history/`. */
export interface DecisionHistory {
  source: string;
  record_key: string;
  citation: string;
  /** Rulings on appeals against this decision, oldest first. */
  subsequent_history: SubsequentDecision[];
  /** How many decisions cite this one (the « Cited by » tab's count). */
  cited_by_total: number;
}

type Loose = Record<string, unknown>;

function record(value: unknown): Loose | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Loose)
    : null;
}

function records(value: unknown): Loose[] {
  return Array.isArray(value)
    ? value.map(record).filter((item): item is Loose => item !== null)
    : [];
}

function str(value: unknown): string {
  return typeof value === "string" ? value : value == null ? "" : String(value);
}

function offset(value: unknown): number | null {
  return typeof value === "number" && Number.isInteger(value) && value >= 0
    ? value
    : null;
}

/** A `[start, end)` pair of offsets, or null. */
function range(value: unknown): [number, number] | null {
  if (!Array.isArray(value) || value.length !== 2) return null;
  const start = offset(value[0]);
  const end = offset(value[1]);
  return start !== null && end !== null && end > start ? [start, end] : null;
}

function treatment(value: unknown): CitationTreatment {
  return TREATMENTS.includes(value as CitationTreatment)
    ? (value as CitationTreatment)
    : "cited";
}

function appealOutcome(value: unknown): AppealOutcome | null {
  return APPEAL_OUTCOMES.includes(value as AppealOutcome)
    ? (value as AppealOutcome)
    : null;
}

function appealRuling(value: unknown): AppealRuling | null {
  const item = record(value);
  const outcome = item ? appealOutcome(item.outcome) : null;
  return item && outcome ? { outcome, passage: str(item.passage) } : null;
}

/** A decision's outcome; null when missing or unknown. */
export function normalizeOutcome(raw: unknown): DecisionOutcome | null {
  const item = record(raw);
  if (!item || !OUTCOME_VALUES.includes(item.value as OutcomeValue)) {
    return null;
  }
  return {
    value: item.value as OutcomeValue,
    basis: item.basis === "court" ? "court" : "operative",
    passage: str(item.passage),
  };
}

/** The usable links of a decision, in text order, without overlaps. */
export function normalizeLinks(raw: unknown): DecisionLink[] {
  const links: DecisionLink[] = [];
  for (const item of records(raw)) {
    const start = offset(item.start);
    const end = offset(item.end);
    if (start === null || end === null || end <= start) continue;
    if (item.kind === "decision" && str(item.source) && str(item.record_key)) {
      links.push({
        start,
        end,
        kind: "decision",
        source: str(item.source),
        record_key: str(item.record_key),
      });
    } else if (item.kind === "statute" && str(item.sr) && str(item.article)) {
      links.push({
        start,
        end,
        kind: "statute",
        act: str(item.act),
        sr: str(item.sr),
        article: str(item.article),
        canton: str(item.canton),
      });
    }
  }
  links.sort((a, b) => a.start - b.start);
  return links.filter(
    (link, index) => index === 0 || link.start >= links[index - 1].end,
  );
}

/** The known parts of a decision; null when none is known. */
export function normalizeSections(raw: unknown): DecisionSections | null {
  const sections = record(raw);
  if (!sections) return null;
  const known: DecisionSections = {};
  for (const key of SECTION_KEYS) {
    const span = range(sections[key]);
    if (span) known[key] = span;
  }
  return Object.keys(known).length ? known : null;
}

/** A decision citing another one (or a statute article). */
export function normalizeCiting(item: Loose): CitingDecision {
  return {
    source: str(item.source),
    record_key: str(item.record_key),
    court: str(item.court),
    level: str(item.level),
    canton: str(item.canton),
    citation: str(item.citation) || str(item.record_key),
    decision_date: str(item.decision_date) || null,
    language: str(item.language),
    title: str(item.title),
    url: httpUrl(item.url),
    treatment: treatment(item.treatment),
    passages: records(item.passages).map((passage) => ({
      text: str(passage.text),
      highlights: Array.isArray(passage.highlights)
        ? passage.highlights
            .map(range)
            .filter((span): span is [number, number] => span !== null)
        : [],
      treatment: treatment(passage.treatment),
    })),
    appeal: appealRuling(item.appeal),
    outcome: normalizeOutcome(item.outcome),
  };
}

export function normalizeCitedBy(raw: unknown): CitedBy {
  const data = record(raw) ?? {};
  const published = record(data.published_as);
  const count = (value: unknown, fallback: number) => offset(value) ?? fallback;
  return {
    source: str(data.source),
    record_key: str(data.record_key),
    citation: str(data.citation),
    phrases: Array.isArray(data.phrases)
      ? data.phrases.map(str).filter(Boolean)
      : [],
    page: count(data.page, 1),
    page_size: count(data.page_size, 20) || 20,
    total: count(data.total, 0),
    has_more: data.has_more === true,
    results: records(data.results)
      .map(normalizeCiting)
      .filter((item) => item.source && item.record_key),
    signals: records(data.signals)
      .map(normalizeCiting)
      .filter((item) => item.source && item.record_key),
    published_as:
      published && str(published.source) && str(published.record_key)
        ? {
            source: str(published.source),
            record_key: str(published.record_key),
            citation: str(published.citation) || str(published.record_key),
            decision_date: str(published.decision_date) || null,
          }
        : null,
  };
}

export function normalizeHistory(raw: unknown): DecisionHistory {
  const data = record(raw) ?? {};
  const history: SubsequentDecision[] = [];
  for (const item of records(data.subsequent_history)) {
    const outcome = appealOutcome(item.outcome);
    if (!outcome || !str(item.source) || !str(item.record_key)) continue;
    history.push({
      source: str(item.source),
      record_key: str(item.record_key),
      court: str(item.court),
      citation: str(item.citation) || str(item.record_key),
      decision_date: str(item.decision_date) || null,
      language: str(item.language),
      outcome,
      passage: str(item.passage),
    });
  }
  return {
    source: str(data.source),
    record_key: str(data.record_key),
    citation: str(data.citation),
    subsequent_history: history,
    cited_by_total: offset(data.cited_by_total) ?? 0,
  };
}

/** `<decisionsBase><source>/<record_key>/`, one path segment per value. */
function decisionApiPath(
  apiUrls: ApiUrls,
  source: string,
  recordKey: string,
): string {
  // `/` in a record key becomes `%2F`.
  return `${apiUrls.decisionsBase}${encodeURIComponent(
    source,
  )}/${encodeURIComponent(recordKey)}/`;
}

export function citedByUrl(
  apiUrls: ApiUrls,
  source: string,
  recordKey: string,
  page: number,
): string {
  return `${decisionApiPath(apiUrls, source, recordKey)}cited-by/?page=${page}`;
}

export function historyUrl(
  apiUrls: ApiUrls,
  source: string,
  recordKey: string,
): string {
  return `${decisionApiPath(apiUrls, source, recordKey)}history/`;
}

export async function fetchDecisionHistory(
  apiUrls: ApiUrls,
  source: string,
  recordKey: string,
): Promise<DecisionHistory> {
  return normalizeHistory(
    await api.get<unknown>(historyUrl(apiUrls, source, recordKey)),
  );
}

export async function fetchCitedBy(
  apiUrls: ApiUrls,
  source: string,
  recordKey: string,
  page: number,
): Promise<CitedBy> {
  return normalizeCitedBy(
    await api.get<unknown>(citedByUrl(apiUrls, source, recordKey, page)),
  );
}

/** Last page the endpoint serves (`cited_by.MAX_PAGE`). */
export const CITED_BY_MAX_PAGE = 50;

/** The citing decisions change only when decisions are imported. */
const CITED_BY_STALE_MS = 10 * 60 * 1000;

/**
 * The subsequent history of a decision and how often it is cited: one
 * count and one search, cheap enough for every opening of the viewer.
 * No data on failure: the history is a hint, never a blocker.
 */
export function useDecisionHistory(
  source: string,
  recordKey: string,
  enabled: boolean,
) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["decision", source, recordKey, "history"] as const,
    queryFn: () => fetchDecisionHistory(apiUrls, source, recordKey),
    enabled: enabled && Boolean(source && recordKey),
    staleTime: CITED_BY_STALE_MS,
    retry: false,
  });
}

/** A decision a citation names. */
export interface DecisionMatch {
  source: string;
  record_key: string;
  citation: string;
  court: string;
  decision_date: string | null;
  title: string;
}

/** The decisions `citation` names, best first (none: an empty list). */
export async function lookupDecisions(
  apiUrls: ApiUrls,
  citation: string,
): Promise<DecisionMatch[]> {
  const body = await api.get<{ results?: unknown }>(
    `${apiUrls.decisionsBase}lookup/?${new URLSearchParams({ q: citation }).toString()}`,
  );
  const text = (value: unknown) => (typeof value === "string" ? value : "");
  return (Array.isArray(body?.results) ? body.results : [])
    .filter((row) => row && typeof row === "object")
    .map((row: Record<string, unknown>) => ({
      source: text(row.source),
      record_key: text(row.record_key),
      citation: text(row.citation),
      court: text(row.court),
      decision_date: text(row.decision_date) || null,
      title: text(row.title),
    }))
    .filter((row) => row.source && row.record_key);
}

/** The decisions a typed citation names; nothing is asked while it is null. */
export function useDecisionLookup(citation: string | null) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["decision-lookup", citation] as const,
    queryFn: () => lookupDecisions(apiUrls, citation ?? ""),
    enabled: citation !== null,
    staleTime: CITED_BY_STALE_MS,
  });
}

/**
 * One page of the decisions citing a decision (the previous page shows
 * while the next loads). Fetched only while the « Cited by » tab is open:
 * the search reads the citing decisions' text.
 */
export function useCitedBy(
  source: string,
  recordKey: string,
  page: number,
  enabled: boolean,
) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["decision", source, recordKey, "cited-by", page] as const,
    queryFn: () => fetchCitedBy(apiUrls, source, recordKey, page),
    enabled: enabled && Boolean(source && recordKey),
    staleTime: CITED_BY_STALE_MS,
    retry: false,
    // Keep the previous page of the same decision only, never another's.
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[1] === source &&
      previousQuery.queryKey[2] === recordKey
        ? keepPreviousData(previous)
        : undefined,
  });
}
