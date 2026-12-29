/*
 * What the composer of a new dossier starts from besides the question in
 * `?q=`: the facts, courts, languages and parent of a research whose
 * question is edited (carried in the link's router state), or of one the
 * server refused because the session had ended (kept in this tab's
 * `sessionStorage` while the user signs in again, then removed).
 */

import type { Research, ResearchFact } from "@/api/research";
import { normalizeQuestion } from "@/lib/question";

export interface ComposerDraft {
  question: string;
  facts: ResearchFact[];
  /** Empty: every court. */
  sources: string[];
  /** Empty: every language. */
  languages: string[];
  /** The research it follows up, if any. */
  parent: number | null;
}

const STORAGE_KEY = "literev:composer-draft";

function strings(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string")
    : [];
}

/** A draft from stored or router data, or null when it is not one. */
function parseDraft(value: unknown): ComposerDraft | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as Record<string, unknown>;
  if (typeof raw.question !== "string") return null;
  const facts = Array.isArray(raw.facts) ? raw.facts : [];
  return {
    question: raw.question,
    facts: facts.flatMap((fact) =>
      fact &&
      typeof fact === "object" &&
      typeof fact.question === "string" &&
      typeof fact.answer === "string"
        ? [{ question: fact.question, answer: fact.answer }]
        : [],
    ),
    sources: strings(raw.sources),
    languages: strings(raw.languages),
    parent: typeof raw.parent === "number" ? raw.parent : null,
  };
}

/** The router state of a link that edits a research's question. */
export function editDraftState(research: Research): { draft: ComposerDraft } {
  return {
    draft: {
      question: research.question,
      facts: research.facts,
      sources: research.options.sources,
      languages: research.options.languages,
      parent: research.parent,
    },
  };
}

/** Keep a draft while the user signs in again. */
export function storeDraft(draft: ComposerDraft): void {
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(draft));
  } catch {
    // No storage: the question alone comes back, in the address.
  }
}

/** Forget the stored draft, once its research has started. */
export function clearDraft(): void {
  try {
    window.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // No storage, nothing kept.
  }
}

/** The draft of `question`: the link's, else the stored one; null without. */
export function readDraft(
  question: string,
  state: unknown,
): ComposerDraft | null {
  const wanted = normalizeQuestion(question);
  if (!wanted) return null;
  let stored: unknown = null;
  try {
    stored = JSON.parse(window.sessionStorage.getItem(STORAGE_KEY) ?? "null");
  } catch {
    // Unreadable: as if there were none.
  }
  const linked = (state as { draft?: unknown } | null)?.draft;
  return (
    [linked, stored]
      .map(parseDraft)
      .find((draft) => draft && normalizeQuestion(draft.question) === wanted) ??
    null
  );
}
