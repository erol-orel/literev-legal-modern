import { useCallback, useState } from "react";

import type { LawyerDecision, LawyerSelection } from "@/api/research";

/** What the lawyer did with a decision found: read it first, or set it aside. */
export type DecisionChoice = "read" | "exclude";

/** A dossier's choices as the theme map uses them. */
export interface DecisionChoices {
  choiceOf: (source: string, recordKey: string) => DecisionChoice | undefined;
  toggle: (decision: LawyerDecision, choice: DecisionChoice) => void;
}

type Stored = Record<string, LawyerDecision & { choice: DecisionChoice }>;

const keyOf = (source: string, recordKey: string) => `${source}|${recordKey}`;
const storageKey = (researchId: number) =>
  `literev:dossier-choices:${researchId}`;

function seeded(selection: LawyerSelection | undefined): Stored {
  const stored: Stored = {};
  for (const choice of ["read", "exclude"] as const) {
    for (const decision of selection?.[choice] ?? []) {
      stored[keyOf(decision.source, decision.record_key)] = {
        ...decision,
        choice,
      };
    }
  }
  return stored;
}

/** The choices as one string, to compare two sets of them. */
function signature(stored: Stored): string {
  return Object.entries(stored)
    .map(([key, value]) => `${key}=${value.choice}`)
    .sort()
    .join(";");
}

function load(researchId: number, initial?: LawyerSelection): Stored {
  try {
    const raw = window.localStorage.getItem(storageKey(researchId));
    const value: unknown = raw ? JSON.parse(raw) : null;
    if (value && typeof value === "object") return value as Stored;
  } catch {
    // Unreadable: start from the research's own selection.
  }
  return seeded(initial);
}

/**
 * The decisions of a dossier the lawyer marked « À lire » or « Écarter »,
 * kept in this browser until the dossier is updated with them, so they
 * survive a change of step or a reload. A dossier that was itself updated
 * with a selection (`initial`) starts from it.
 */
export function useDecisionChoices(
  researchId: number,
  initial?: LawyerSelection,
) {
  const [choices, setChoices] = useState<Stored>(() =>
    load(researchId, initial),
  );

  const save = useCallback(
    (next: Stored) => {
      setChoices(next);
      try {
        // None at all is a choice too when the dossier started from some.
        if (signature(next) === signature(seeded(initial)))
          window.localStorage.removeItem(storageKey(researchId));
        else
          window.localStorage.setItem(
            storageKey(researchId),
            JSON.stringify(next),
          );
      } catch {
        // Private mode or full storage: the choices live in memory only.
      }
    },
    [researchId, initial],
  );

  const choiceOf = (source: string, recordKey: string) =>
    choices[keyOf(source, recordKey)]?.choice;

  /** Set a decision's choice; the same choice again clears it. */
  const toggle = (decision: LawyerDecision, choice: DecisionChoice) => {
    const key = keyOf(decision.source, decision.record_key);
    const next = { ...choices };
    if (next[key]?.choice === choice) delete next[key];
    else next[key] = { ...decision, choice };
    save(next);
  };

  const selection: LawyerSelection = { read: [], exclude: [] };
  for (const { choice, ...decision } of Object.values(choices)) {
    selection[choice].push(decision);
  }

  // Whether the choices differ from those the dossier was updated with.
  const changed = signature(choices) !== signature(seeded(initial));

  // Back to the selection the dossier was updated with (none, usually).
  const clear = () => save(seeded(initial));

  return { choiceOf, toggle, selection, changed, clear };
}
