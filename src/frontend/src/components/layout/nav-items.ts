import {
  Database,
  FolderOpen,
  Loader,
  Scale,
  SquarePlus,
  type LucideIcon,
} from "lucide-react";

import { routes } from "@/lib/routes";

/** A page of the app, as the sidebar and the command palette list it. */
export interface NavItem {
  to: string;
  label: string;
  description: string;
  icon: LucideIcon;
  /** Path prefixes of the pages that belong to this item (it shows active). */
  section: string[];
  /** Extra words the command palette matches (e.g. "memo", "boolean"). */
  keywords: string[];
}

/** The legal research assistant: the first and main item. */
export const RESEARCH_NAV: NavItem = {
  to: routes.research,
  label: "Research",
  description: "Ask a legal question, get a verified memo",
  icon: Scale,
  section: ["/research/", "/decision/"],
  keywords: ["memo", "question", "ask", "assistant", "decision"],
};

/** Corpus review: Boolean search, clustering, questions over a selection. */
export const CORPUS_NAV: NavItem[] = [
  {
    to: routes.newProject,
    label: "New project",
    description: "Boolean search over the case law",
    icon: SquarePlus,
    section: ["/search/"],
    keywords: ["search", "boolean", "corpus", "create"],
  },
  {
    to: routes.running,
    label: "Running",
    description: "Projects being processed",
    icon: Loader,
    section: ["/running/"],
    keywords: ["progress", "queue", "corpus"],
  },
  {
    to: routes.projects,
    label: "Projects",
    description: "Your corpus reviews",
    icon: FolderOpen,
    section: ["/projects/", "/project/", "/document/"],
    keywords: ["history", "corpus", "clusters", "selection"],
  },
];

export const CORPUS_GROUP_LABEL = "Corpus review";

/** What the search covers: courts, dates, statutes. */
export const COVERAGE_NAV: NavItem = {
  to: routes.coverage,
  label: "Source coverage",
  description: "Courts, decision dates and statutes indexed",
  icon: Database,
  section: ["/coverage/"],
  keywords: ["coverage", "sources", "courts", "dates", "statutes", "fedlex"],
};

/** Whether `pathname` is one of the item's pages (trailing slash optional). */
export function isNavActive(item: NavItem, pathname: string): boolean {
  const path = pathname.endsWith("/") ? pathname : `${pathname}/`;
  return item.section.some((prefix) => path.startsWith(prefix));
}

/** Where the current page sits, for the top bar: `["Corpus review", "Projects"]`. */
export function locationTrail(pathname: string): string[] {
  if (isNavActive(RESEARCH_NAV, pathname)) {
    if (pathname.startsWith("/decision/")) return ["Research", "Decision"];
    return /^\/research\/\d+/.test(pathname)
      ? ["Research", "Memo"]
      : ["Research"];
  }
  if (isNavActive(COVERAGE_NAV, pathname)) return [COVERAGE_NAV.label];
  const corpus = CORPUS_NAV.find((item) => isNavActive(item, pathname));
  if (!corpus) return [];
  if (pathname.startsWith("/document/")) return [CORPUS_GROUP_LABEL, "Document"];
  if (/^\/project\/\d+/.test(pathname)) return [CORPUS_GROUP_LABEL, "Project"];
  return [CORPUS_GROUP_LABEL, corpus.label];
}
