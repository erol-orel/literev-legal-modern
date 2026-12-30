import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { normalizeCiting, type CitingDecision } from "@/api/decisions";
import { useAppContext } from "@/hooks/use-app-context";
import { api } from "@/lib/api-client";
import type { ApiUrls } from "@/lib/context";

/*
 * What the case law does with a statute article (« Décisions qui appliquent
 * cet article ») and the size of the statute index (coverage page). Offsets
 * in passages are Unicode code points, as for « Cited by ».
 */

/** Languages the statute index holds (`lr_fedlex.LANGUAGES`). */
export const STATUTE_LANGUAGES = ["fr", "de", "it"] as const;

/** A statute language for `language`: itself when indexed, else French. */
export function statuteLanguage(language: string): string {
  const code = language.slice(0, 2).toLowerCase();
  return (STATUTE_LANGUAGES as readonly string[]).includes(code) ? code : "fr";
}

const ANNEX_WORDS: Record<string, string> = { de: "Anhang", it: "allegato" };

/**
 * An article's designation in `lang`: an annex's articles are designated in
 * French in the index (`5 annexe I`: « 5 Anhang I » in German).
 */
export function articleNumber(article: string, lang: string): string {
  const word = ANNEX_WORDS[lang.slice(0, 2)];
  return word ? article.replace(" annexe ", ` ${word} `) : article;
}

/** `GET /api/project/statutes/<act>/<article>/cited-by/?lang=&page=`. */
export interface StatuteCitedBy {
  sr: string;
  /** The act's abbreviation in `lang` (`CPP`, `StPO`). */
  act: string;
  article: string;
  lang: string;
  /** How the article is cited in `lang` (`art. 429 CPP`). */
  citation: string;
  /** Examples of the forms searched for in the decisions' text. */
  phrases: string[];
  /**
   * Only decisions from this date (`YYYY-MM-DD`) are searched: before it,
   * the number named another provision (the act it replaced, or the
   * article before a revision renumbered it).
   */
  since: string | null;
  page: number;
  page_size: number;
  /**
   * Decisions the search matched (pages stop at the first 1,000): an upper
   * bound, since the citation parser confirms each passage.
   */
  total: number;
  /**
   * The search stopped at its time limit: `total` counts only what it
   * reached by then (a bound of nothing) and `results` may miss decisions.
   */
  timed_out: boolean;
  /** Decisions of this page the search matched but the parser did not. */
  unconfirmed: number;
  has_more: boolean;
  /** Each with its outcome and the passages citing the article. */
  results: CitingDecision[];
}

/** The size of one statute index. */
export interface StatuteCoverage {
  acts: number;
  articles: number;
  /** When the index in use was built (`YYYY-MM-DD`). */
  built_on: string | null;
  /** Newest version date of the indexed texts. */
  latest_version_date: string | null;
  /**
   * Date of the catalogue of acts in force; null for the packaged one, and
   * for the Geneva index, which has none.
   */
  catalogue_in_force_on: string | null;
}

/** One canton's acts in the cantonal statute index. */
export interface CantonalStatuteCoverage extends StatuteCoverage {
  /** Two-letter canton code. */
  canton: string;
}

/**
 * The federal statute index and the Geneva one, each null when it is
 * missing or unavailable, and the other cantons' acts, canton by canton
 * (empty when none is indexed).
 */
export interface StatuteIndexes {
  federal: StatuteCoverage | null;
  geneva: StatuteCoverage | null;
  cantons: CantonalStatuteCoverage[];
}

/**
 * The commentaries of onlinekommentar.ch indexed (legal doctrine), from the
 * same endpoint: works counted once whatever their languages.
 */
export interface CommentaryCoverage {
  commentaries: number;
  /** Commentaries on an act of the statute index. */
  mapped: number;
  /** Acts of the statute index commented. */
  acts: number;
  /** Margin paragraphs of the originals. */
  paragraphs: number;
  /** The most recent commentary (`YYYY-MM-DD`). */
  latest_date: string | null;
  built_on: string | null;
}

