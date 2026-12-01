import {
  BadgeCheck,
  CalendarClock,
  Gauge,
  ShieldAlert,
  SquareArrowRight,
} from "lucide-react";

import type { ChancesRating, ResearchMemo } from "@/api/research";
import { CitationList } from "@/components/research/citation-chip";
import { Markdown } from "@/components/research/markdown";
import { FieldLabel } from "@/components/research/memo-section";
import { Card, CardContent } from "@/components/ui/card";
import type { MemoLabels } from "@/lib/research-labels";
import { verificationState } from "@/lib/research-memo";
import { scrollToElement } from "@/lib/scroll";
import { cn } from "@/lib/utils";

const CHANCES_LEVEL: Record<ChancesRating, number> = {
  good: 3,
  uncertain: 2,
  poor: 1,
};

/**
 * The chances as an estimate, never a verdict: a neutral three-step gauge
 * (no green/red), the rating in words, its reason, and a note that it is an
 * estimate based on the cited sources.
 */
function Chances({
  rating,
  reason,
  labels,
}: {
  rating: ChancesRating;
  reason: string;
  labels: MemoLabels;
}) {
  const level = CHANCES_LEVEL[rating];
  return (
    <div className="space-y-2 rounded-lg border bg-muted/20 p-3">
      <FieldLabel className="flex items-center gap-1.5">
        <Gauge className="size-3.5" aria-hidden />
        {labels.chances}
      </FieldLabel>
      <p className="flex items-center gap-2 text-sm font-semibold text-foreground">
        <span className="flex gap-0.5" aria-hidden>
          {[1, 2, 3].map((step) => (
            <span
              key={step}
              className={cn(
                "h-2 w-5 rounded-sm border border-foreground/40",
                step <= level ? "bg-foreground/70" : "bg-transparent",
              )}
            />
          ))}
        </span>
        <span>{labels.chancesRatings[rating]}</span>
      </p>
      {reason && (
        <Markdown source={reason} className="text-sm text-foreground/90" />
      )}
      <p className="text-xs italic text-muted-foreground">
        {labels.chancesNote}
      </p>
    </div>
  );
}

/**
 * The bottom line, first: the short answer, the chances and the next step
 * with its deadline, with a one-line trust signal (citations and quotes
 * verified) that links to the verification panel at the bottom.
 */
export function MemoHero({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const v = memo.verification;
  const state = verificationState(v);
  const chances = memo.assessment?.chances ?? null;
  const next = memo.assessment?.next_action ?? null;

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
            <a
              href="#memo-verification"
              onClick={(event) => {
                event.preventDefault();
                scrollToElement(document.getElementById("memo-verification"));
              }}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium transition-colors hover:bg-accent",
                state === "verified"
                  ? "border-success/40 text-success"
                  : "border-warning/50 text-warning",
              )}
            >
              {state === "verified" ? (
                <BadgeCheck className="size-3.5" aria-hidden />
              ) : (
                <ShieldAlert className="size-3.5" aria-hidden />
              )}
              {v === null
                ? labels.verificationUnavailable
                : `${labels.citationsVerified} ${v.citations_verified}/${v.citations_total} · ${labels.quotesVerified} ${v.quotes_verified}/${v.quotes_total}`}
            </a>
          </div>
          {memo.short_answer ? (
            <Markdown
              source={memo.short_answer}
              className="font-serif text-[1.075rem] leading-8 text-foreground"
            />
          ) : (
            <p className="text-sm text-muted-foreground">—</p>
          )}
          {(chances || next) && (
            <div className="grid gap-3 md:grid-cols-2">
              {chances && (
                <Chances
                  rating={chances.rating}
                  reason={chances.reason}
                  labels={labels}
                />
              )}
              {next && (
                <div className="space-y-2 rounded-lg border border-primary/40 bg-primary/5 p-3">
                  <FieldLabel className="flex items-center gap-1.5">
                    <SquareArrowRight className="size-3.5" aria-hidden />
                    {labels.nextAction}
                  </FieldLabel>
                  <p className="text-sm font-semibold text-foreground">
                    {next.action}
                  </p>
                  {next.deadline && (
                    <div className="flex items-start gap-1.5 text-sm text-foreground/90">
                      <CalendarClock
                        className="mt-0.5 size-4 shrink-0 text-warning"
                        aria-hidden
                      />
                      <span>
                        <span className="font-medium">
                          {labels.deadline}
                          {labels.colon}
                        </span>
                        <Markdown source={next.deadline} inline />
                      </span>
                    </div>
                  )}
                  <CitationList ids={next.citations} />
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </section>
  );
}
