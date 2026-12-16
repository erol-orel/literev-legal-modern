import { useQuery } from "@tanstack/react-query";

import { useAppContext } from "@/hooks/use-app-context";
import { api } from "@/lib/api-client";
import type { ApiUrls } from "@/lib/context";

/** Payload accepted by the preview and projects endpoints. */
export interface SearchPayload {
  project_name: string;
  selected_indices: string[];
  natural_language_query: string;
  query: string;
  range_begin_date: string;
  range_end_date: string;
}

/** Normalized payload echoed back by the preview. */
export interface SearchPreview extends SearchPayload {
  total_documents: number;
  /** Matches in a language the pipeline discards (ECHR English texts). */
  unsupported_language_documents: number;
  can_continue: boolean;
  can_cluster: boolean;
  clustering_min_documents: number;
}

export interface CreatedProject {
  id: number;
  name: string;
  total_documents: number;
  detail: string;
  urls: { dossiers: string; project: string };
}

/** The size and freshness of a source (`GET search/sources/`). */
export interface SourceStatus {
  /** Source key. */
  value: string;
  /** Decisions indexed; `null` when unknown. */
  documents: number | null;
  /** Date of the oldest decision (`YYYY-MM-DD`); `null` when unknown. */
  earliest_decision_date: string | null;
  /** Date of the latest decision (`YYYY-MM-DD`); `null` when unknown. */
  latest_decision_date: string | null;
}

/** The server caches the counts for an hour: so does the page. */
const SOURCE_STATUS_STALE_MS = 60 * 60 * 1000;

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** The usable entries of a `search/sources/` response; unknown values are null. */
export function normalizeSourceStatus(raw: unknown): SourceStatus[] {
  const sources =
    raw && typeof raw === "object" && !Array.isArray(raw)
      ? (raw as { sources?: unknown }).sources
      : null;
  if (!Array.isArray(sources)) return [];
  const statuses: SourceStatus[] = [];
  for (const item of sources) {
    if (!item || typeof item !== "object") continue;
    const {
      value,
      documents,
      earliest_decision_date: earliest,
      latest_decision_date: latest,
    } = item as Record<string, unknown>;
    if (typeof value !== "string" || !value) continue;
    statuses.push({
      value,
      documents:
        typeof documents === "number" &&
        Number.isInteger(documents) &&
        documents >= 0
          ? documents
          : null,
      earliest_decision_date:
        typeof earliest === "string" && ISO_DATE.test(earliest)
          ? earliest
          : null,
      latest_decision_date:
        typeof latest === "string" && ISO_DATE.test(latest) ? latest : null,
    });
  }
  return statuses;
}

export async function fetchSourceStatus(
  apiUrls: ApiUrls,
): Promise<SourceStatus[]> {
  return normalizeSourceStatus(await api.get<unknown>(apiUrls.searchSources));
}

/**
 * Size and decision dates of each source, by source key (the coverage
 * page shows its loading and failure states).
 */
export function useSourceStatusQuery() {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["search", "sources"],
    queryFn: () => fetchSourceStatus(apiUrls),
    staleTime: SOURCE_STATUS_STALE_MS,
    retry: false,
    select: (sources) =>
      new Map(sources.map((source) => [source.value, source])),
  });
}

/**
 * Size and decision dates of each source, by source key. Undefined while
 * loading or when the request failed: the freshness is a hint, never a
 * reason to block the source picker.
 */
export function useSourceStatus(): Map<string, SourceStatus> | undefined {
  return useSourceStatusQuery().data;
}

/** A drafted Boolean query and the languages its terms are in. */
export interface ConvertedQuery {
  query: string;
  /** `fr`, `de`, `it`: the languages of the selected sources' decisions. */
  languages: string[];
}

export function convertToBooleanQuery(
  apiUrls: ApiUrls,
  naturalLanguageQuery: string,
  selectedIndices: string[],
): Promise<ConvertedQuery> {
  return api.post(apiUrls.searchConvertQuery, {
    natural_language_query: naturalLanguageQuery,
    selected_indices: selectedIndices,
  });
}

export function previewSearch(
  apiUrls: ApiUrls,
  payload: SearchPayload,
): Promise<SearchPreview> {
  return api.post(apiUrls.searchPreview, payload);
}

export function createSearchProject(
  apiUrls: ApiUrls,
  payload: SearchPayload,
): Promise<CreatedProject> {
  return api.post(apiUrls.searchProjects, payload);
}