/** Every index of `GET /api/project/statutes/coverage/`. */
export interface IndexCoverage extends StatuteIndexes {
  commentaries: CommentaryCoverage | null;
}

/** Last page the endpoint serves (`cited_by.MAX_PAGE`). */
export const STATUTE_CITED_BY_MAX_PAGE = 50;

type Loose = Record<string, unknown>;

function record(value: unknown): Loose | null {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Loose)
    : null;
}

function str(value: unknown): string {
  return typeof value === "string" ? value : value == null ? "" : String(value);
}

function count(value: unknown): number | null {
  return typeof value === "number" && Number.isInteger(value) && value >= 0
    ? value
    : null;
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function isoDate(value: unknown): string | null {
  const text = str(value).slice(0, 10);
  return ISO_DATE.test(text) ? text : null;
}

export function normalizeStatuteCitedBy(raw: unknown): StatuteCitedBy {
  const data = record(raw) ?? {};
  const results = Array.isArray(data.results) ? data.results : [];
  return {
    sr: str(data.sr),
    act: str(data.act),
    article: str(data.article),
    lang: str(data.lang),
    citation: str(data.citation),
    phrases: Array.isArray(data.phrases)
      ? data.phrases.map(str).filter(Boolean)
      : [],
    since: isoDate(data.since),
    page: count(data.page) || 1,
    page_size: count(data.page_size) || 20,
    total: count(data.total) ?? 0,
    timed_out: data.timed_out === true,
    unconfirmed: count(data.unconfirmed) ?? 0,
    has_more: data.has_more === true,
    results: results
      .map(record)
      .filter((item): item is Loose => item !== null)
      .map(normalizeCiting)
      .filter((item) => item.source && item.record_key),
  };
}

/**
 * The coverage of one statute index (`statutes`, the federal one, or
 * `geneva_statutes`); null when it is unavailable.
 */
export function normalizeStatuteCoverage(
  raw: unknown,
  key: "statutes" | "geneva_statutes" = "statutes",
): StatuteCoverage | null {
  const data = record(record(raw)?.[key]);
  if (!data) return null;
  return {
    acts: count(data.acts) ?? 0,
    articles: count(data.articles) ?? 0,
    built_on: isoDate(data.built_on),
    latest_version_date: isoDate(data.latest_version_date),
    catalogue_in_force_on: isoDate(data.catalogue_in_force_on),
  };
}

/** The cantons of the cantonal statute index (`cantonal_statutes`). */
export function normalizeCantonalCoverage(
  raw: unknown,
): CantonalStatuteCoverage[] {
  const items = record(raw)?.cantonal_statutes;
  if (!Array.isArray(items)) return [];
  return items.flatMap((item) => {
    const data = record(item);
    const canton = typeof data?.canton === "string" ? data.canton : "";
    if (!data || !canton) return [];
    return [
      {
        canton,
        acts: count(data.acts) ?? 0,
        articles: count(data.articles) ?? 0,
        built_on: isoDate(data.built_on),
        latest_version_date: isoDate(data.latest_version_date),
        catalogue_in_force_on: null,
      },
    ];
  });
}

export function normalizeCommentaryCoverage(
  raw: unknown,
): CommentaryCoverage | null {
  const data = record(record(raw)?.commentaries);
  if (!data) return null;
  return {
    commentaries: count(data.commentaries) ?? 0,
    mapped: count(data.mapped) ?? 0,
    acts: count(data.acts) ?? 0,
    paragraphs: count(data.paragraphs) ?? 0,
    latest_date: isoDate(data.latest_date),
    built_on: isoDate(data.built_on),
  };
}

/**
 * `<statutesBase><act>/<article>/cited-by/?lang=&page=`, or `count=1` for
 * the count alone.
 */
export function statuteCitedByUrl(
  apiUrls: ApiUrls,
  act: string,
  article: string,
  lang: string,
  page: number | "count",
): string {
  const params = new URLSearchParams({ lang });
  if (page === "count") params.set("count", "1");
  else params.set("page", String(page));
  return `${apiUrls.statutesBase}${encodeURIComponent(
    act,
  )}/${encodeURIComponent(article)}/cited-by/?${params.toString()}`;
}

export async function fetchStatuteCitedBy(
  apiUrls: ApiUrls,
  act: string,
  article: string,
  lang: string,
  page: number | "count",
): Promise<StatuteCitedBy> {
  return normalizeStatuteCitedBy(
    await api.get<unknown>(
      statuteCitedByUrl(apiUrls, act, article, lang, page),
    ),
  );
}

export async function fetchIndexCoverage(
  apiUrls: ApiUrls,
): Promise<IndexCoverage> {
  const raw = await api.get<unknown>(`${apiUrls.statutesBase}coverage/`);
  return {
    federal: normalizeStatuteCoverage(raw),
    geneva: normalizeStatuteCoverage(raw, "geneva_statutes"),
    cantons: normalizeCantonalCoverage(raw),
    commentaries: normalizeCommentaryCoverage(raw),
  };
}

/** The citing decisions change only when decisions are imported. */
const CITED_BY_STALE_MS = 10 * 60 * 1000;

/** A search cut short is asked again whenever it is needed again. */
function citedByStaleTime(query: { state: { data?: StatuteCitedBy } }): number {
  return query.state.data?.timed_out ? 0 : CITED_BY_STALE_MS;
}

/** The server caches the statute coverage for an hour: so does the page. */
const COVERAGE_STALE_MS = 60 * 60 * 1000;

/**
 * How many decisions cite an article: one count, cheap enough for a link.
 * No data on failure: the count is a hint, never a blocker.
 */
export function useStatuteCitedByCount(
  act: string,
  article: string,
  lang: string,
  enabled = true,
) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["statute", act, article, lang, "cited-by", "count"] as const,
    queryFn: () => fetchStatuteCitedBy(apiUrls, act, article, lang, "count"),
    enabled: enabled && Boolean(act && article),
    staleTime: citedByStaleTime,
    retry: false,
  });
}

