import { Scale } from "lucide-react";

import { cn } from "@/lib/utils";

/** The gold mark alone: a scales-of-justice glyph on a gold tile. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "relative flex size-8 shrink-0 items-center justify-center rounded-lg bg-linear-to-br from-[hsl(45_96%_70%)] via-primary to-[hsl(36_90%_50%)] text-primary-foreground shadow-soft ring-1 ring-inset ring-black/10",
        className,
      )}
      aria-hidden
    >
      <Scale className="size-[1.05rem]" strokeWidth={2.25} />
    </span>
  );
}

/**
 * LiteRev Legal wordmark, following the theme. `compact` shows the mark only
 * (the name stays available to assistive technology).
 */
export function Logo({
  className,
  compact = false,
}: {
  className?: string;
  compact?: boolean;
}) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <LogoMark />
      {compact ? (
        <span className="sr-only">LiteRev Legal</span>
      ) : (
        <span className="flex items-baseline gap-1.5 whitespace-nowrap">
          <span className="text-[1.05rem] font-semibold tracking-tight text-foreground">
            LiteRev
          </span>{" "}
          <span className="text-[0.68rem] font-semibold uppercase tracking-[0.16em] text-muted-foreground">
            Legal
          </span>
        </span>
      )}
    </span>
  );
}
