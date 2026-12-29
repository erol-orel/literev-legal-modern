import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface EmptyStateProps {
  icon?: LucideIcon;
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
  /** Its title's level: `h1` when it is all the page shows. */
  heading?: "h1" | "h2" | "h3";
}

/** Consistent, friendly empty / zero-result state. */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className,
  heading: Heading = "h3",
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        "relative flex flex-col items-center justify-center overflow-hidden rounded-2xl border border-dashed bg-card/60 px-6 py-14 text-center",
        className,
      )}
    >
      {Icon && (
        <div className="mb-4 flex size-12 items-center justify-center rounded-xl border bg-card text-muted-foreground shadow-soft">
          <Icon className="size-5" aria-hidden />
        </div>
      )}
      <Heading className="text-base font-semibold tracking-tight text-foreground">
        {title}
      </Heading>
      {description && (
        <p className="mt-1.5 max-w-sm text-sm text-pretty text-muted-foreground">
          {description}
        </p>
      )}
      {action && <div className="mt-6">{action}</div>}
    </div>
  );
}
