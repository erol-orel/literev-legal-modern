import type { DecisionOutcome, OutcomeValue } from "@/api/decisions";
import { decisionMessages } from "@/i18n/messages/decision";
import { translator } from "@/i18n/use-t";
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

const t = translator(decisionMessages);

/**
 * Where the outcome was read, in the interface language: the operative
 * words (quoted as they stand), or the court's own label.
 */
export function outcomeExplanation(outcome: DecisionOutcome): string {
  if (outcome.basis === "court") return t("outcomeByCourt");
  return outcome.passage
    ? t("outcomeFromPassage", {
        passage: t("quoted", { text: outcome.passage }),
      })
    : t("outcomeFromOperative");
}
