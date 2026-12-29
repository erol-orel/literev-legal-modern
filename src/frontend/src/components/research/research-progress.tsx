import { Bell, BellRing, Check, Hourglass } from "lucide-react";
import { useEffect, useState } from "react";

import { stageIndex, stageStates, type Research } from "@/api/research";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { askNotify, notifyPermission } from "@/lib/notify";
import { secondsLeft } from "@/lib/research-eta";
import { RESEARCH_STAGE_INFO } from "@/lib/research-labels";
import { localizeProgress } from "@/lib/server-messages";
import { clampPercent, cn } from "@/lib/utils";

/** `4:05`, or `1:02:09` past an hour. */
function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = String(total % 60).padStart(2, "0");
  return hours
    ? `${hours}:${String(minutes).padStart(2, "0")}:${seconds}`
    : `${minutes}:${seconds}`;
}

/** Time since `start` (an ISO date), refreshed every second; null if unknown. */
function useElapsed(start: string): number | null {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const started = Date.parse(start);
  return Number.isNaN(started) ? null : now - started;
}

/**
 * The running state: a six-step stepper driven by `stage`, the overall
 * `progress`, the time elapsed since the research was asked and the
 * engine's latest `message`, and a line saying the lawyer can leave: the
 * research goes on without the page. Every row has a fixed height and the message
 * is a single truncated line, so nothing moves while the research advances.
 * The stepper never moves backwards: an unknown stage falls back to the
 * stage matching the progress, and never below the last stage shown (the
 * component is keyed by research id).
 */
export function ResearchProgress({ research }: { research: Research }) {
  const t = useT(researchMessages);
  const percent = clampPercent(research.progress);
  const elapsed = useElapsed(research.created_at);
  const reached = stageIndex(research.stage, percent);
  const [highest, setHighest] = useState(reached);
  if (reached > highest) setHighest(reached);
  const current = Math.max(reached, highest);
  const states = stageStates(research.status, current);
  const pending = research.status === "pending";
  const message = pending ? t("queued") : localizeProgress(research.message) || t("working");
  const left = pending ? null : secondsLeft(research.stage, percent);
  const [permission, setPermission] = useState(notifyPermission);

  return (
    <Card className="border-primary/30">
      <CardContent className="space-y-5 px-5 pb-6 pt-5 sm:px-6">
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-3">
            <p className="flex min-w-0 items-center gap-2 text-sm font-medium text-foreground">
              {pending ? (
                <Hourglass
                  className="size-4 shrink-0 text-primary-text"
                  aria-hidden
                />
              ) : (
                <Spinner className="size-4 shrink-0 text-primary-text" />
              )}
              <span className="truncate" role="status" aria-live="polite">
                {message}
              </span>
            </p>
            <span className="flex shrink-0 items-baseline gap-3 tabular-nums">
              {elapsed !== null && (
                <span className="text-xs text-muted-foreground">
                  {t("elapsed", { time: formatElapsed(elapsed) })}
                </span>
              )}
              {left !== null && (
                <span className="text-xs font-medium text-foreground">
                  {left < 60
                    ? t("leftSoon")
                    : t("leftMinutes", { count: Math.ceil(left / 60) })}
                </span>
              )}
              <span className="text-sm font-semibold text-foreground">
                {Math.round(percent)}%
              </span>
            </span>
          </div>
          <Progress value={percent} aria-label={t("progressLabel")} />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs leading-relaxed text-muted-foreground">
              {t("canLeave")}
            </p>
            {permission === "default" && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => void askNotify().then(setPermission)}
              >
                <Bell aria-hidden /> {t("notifyMe")}
              </Button>
            )}
            {permission === "granted" && (
              <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <BellRing className="size-3.5" aria-hidden /> {t("notifyOn")}
              </span>
            )}
          </div>
        </div>

        <ol
          className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3"
          aria-label={t("stagesLabel")}
        >
          {RESEARCH_STAGE_INFO.map((info, index) => {
            const state = states[index];
            return (
              <li
                key={info.stage}
                aria-current={state === "current" ? "step" : undefined}
                data-state={state}
                className={cn(
                  "flex h-19 items-start gap-3 rounded-lg border px-3 py-2.5 transition-colors",
                  state === "current" && "border-primary/50 bg-primary/5",
                  // Dashed, not faded: its text keeps its contrast.
                  state === "upcoming" && "border-dashed",
                )}
              >
                <span
                  className={cn(
                    "mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums",
                    state === "done" &&
                      "border-success bg-success text-success-foreground",
                    state === "current" && "border-primary text-primary-text",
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
                  <span className={cn(
                      "block text-sm font-medium leading-tight",
                      state === "upcoming"
                        ? "text-muted-foreground"
                        : "text-foreground",
                    )}>
                    {t(info.label)}
                    <span className="sr-only">
                      {t(
                        state === "done"
                          ? "stageDone"
                          : state === "current"
                            ? "stageCurrent"
                            : "stageUpcoming",
                      )}
                    </span>
                  </span>
                  <span className="mt-0.5 line-clamp-2 block text-xs leading-snug text-muted-foreground">
                    {t(info.description)}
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
