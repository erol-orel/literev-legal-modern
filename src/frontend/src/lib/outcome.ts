import type { DecisionOutcome, OutcomeValue } from "@/api/decisions";
import { memoLanguage, type MemoLanguage } from "@/lib/research-labels";

/**
 * A decision's outcome in its own language, as its operative part words it
 * (« Rejette le recours » reads « Rejeté »); English for other languages.
 */
const OUTCOME_LABELS: Record<MemoLanguage, Record<OutcomeValue, string>> = {
  fr: {
    admitted: "Admis",
    partly_admitted: "Partiellement admis",
    dismissed: "Rejeté",
    inadmissible: "Irrecevable",
    moot: "Sans objet",
  },
  de: {
    admitted: "Gutgeheissen",
    partly_admitted: "Teilweise gutgeheissen",
    dismissed: "Abgewiesen",
    inadmissible: "Nicht eingetreten",
    moot: "Gegenstandslos",
  },
  it: {
    admitted: "Accolto",
    partly_admitted: "Parzialmente accolto",
    dismissed: "Respinto",
    inadmissible: "Inammissibile",
    moot: "Privo d'oggetto",
  },
  en: {
    admitted: "Admitted",
    partly_admitted: "Partly admitted",
    dismissed: "Dismissed",
    inadmissible: "Inadmissible",
    moot: "Moot",
  },
};

/** The outcome's label in a decision language (`fr`, `de`, `it`, else English). */
export function outcomeLabel(value: OutcomeValue, language: string): string {
  return OUTCOME_LABELS[memoLanguage(language)][value];
}

/** Where the outcome was read: the operative words, or the court's label. */
export function outcomeExplanation(outcome: DecisionOutcome): string {
  if (outcome.basis === "court") {
    return "The court's own classification of the decision.";
  }
  return outcome.passage
    ? `Read from the operative part: “${outcome.passage}”`
    : "Read from the operative part.";
}
