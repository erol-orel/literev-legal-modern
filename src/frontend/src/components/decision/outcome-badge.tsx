import type { DecisionOutcome, OutcomeValue } from "@/api/decisions";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { outcomeExplanation, outcomeLabel } from "@/lib/outcome";
import { memoLanguage } from "@/lib/research-labels";
import { cn } from "@/lib/utils";

const VARIANTS: Record<OutcomeValue, BadgeProps["variant"]> = {
  admitted: "success",
  partly_admitted: "warning",
  dismissed: "destructive",
  inadmissible: "secondary",
  moot: "muted",
};

/**
 * What a decision did with the appeal or claim before it (admitted, partly
 * admitted, dismissed, inadmissible, moot), labelled in the decision's
 * language; the tooltip gives the operative words it was read from.
 * Nothing when the outcome is unknown: it is never guessed.
 */
export function OutcomeBadge({
  outcome,
  language,
  className,
}: {
  outcome: DecisionOutcome | null;
  language: string;
  className?: string;
}) {
  if (!outcome) return null;
  const lang = memoLanguage(language);
  return (
    <Badge
      variant={VARIANTS[outcome.value]}
      className={cn("cursor-default", className)}
      title={outcomeExplanation(outcome)}
      data-outcome={outcome.value}
    >
      <span className="sr-only">Outcome: </span>
      <span lang={lang}>{outcomeLabel(outcome.value, lang)}</span>
    </Badge>
  );
}
