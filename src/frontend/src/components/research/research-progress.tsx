import { Check, Hourglass } from "lucide-react";
import { useRef } from "react";

import { stageIndex, stageStates, type Research } from "@/api/research";
import { Card, CardContent } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { RESEARCH_STAGE_INFO } from "@/lib/research-labels";
import { clampPercent, cn } from "@/lib/utils";

/**
 * The running state: a six-step stepper driven by `stage`, the overall
 * `progress` and the engine's latest `message`. Every row has a fixed height
 * and the message is a single truncated line, so nothing moves while the
 * research advances. The stepper never moves backwards: an unknown stage
 * falls back to the stage matching the progress, and never below the last
 * stage shown (the component is keyed by research id).
 */
export function ResearchProgress({ research }: { research: Research }) {
  const percent = clampPercent(research.progress);
  const highest = useRef(-1);
  const current = Math.max(
    stageIndex(research.stage, percent),
    highest.current,
  );
  highest.current = current;
  const states = stageStates(research.status, current);
  const pending = research.status === "pending";
  const message = pending
    ? "Queued — the research will start in a moment…"
    : research.message || "Working…";

  return (
    <Card className="border-primary/30">
      <CardContent className="space-y-5 px-5 pb-6 pt-5 sm:px-6">
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-3">
            <p className="flex min-w-0 items-center gap-2 text-sm font-medium text-foreground">
              {pending ? (
                <Hourglass
                  className="size-4 shrink-0 text-primary"
                  aria-hidden
                />
              ) : (
                <Spinner className="size-4 shrink-0 text-primary" />
              )}
              <span className="truncate" role="status" aria-live="polite">
                {message}
              </span>
            </p>
            <span className="shrink-0 text-sm font-semibold tabular-nums text-foreground">
              {Math.round(percent)}%
            </span>
          </div>
          <Progress value={percent} aria-label="Research progress" />
        </div>

        <ol
          className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3"
          aria-label="Research stages"
        >
          {RESEARCH_STAGE_INFO.map((info, index) => {
            const state = states[index];
            return (
              <li
                key={info.stage}
                aria-current={state === "current" ? "step" : undefined}
                data-state={state}
                className={cn(
                  "flex h-[4.75rem] items-start gap-3 rounded-lg border px-3 py-2.5 transition-colors",
                  state === "current" && "border-primary/50 bg-primary/5",
                  state === "upcoming" && "opacity-60",
                )}
              >
                <span
                  className={cn(
                    "mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums",
                    state === "done" &&
                      "border-success bg-success text-success-foreground",
                    state === "current" && "border-primary text-primary",
                    state === "upcoming" && "text-muted-foreground",
                  )}
                  aria-hidden
                >
                  {state === "done" ? (
                    <Check className="size-3.5" />
                  ) : (
                    index + 1
                  )}
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-medium leading-tight text-foreground">
                    {info.label}
                    <span className="sr-only">
                      {state === "done"
                        ? " (done)"
                        : state === "current"
                        ? " (in progress)"
                        : " (upcoming)"}
                    </span>
                  </span>
                  <span className="mt-0.5 line-clamp-2 block text-xs leading-snug text-muted-foreground">
                    {info.description}
                  </span>
                </span>
              </li>
            );
          })}
        </ol>
      </CardContent>
    </Card>
  );
}

/** Placeholder shaped like the memo (answer, issues, statutes, decisions). */
export function MemoSkeleton() {
  return (
    <div className="space-y-6" aria-hidden="true">
      <Card>
        <CardContent className="space-y-3 px-5 pb-6 pt-5 sm:px-6">
          <Skeleton className="h-3 w-28" />
          <Skeleton className="h-5 w-full" />
          <Skeleton className="h-5 w-full" />
          <Skeleton className="h-5 w-11/12" />
          <Skeleton className="h-5 w-3/5" />
        </CardContent>
      </Card>
      {[2, 3, 3].map((rows, section) => (
        <Card key={section}>
          <CardContent className="space-y-3 px-5 pb-5 pt-5 sm:px-6">
            <Skeleton className="h-5 w-40" />
            {Array.from({ length: rows }, (_, row) => (
              <div key={row} className="space-y-2 rounded-lg border p-4">
                <Skeleton className="h-4 w-1/3" />
                <Skeleton className="h-3.5 w-full" />
                <Skeleton className="h-3.5 w-4/5" />
              </div>
            ))}
          </CardContent>
        </Card>
      ))}
    </div>
  );
}