/**
 * One page of the decisions citing an article (the previous page shows
 * while the next loads); fetched only once the list is open.
 */
export function useStatuteCitedBy(
  act: string,
  article: string,
  lang: string,
  page: number,
  enabled: boolean,
) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["statute", act, article, lang, "cited-by", page] as const,
    queryFn: () => fetchStatuteCitedBy(apiUrls, act, article, lang, page),
    enabled: enabled && Boolean(act && article),
    staleTime: citedByStaleTime,
    retry: false,
    // Keep the previous page of the same article only, never another's.
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[1] === act &&
      previousQuery.queryKey[2] === article &&
      previousQuery.queryKey[3] === lang
        ? keepPreviousData(previous)
        : undefined,
  });
}

function useIndexCoverage<T>(select: (coverage: IndexCoverage) => T) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["statute", "coverage"] as const,
    queryFn: () => fetchIndexCoverage(apiUrls),
    select,
    staleTime: COVERAGE_STALE_MS,
    retry: false,
  });
}

const selectStatutes = ({
  federal,
  geneva,
  cantons,
}: IndexCoverage): StatuteIndexes => ({
  federal,
  geneva,
  cantons,
});
const selectCommentaries = (coverage: IndexCoverage) => coverage.commentaries;

/** The size of the statute indexes, federal and cantonal, for the
 * coverage page. */
export function useStatuteCoverage() {
  return useIndexCoverage(selectStatutes);
}

/** The commentaries indexed, for the coverage page (one request with the
 * statute index's size). */
export function useCommentaryCoverage() {
  return useIndexCoverage(selectCommentaries);
}
