import { CornerDownRight } from "lucide-react";

import {
  answersLanguage,
  type AnswerLanguage,
  type CurrentRag,
  type RagDocumentAnswer,
} from "@/api/rag";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";

interface Phrases {
  conditions: string;
  exceptions: string;
  contrary: string;
  distinguish: string;
  summary: string;
}

/** The follow-ups in each language of the decisions. */
const PHRASES: Record<AnswerLanguage, Phrases> = {
  fr: {
    conditions: "Quelles sont les conditions à remplir ?",
    exceptions: "Y a-t-il des exceptions ?",
    contrary: "Existe-t-il des décisions en sens contraire ?",
    distinguish:
      "Qu'est-ce qui distingue les décisions favorables des défavorables ?",
    summary: "Résume la jurisprudence en trois points.",
  },
  de: {
    conditions: "Welche Voraussetzungen müssen erfüllt sein?",
    exceptions: "Gibt es Ausnahmen?",
    contrary: "Gibt es Entscheide, die gegenteilig urteilen?",
    distinguish:
      "Was unterscheidet die gutheissenden von den abweisenden Entscheiden?",
    summary: "Fasse die Rechtsprechung in drei Punkten zusammen.",
  },
  it: {
    conditions: "Quali sono i presupposti da adempiere?",
    exceptions: "Vi sono delle eccezioni?",
    contrary: "Esistono decisioni in senso contrario?",
    distinguish: "Che cosa distingue le decisioni favorevoli da quelle sfavorevoli?",
    summary: "Riassumi la giurisprudenza in tre punti.",
  },
};

/**
 * Suggested follow-up questions over the *same* document set — the way a jurist
 * actually works a problem: ask, read, then narrow or probe the other side.
 * Picking one pre-fills the composer (the user reviews and asks).
 *
 * Phrased in the language of most of the answered decisions, and not shown
 * when that language is unknown; a mixed closed-question verdict adds a "what
 * distinguishes the two lines" prompt, the most useful next question when the
 * corpus doesn't agree.
 */
export function FollowUpSuggestions({
  current,
  answers,
  onPick,
}: {
  current: CurrentRag;
  answers: RagDocumentAnswer[];
  onPick: (question: string) => void;
}) {
  const t = useT(corpusMessages);
  const language = answersLanguage(answers);
  if (!current.query || language === null) return null;

  const suggestions = buildSuggestions(current, PHRASES[language]);

  return (
    <div className="mt-3 space-y-1.5">
      <p className="flex items-center gap-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">
        <CornerDownRight className="size-3" /> {t("followUp")}
      </p>
      <div className="flex flex-wrap gap-1.5" lang={language}>
        {suggestions.map((question) => (
          <button
            key={question}
            type="button"
            onClick={() => onPick(question)}
            className="rounded-full border px-3 py-1 text-xs text-foreground/90 transition-colors hover:border-primary hover:bg-primary/5 hover:text-foreground"
          >
            {question}
          </button>
        ))}
      </div>
    </div>
  );
}

function buildSuggestions(current: CurrentRag, phrases: Phrases): string[] {
  const suggestions = [phrases.conditions, phrases.exceptions, phrases.contrary];

  // When the corpus is split, the most useful next question is what separates
  // the two lines of decisions.
  const nonZero = (["oui", "non", "peut_etre", "mixte"] as const).filter(
    (key) => current.counts[key] > 0,
  );
  if (current.show_closed_stats && nonZero.length > 1) {
    suggestions.push(phrases.distinguish);
  }

  suggestions.push(phrases.summary);
  return suggestions;
}
