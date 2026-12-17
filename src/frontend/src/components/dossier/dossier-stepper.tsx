import {
  ArrowRight,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleDot,
  Loader2,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useId, useRef } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/**
 * Where a step stands: `done` (its data is there), `ready` (open, nothing
 * done yet), `running`, `failed`, or `unavailable` (not yet: `reason` says
 * when it will be).
 */
export type StepState = "done" | "ready" | "running" | "failed" | "unavailable";

export interface DossierStepItem<Id extends string> {
  id: Id;
  label: string;
  state: StepState;
  /** The state in words, under the label (« 312 décisions », « En cours »). */
  note: string;
  /** Why an unavailable step cannot open yet. */
  reason?: string;
}

const STATE_ICONS: Record<StepState, LucideIcon> = {
  done: CircleCheck,
  ready: CircleDot,
  running: Loader2,
  failed: CircleAlert,
  unavailable: CircleDashed,
};

const STATE_COLOURS: Record<StepState, string> = {
  done: "text-success",
  ready: "text-primary-text",
  running: "animate-spin text-primary-text",
  failed: "text-destructive-text",
  unavailable: "text-muted-foreground",
};

/**
 * The steps of a dossier (ADR 0010), numbered, on top of the page: each
 * says its state with an icon and words; the open one is
 * `aria-current="step"`. An unavailable step stays focusable, with its
 * reason as its description and title, but does not open. Scrolls
 * sideways on a narrow screen.
 */
export function DossierStepper<Id extends string>({
  label,
  steps,
  current,
  onSelect,
}: {
  label: string;
  steps: DossierStepItem<Id>[];
  current: Id;
  onSelect: (id: Id) => void;
}) {
  const baseId = useId();
  const navRef = useRef<HTMLElement>(null);
  // On a narrow screen, scroll the open step into the strip (sideways only).
  useEffect(() => {
    const nav = navRef.current;
    const open = nav?.querySelector<HTMLElement>("[aria-current='step']");
    if (!nav || !open) return;
    const left = open.offsetLeft;
    if (
      left < nav.scrollLeft ||
      left + open.offsetWidth > nav.scrollLeft + nav.clientWidth
    ) {
      nav.scrollLeft = left - 8;
    }
  }, [current]);
  return (
    <nav
      ref={navRef}
      aria-label={label}
      className="relative -mx-1 mb-6 overflow-x-auto print:hidden"
    >
      <ol className="flex min-w-max items-center gap-1 px-1 py-1">
        {steps.map((step, index) => {
          const isCurrent = step.id === current;
          const unavailable = step.state === "unavailable";
          const reasonId = `${baseId}-${step.id}-reason`;
          const Icon = STATE_ICONS[step.state];
          return (
            <li key={step.id} className="flex items-center gap-1">
              {index > 0 && (
                <span aria-hidden className="h-px w-4 bg-border sm:w-6" />
              )}
              <button
                type="button"
                aria-current={isCurrent ? "step" : undefined}
                aria-disabled={unavailable || undefined}
                aria-describedby={step.reason ? reasonId : undefined}
                title={step.reason}
                data-state={step.state}
                onClick={() => {
                  if (!unavailable) onSelect(step.id);
                }}
                className={cn(
                  "flex items-center gap-2.5 rounded-xl border px-3 py-2 text-left transition-colors focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background",
                  isCurrent
                    ? "border-primary/40 bg-card shadow-xs"
                    : "border-transparent hover:bg-accent",
                  unavailable && "cursor-not-allowed hover:bg-transparent",
                )}
              >
                <span
                  aria-hidden
                  className={cn(
                    "flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold tabular-nums",
                    isCurrent
                      ? "bg-primary text-primary-foreground"
                      : "bg-muted text-muted-foreground",
                  )}
                >
                  {index + 1}
                </span>
                <span className="flex flex-col leading-tight">
                  <span
                    className={cn(
                      "text-sm font-medium",
                      unavailable ? "text-muted-foreground" : "text-foreground",
                    )}
                  >
                    {step.label}
                  </span>
                  <span className="flex items-center gap-1 text-xs text-muted-foreground">
                    <Icon
                      aria-hidden
                      className={cn("size-3.5", STATE_COLOURS[step.state])}
                    />
                    {step.note}
                  </span>
                </span>
              </button>
              {step.reason && (
                <span id={reasonId} className="sr-only">
                  {step.reason}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** Under a step: the next one, as a link-like button (« Voir les thèmes → »). */
export function NextStepHint({
  label,
  onClick,
}: {
  label: string;
  onClick: () => void;
}) {
  return (
    <div className="mt-8 flex justify-end border-t pt-4 print:hidden">
      <Button variant="ghost" onClick={onClick}>
        {label} <ArrowRight aria-hidden />
      </Button>
    </div>
  );
}
