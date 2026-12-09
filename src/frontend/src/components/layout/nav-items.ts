import {
  Database,
  FolderOpen,
  Loader,
  Scale,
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
  /**
   * Extra words the command palette matches (e.g. "memo", "boolean"), in
   * every interface language.
   */
  keywords: string[];
}

/** The legal research assistant: the first and main item. */
export const RESEARCH_NAV: NavItem = {
  to: routes.research,
  label: "navResearch",
  description: "navResearchHint",
  icon: Scale,
  section: ["/research/", "/decision/"],
  keywords: [
    "memo",
    "question",
    "ask",
    "assistant",
    "decision",
    "recherche",
    "décision",
    "arrêt",
    "frage",
    "entscheid",
    "ricerca",
    "domanda",
    "sentenza",
    "decisione",
  ],
};

/** Corpus review: Boolean search, clustering, questions over a selection. */
export const CORPUS_NAV: NavItem[] = [
  {
    to: routes.newProject,
    label: "navNewProject",
    description: "navNewProjectHint",
    icon: SquarePlus,
    section: ["/search/"],
    keywords: [
      "search",
      "boolean",
      "corpus",
      "create",
      "booléenne",
      "créer",
      "suche",
      "boolesche",
      "erstellen",
      "ricerca",
      "booleana",
      "crea",
    ],
  },
  {
    to: routes.running,
    label: "navRunning",
    description: "navRunningHint",
    icon: Loader,
    section: ["/running/"],
    keywords: [
      "progress",
      "queue",
      "corpus",
      "progression",
      "file",
      "fortschritt",
      "warteschlange",
      "avanzamento",
      "coda",
    ],
  },
  {
    to: routes.projects,
    label: "navProjects",
    description: "navProjectsHint",
    icon: FolderOpen,
    section: ["/projects/", "/project/", "/document/"],
    keywords: [
      "history",
      "corpus",
      "clusters",
      "selection",
      "historique",
      "sélection",
      "verlauf",
      "auswahl",
      "cronologia",
      "selezione",
    ],
  },
];

export const CORPUS_GROUP_LABEL: ShellKey = "navCorpusGroup";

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

/** Whether `pathname` is one of the item's pages (trailing slash optional). */
export function isNavActive(item: NavItem, pathname: string): boolean {
  const path = pathname.endsWith("/") ? pathname : `${pathname}/`;
  return item.section.some((prefix) => path.startsWith(prefix));
}

/**
 * Where the current page sits, for the top bar, as shell message keys:
 * `["navCorpusGroup", "navProjects"]` (« Analyse de corpus › Projets »).
 */
export function locationTrail(pathname: string): ShellKey[] {
  if (isNavActive(RESEARCH_NAV, pathname)) {
    if (pathname.startsWith("/decision/")) {
      return ["navResearch", "trailDecision"];
    }
    return /^\/research\/\d+/.test(pathname)
      ? ["navResearch", "trailMemo"]
      : ["navResearch"];
  }
  if (isNavActive(COVERAGE_NAV, pathname)) return [COVERAGE_NAV.label];
  const corpus = CORPUS_NAV.find((item) => isNavActive(item, pathname));
  if (!corpus) return [];
  if (pathname.startsWith("/document/")) {
    return [CORPUS_GROUP_LABEL, "trailDocument"];
  }
  if (/^\/project\/\d+/.test(pathname)) {
    return [CORPUS_GROUP_LABEL, "trailProject"];
  }
  return [CORPUS_GROUP_LABEL, corpus.label];
}
