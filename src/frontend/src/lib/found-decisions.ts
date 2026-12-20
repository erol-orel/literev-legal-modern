import type {
  CourtLevel,
  ResearchMemo,
  ResearchPreview,
} from "@/api/research";
import { caseLawAnnex } from "@/lib/research-memo";

/** What the research did with a decision it found. */
export type FoundStatus = "cited" | "read" | "found";

/** One row of the « Jurisprudence » tab. */
export interface CaseLawRow {
  /** `source/record_key`: unique per decision. */
  key: string;
  source: string;
  record_key: string;
  citation: string;
  court: string;
  canton: string;
  level: CourtLevel | null;
  /** "" when undated or unknown. */
  decision_date: string;
  title: string;
  /** Its place among the decisions found; null for one no search ranked. */
  rank: number | null;
  issues: string[];
  status: FoundStatus;
  /** The outcome and holding the reading wrote; "" when not read. */
  outcome: string;
  holding: string;
}

/**
 * Every decision of a memo, best first: those the searches found
 * (`search_trace.found`), with what the memo did with each (cited, read,
 * only found), then the decisions read that no search ranked (chained,
 * authorities, read after reading).
 */
export function caseLawRows(memo: ResearchMemo): CaseLawRow[] {
  const { cited } = caseLawAnnex(memo);
  const citedKeys = new Set(cited.map((d) => `${d.source}/${d.record_key}`));
  const read = new Map<string, (typeof memo.case_law)[number]>(
    memo.case_law
      .filter((d) => d.source && d.record_key)
      .map((d) => [`${d.source}/${d.record_key}`, d]),
  );
  const status = (key: string, wasRead: boolean): FoundStatus =>
    citedKeys.has(key) ? "cited" : wasRead || read.has(key) ? "read" : "found";

  const rows: CaseLawRow[] = [];
  const seen = new Set<string>();
  for (const found of memo.search_trace.found) {
    const key = `${found.source}/${found.record_key}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const entry = read.get(key);
    rows.push({
      key,
      source: found.source,
      record_key: found.record_key,
      citation: found.citation || entry?.citation || found.record_key,
      court: found.court || entry?.court || "",
      canton: found.canton || entry?.canton || "",
      level: found.level ?? entry?.level ?? null,
      decision_date: found.decision_date || entry?.decision_date || "",
      title: found.title,
      rank: found.rank,
      issues: found.issues.length ? found.issues : (entry?.issues ?? []),
      status: status(key, found.read),
      outcome: entry?.outcome ?? "",
      holding: entry?.holding ?? "",
    });
  }
  for (const [key, entry] of read) {
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push({
      key,
      source: entry.source,
      record_key: entry.record_key,
      citation: entry.citation || entry.record_key,
      court: entry.court,
      canton: entry.canton,
      level: entry.level,
      decision_date: entry.decision_date ?? "",
      title: "",
      rank: null,
      issues: entry.issues,
      status: status(key, true),
      outcome: entry.outcome,
      holding: entry.holding,
    });
  }
  return rows;
}

/**
 * The decisions found by a research still running (`preview.found`), best
 * first, each read one with what its reading wrote: the provisional list
 * the lawyer can go through before the memo.
 */
export function previewRows(preview: ResearchPreview): CaseLawRow[] {
  const read = new Map(
    preview.decisions
      .filter((d) => d.status === "read" && d.source && d.record_key)
      .map((d) => [`${d.source}/${d.record_key}`, d]),
  );
  const seen = new Set<string>();
  return preview.found.flatMap((found) => {
    const key = `${found.source}/${found.record_key}`;
    if (seen.has(key)) return [];
    seen.add(key);
    const entry = read.get(key);
    return [
      {
        key,
        source: found.source,
        record_key: found.record_key,
        citation: found.citation || found.record_key,
        court: found.court,
        canton: found.canton,
        level: found.level,
        decision_date: found.decision_date,
        title: found.title,
        rank: found.rank,
        issues: found.issues,
        status: entry ? ("read" as const) : ("found" as const),
        outcome: entry?.outcome ?? "",
        holding: entry?.holding ?? "",
      },
    ];
  });
}

export interface CaseLawFilters {
  /** Words every row must contain (citation, court, title, holding). */
  text: string;
  level: CourtLevel | "all";
  status: FoundStatus | "all";
  /** An issue id (`I1`), or "all". */
  issue: string;
  sort: "rank" | "date";
}

export const NO_FILTERS: CaseLawFilters = {
  text: "",
  level: "all",
  status: "all",
  issue: "all",
  sort: "rank",
};

function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase();
}

/** A cited decision also counts as read. */
function hasStatus(row: CaseLawRow, status: CaseLawFilters["status"]): boolean {
  if (status === "all") return true;
  if (status === "read") return row.status !== "found";
  return row.status === status;
}

/** The rows the filters keep, in the order they ask for. */
export function filterCaseLaw(
  rows: CaseLawRow[],
  filters: CaseLawFilters,
): CaseLawRow[] {
  const words = fold(filters.text).split(/\s+/).filter(Boolean);
  const kept = rows.filter((row) => {
    if (filters.level !== "all" && row.level !== filters.level) return false;
    if (!hasStatus(row, filters.status)) return false;
    if (filters.issue !== "all" && !row.issues.includes(filters.issue)) {
      return false;
    }
    if (words.length === 0) return true;
    const haystack = fold(
      [row.citation, row.court, row.canton, row.title, row.holding].join(" "),
    );
    return words.every((word) => haystack.includes(word));
  });
  if (filters.sort === "date") {
    // Newest first; undated last, in their rank order.
    return [...kept].sort((a, b) =>
      a.decision_date === b.decision_date
        ? 0
        : !a.decision_date
          ? 1
          : !b.decision_date
            ? -1
            : b.decision_date.localeCompare(a.decision_date),
    );
  }
  return kept;
}

/** How many rows each value of a facet keeps (before that facet's filter). */
export function countBy<T extends string>(
  rows: CaseLawRow[],
  value: (row: CaseLawRow) => T | null,
): Map<T, number> {
  const counts = new Map<T, number>();
  for (const row of rows) {
    const key = value(row);
    if (key !== null) counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return counts;
}
