import {
  SECTION_KEYS,
  type DecisionSections,
  type SectionKey,
} from "@/api/decisions";

/** Section names in the decision's language, as lawyers refer to them. */
const SECTION_LABELS: Record<string, Record<SectionKey, string>> = {
  fr: { facts: "Faits", reasoning: "Considérants", operative: "Dispositif" },
  de: {
    facts: "Sachverhalt",
    reasoning: "Erwägungen",
    operative: "Dispositiv",
  },
  it: { facts: "Fatti", reasoning: "Considerandi", operative: "Dispositivo" },
  en: { facts: "Facts", reasoning: "Reasoning", operative: "Operative part" },
};

const STRINGS = {
  nav: "Sections of the decision",
  jump: "Jump to",
};

function sectionLabels(language: string): Record<SectionKey, string> {
  return SECTION_LABELS[language] ?? SECTION_LABELS.fr;
}

/**
 * Jump links to the facts, reasoning and operative part of a decision, in
 * text order. Nothing when no section is known. `onJump` scrolls to the
 * section and moves the focus there, so reading goes on from it.
 */
export function SectionNav({
  sections,
  language,
  onJump,
}: {
  sections: DecisionSections | null;
  language: string;
  onJump: (key: SectionKey) => void;
}) {
  const known = SECTION_KEYS.filter((key) => sections?.[key]).sort(
    (a, b) => (sections?.[a]?.[0] ?? 0) - (sections?.[b]?.[0] ?? 0),
  );
  if (!known.length) return null;
  const labels = sectionLabels(language);
  return (
    <nav
      aria-label={STRINGS.nav}
      className="flex flex-wrap items-center gap-x-1 gap-y-1 text-xs"
    >
      <span className="mr-1 text-muted-foreground">{STRINGS.jump}</span>
      {known.map((key, index) => (
        <span key={key} className="inline-flex items-center gap-1">
          {index > 0 && (
            <span className="text-muted-foreground" aria-hidden>
              ·
            </span>
          )}
          <button
            type="button"
            className="rounded px-1 py-0.5 font-medium text-primary-text hover:bg-primary/10 hover:underline focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
            onClick={() => onJump(key)}
            lang={language || undefined}
          >
            {labels[key]}
          </button>
        </span>
      ))}
    </nav>
  );
}
