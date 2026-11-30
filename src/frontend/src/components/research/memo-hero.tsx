import { BadgeCheck, ShieldAlert } from "lucide-react";

import type { ResearchMemo } from "@/api/research";
import { Markdown } from "@/components/research/markdown";
import { FieldLabel } from "@/components/research/memo-section";
import { Card, CardContent } from "@/components/ui/card";
import type { MemoLabels } from "@/lib/research-labels";
import { scrollToElement } from "@/lib/scroll";
import { cn } from "@/lib/utils";

/**
 * The answer-first hero: the memo title and the short answer, with a
 * one-line trust signal (citations and quotes verified) that links to the
 * verification panel at the bottom.
 */
export function MemoHero({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const v = memo.verification;
  const fullyVerified =
    v.citations_verified === v.citations_total &&
    v.quotes_verified === v.quotes_total &&
    v.unsupported_statements.length === 0 &&
    v.warnings.length === 0;
  const hasChecks = v.citations_total > 0 || v.quotes_total > 0;

  return (
    <section
      id="memo-answer"
      aria-labelledby="memo-answer-heading"
      tabIndex={-1}
      className="scroll-mt-20 rounded-lg outline-none"
    >
      <Card className="overflow-hidden print:border-0 print:shadow-none">
        <div className="h-1 w-full bg-gradient-to-r from-primary/70 to-primary print:hidden" />
        <CardContent className="space-y-4 px-5 pb-6 pt-5 sm:px-6 print:px-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <FieldLabel>
              <span id="memo-answer-heading">{labels.shortAnswer}</span>
            </FieldLabel>
            {hasChecks && (
              <a
                href="#memo-verification"
                onClick={(event) => {
                  event.preventDefault();
                  scrollToElement(document.getElementById("memo-verification"));
                }}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors hover:bg-accent",
                  fullyVerified
                    ? "border-success/40 text-success"
                    : "border-warning/50 text-warning",
                )}
              >
                {fullyVerified ? (
                  <BadgeCheck className="size-3.5" aria-hidden />
                ) : (
                  <ShieldAlert className="size-3.5" aria-hidden />
                )}
                {labels.citationsVerified} {v.citations_verified}/
                {v.citations_total} · {labels.quotesVerified}{" "}
                {v.quotes_verified}/{v.quotes_total}
              </a>
            )}
          </div>
          {memo.short_answer ? (
            <Markdown
              source={memo.short_answer}
              className="font-serif text-[1.075rem] leading-8 text-foreground"
            />
          ) : (
            <p className="text-sm text-muted-foreground">—</p>
          )}
        </CardContent>
      </Card>
    </section>
  );
}
