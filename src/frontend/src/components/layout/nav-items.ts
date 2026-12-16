import {
  Database,
  FolderOpen,
  SquarePlus,
  type LucideIcon,
} from "lucide-react";

import type { TextKey } from "@/i18n/catalog";
import { shellMessages } from "@/i18n/messages/shell";
import { routes } from "@/lib/routes";

/** A message of the shell catalog (`t(item.label)` gives the text). */
export type ShellKey = TextKey<typeof shellMessages>;

/** A page of the app, as the sidebar and the command palette list it. */
export interface NavItem {
  to: string;
  label: ShellKey;
  description: ShellKey;
  icon: LucideIcon;
  /** Path prefixes of the pages that belong to this item (it shows active). */
  section: string[];
  /** Path prefixes inside `section` that belong to another item. */
  exclude?: string[];
  /**
   * Extra words the command palette matches (e.g. "memo", "boolean"), in
   * every interface language.
   */
  keywords: string[];
}

/**
 * The dossiers, one list for research and corpus analysis: the first item.
 * A decision, a corpus project and its documents open from a dossier.
 */
export const DOSSIERS_NAV: NavItem = {
  to: routes.dossiers,
  label: "navDossiers",
  description: "navDossiersHint",
  icon: FolderOpen,
  section: ["/dossiers/", "/decision/", "/project/", "/document/"],
  exclude: ["/dossiers/new/"],
  keywords: [
    "matters",
    "history",
    "memo",
    "research",
    "projects",
    "corpus",
    "dossiers",
    "recherche",
    "projets",
    "historique",
    "akten",
    "projekte",
    "verlauf",
    "pratiche",
    "progetti",
    "cronologia",
  ],
};

/**
 * Start a dossier: a question in plain language. The expert keyword search
 * (`/search/`) is reached from there and from the dossier list.
 */
export const NEW_DOSSIER_NAV: NavItem = {
  to: routes.newDossier(),
  label: "navNewDossier",
  description: "navNewDossierHint",
  icon: SquarePlus,
  section: ["/dossiers/new/", "/search/"],
  keywords: [
    "new",
    "question",
    "ask",
    "assistant",
    "create",
    "nouveau",
    "question",
    "créer",
    "neu",
    "frage",
    "erstellen",
    "nuova",
    "domanda",
    "crea",
  ],
};

/** What the search covers: courts, dates, statutes. */
export const COVERAGE_NAV: NavItem = {
  to: routes.coverage,
  label: "navCoverage",
  description: "navCoverageHint",
  icon: Database,
  section: ["/coverage/"],
  keywords: [
    "coverage",
    "sources",
    "courts",
    "dates",
    "statutes",
    "fedlex",
    "couverture",
    "tribunaux",
    "lois",
    "abdeckung",
    "quellen",
    "gerichte",
    "gesetze",
    "copertura",
    "fonti",
    "tribunali",
    "leggi",
  ],
};

/** The main navigation, in order: Dossiers, New dossier, Coverage. */
export const MAIN_NAV: NavItem[] = [DOSSIERS_NAV, NEW_DOSSIER_NAV, COVERAGE_NAV];

/** Whether `pathname` is one of the item's pages (trailing slash optional). */
export function isNavActive(item: NavItem, pathname: string): boolean {
  const path = pathname.endsWith("/") ? pathname : `${pathname}/`;
  return (
    item.section.some((prefix) => path.startsWith(prefix)) &&
    !(item.exclude ?? []).some((prefix) => path.startsWith(prefix))
  );
}

/**
 * Where the current page sits, for the top bar, as shell message keys:
 * `["navDossiers", "trailCorpusAnalysis"]` (« Dossiers › Analyse de corpus »).
 */
export function locationTrail(pathname: string): ShellKey[] {
  const path = pathname.endsWith("/") ? pathname : `${pathname}/`;
  if (isNavActive(DOSSIERS_NAV, path)) {
    if (path.startsWith("/decision/")) {
      return ["navDossiers", "trailDecision"];
    }
    if (path.startsWith("/document/")) {
      return ["navDossiers", "trailDocument"];
    }
    if (path.startsWith("/project/") || path.startsWith("/dossiers/corpus/")) {
      return ["navDossiers", "trailCorpusAnalysis"];
    }
    return /^\/dossiers\/\d+\//.test(path)
      ? ["navDossiers", "trailDossier"]
      : ["navDossiers"];
  }
  if (isNavActive(NEW_DOSSIER_NAV, path)) {
    return path.startsWith("/search/")
      ? ["navNewDossier", "trailKeywordSearch"]
      : ["navNewDossier"];
  }
  if (isNavActive(COVERAGE_NAV, path)) return [COVERAGE_NAV.label];
  return [];
}
