import { useId } from "react";

import type { DecisionOutcome, OutcomeValue } from "@/api/decisions";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { decisionMessages } from "@/i18n/messages/decision";
import { useT } from "@/i18n/use-t";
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
 * language. The badge takes the keyboard focus; its description (read by
 * screen readers, and shown in a tooltip on hover or focus) gives the
 * operative words it was read from, or says it is the court's own label.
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
  const t = useT(decisionMessages);
  const descriptionId = useId();
  if (!outcome) return null;
  const lang = memoLanguage(language);
  const explanation = outcomeExplanation(outcome);
  return (
    <>
      <Tooltip>
        <TooltipTrigger asChild>
          <Badge
            variant={VARIANTS[outcome.value]}
            className={cn(
              "cursor-default focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
              className,
            )}
            tabIndex={0}
            aria-describedby={descriptionId}
            data-outcome={outcome.value}
          >
            <span className="sr-only">{t("outcomePrefix")}</span>
            <span lang={lang}>{outcomeLabel(outcome.value, lang)}</span>
          </Badge>
        </TooltipTrigger>
        <TooltipContent className="max-w-sm whitespace-normal">
          {explanation}
        </TooltipContent>
      </Tooltip>
      <span id={descriptionId} className="sr-only">
        {explanation}
      </span>
    </>
  );
}
