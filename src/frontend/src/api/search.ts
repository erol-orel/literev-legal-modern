import { useQuery } from "@tanstack/react-query";

import { useAppContext } from "@/hooks/use-app-context";
import { api } from "@/lib/api-client";
import type { ApiUrls, Source } from "@/lib/context";

/** Payload accepted by the validate / preview / projects endpoints. */
export interface SearchPayload {
  project_name: string;
  selected_indices: string[];
  natural_language_query: string;
  query: string;
  range_begin_date: string;
  range_end_date: string;
}

/** Normalized payload echoed back by preview/validate. */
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
  urls: { running: string; project: string };
}

/** A source with its size and freshness (`GET search/sources/`). */
export interface SourceStatus extends Source {
  /** Decisions indexed; `null` when unknown. */
  documents: number | null;
  /** Date of the latest decision (`YYYY-MM-DD`); `null` when unknown. */
  latest_decision_date: string | null;
}

/** The server caches the counts for an hour: so does the page. */
const SOURCE_STATUS_STALE_MS = 60 * 60 * 1000;

export function fetchSourceStatus(
  apiUrls: ApiUrls,
): Promise<{ sources: SourceStatus[] }> {
  return api.get(apiUrls.searchSources);
}

/**
 * Size and latest decision date of each source, by source key. Undefined
 * while loading or when the request failed: the freshness is a hint, never
 * a reason to block the source picker.
 */
export function useSourceStatus(): Map<string, SourceStatus> | undefined {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["search", "sources"],
    queryFn: () => fetchSourceStatus(apiUrls),
    staleTime: SOURCE_STATUS_STALE_MS,
    retry: false,
    select: (data) =>
      new Map(data.sources.map((source) => [source.value, source])),
  }).data;
}

export function convertToBooleanQuery(
  apiUrls: ApiUrls,
  naturalLanguageQuery: string,
): Promise<{ query: string }> {
  return api.post(apiUrls.searchConvertQuery, {
    natural_language_query: naturalLanguageQuery,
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
