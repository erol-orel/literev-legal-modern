import type { ProjectListItem } from "@/api/projects";
import type { ResearchSummary } from "@/api/research";

/**
 * One row of the list: a research (the dossiers of the assistant) or a
 * corpus analysis of before the dossiers (`Project`), which opens on its
 * project page until step 2 brings it into the dossier.
 */
export type DossierRow =
  | {
      kind: "research";
      key: string;
      date: string;
      entry: ResearchSummary;
      /** 0 for a dossier, 1 for its follow-up, 2 for a follow-up's own… */
      depth: number;
    }
  | { kind: "analysis"; key: string; date: string; project: ProjectListItem };

/** Lower case, without accents, for matching "detention" to "Détention". */
function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
}

/** Whether every word of `query` is in the analysis's name or query. */
export function analysisMatches(
  project: ProjectListItem,
  query: string,
): boolean {
  const haystack = fold(`${project.name} ${project.query}`);
  return fold(query)
    .split(/\s+/)
    .filter(Boolean)
    .every((word) => haystack.includes(word));
}

/**
 * Follow-up research under their parent, when the parent is listed: each
 * dossier is followed by its follow-ups (newest first, theirs under them),
 * and the group sits where its newest member's date puts it, so a fresh
 * follow-up brings its dossier to the top. A follow-up whose parent is not
 * listed (filtered out, or on a page not loaded yet) stands alone.
 */
function nestFollowUps(rows: DossierRow[]): DossierRow[] {
  const ids = new Set(
    rows.flatMap((row) => (row.kind === "research" ? [row.entry.id] : [])),
  );
  const children = new Map<number, DossierRow[]>();
  const top: DossierRow[] = [];
  for (const row of rows) {
    const parent = row.kind === "research" ? row.entry.parent : null;
    if (row.kind === "research" && parent != null && ids.has(parent)) {
      children.set(parent, [...(children.get(parent) ?? []), row]);
    } else {
      top.push(row);
    }
  }
  const newest = new Map<string, number>();
  const groupDate = (row: DossierRow, seen: Set<string>): number => {
    const known = newest.get(row.key);
    if (known !== undefined) return known;
    seen.add(row.key);
    let date = Date.parse(row.date);
    if (row.kind === "research") {
      for (const child of children.get(row.entry.id) ?? []) {
        if (!seen.has(child.key)) date = Math.max(date, groupDate(child, seen));
      }
    }
    newest.set(row.key, date);
    return date;
  };
  const nested: DossierRow[] = [];
  const placed = new Set<string>();
  const place = (row: DossierRow, depth: number) => {
    if (placed.has(row.key)) return;
    placed.add(row.key);
    nested.push(row.kind === "research" ? { ...row, depth } : row);
    if (row.kind === "research") {
      for (const child of children.get(row.entry.id) ?? []) {
        place(child, depth + 1);
      }
    }
  };
  top
    .map((row) => ({ row, date: groupDate(row, new Set()) }))
    .sort((a, b) => b.date - a.date)
    .forEach(({ row }) => place(row, 0));
  // A parent loop (never made by the server) still lists every row.
  rows.forEach((row) => place(row, 0));
  return nested;
}

/**
 * Research and corpus analyses in one list, newest first, follow-ups under
 * their dossier. The research list is paged by the server: while older
 * research remains to load, only the analyses at least as recent as the
 * oldest research shown are listed, so that « Show more » never inserts an
 * analysis above a row already shown.
 */
export function mergeDossiers(
  research: ResearchSummary[],
  analyses: ProjectListItem[],
  moreResearch: boolean,
): DossierRow[] {
  const oldest = research.reduce<string | null>(
    (min, entry) => (min === null || entry.created_at < min ? entry.created_at : min),
    null,
  );
  const oldestTime = oldest ? Date.parse(oldest) : Number.NEGATIVE_INFINITY;
  const rows: DossierRow[] = [
    ...research.map(
      (entry): DossierRow => ({
        kind: "research",
        key: `research-${entry.id}`,
        date: entry.created_at,
        entry,
        depth: 0,
      }),
    ),
    ...analyses
      .filter(
        (project) =>
          !moreResearch || Date.parse(project.creation_date) >= oldestTime,
      )
      .map(
        (project): DossierRow => ({
          kind: "analysis",
          key: `analysis-${project.id}`,
          date: project.creation_date,
          project,
        }),
      ),
  ];
  return nestFollowUps(
    rows.sort((a, b) => Date.parse(b.date) - Date.parse(a.date)),
  );
}
