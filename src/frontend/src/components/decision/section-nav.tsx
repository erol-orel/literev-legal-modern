import {
  SECTION_KEYS,
  type DecisionSections,
  type SectionKey,
} from "@/api/decisions";
import { decisionMessages } from "@/i18n/messages/decision";
import { useT } from "@/i18n/use-t";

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
  const t = useT(decisionMessages);
  const known = SECTION_KEYS.filter((key) => sections?.[key]).sort(
    (a, b) => (sections?.[a]?.[0] ?? 0) - (sections?.[b]?.[0] ?? 0),
  );
  if (!known.length) return null;
  const labels = sectionLabels(language);
  return (
    <nav
      aria-label={t("sectionsNav")}
      className="flex flex-wrap items-center gap-1.5 text-xs"
    >
      <span className="mr-0.5 text-muted-foreground">{t("jumpTo")}</span>
      {known.map((key) => (
        <button
          key={key}
          type="button"
          className="rounded-full border bg-card px-2.5 py-0.5 font-medium text-foreground/85 transition-colors hover:border-primary/50 hover:bg-primary/10 hover:text-primary-text focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
          onClick={() => onJump(key)}
          lang={language || undefined}
        >
          {labels[key]}
        </button>
      ))}
    </nav>
  );
}
