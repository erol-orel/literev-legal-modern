import type { ProjectListItem } from "@/api/projects";
import type { ResearchSummary } from "@/api/research";

/**
 * One row of the list: a research (the dossiers of the assistant) or a
 * corpus analysis of before the dossiers (`Project`), which opens on its
 * project page until step 2 brings it into the dossier.
 */
export type DossierRow =
  | { kind: "research"; key: string; date: string; entry: ResearchSummary }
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
 * Research and corpus analyses in one list, newest first. The research list
 * is paged by the server: while older research remains to load, only the
 * analyses at least as recent as the oldest research shown are listed, so
 * that « Show more » never inserts a row above one already shown.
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
  return rows.sort((a, b) => Date.parse(b.date) - Date.parse(a.date));
}
