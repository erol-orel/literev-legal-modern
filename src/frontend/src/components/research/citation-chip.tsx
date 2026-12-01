import { BookOpen, Gavel } from "lucide-react";

import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useMemoCitations } from "@/hooks/use-memo-citations";
import { cn } from "@/lib/utils";

/**
 * An inline `[L1]` / `[S1]` marker. It names the cited article or decision in
 * a tooltip, and clicking it (or Enter/Space) scrolls to that item in the
 * memo and highlights it. Unknown ids — a citation the verifier dropped —
 * render as an inert, struck-through marker instead of a dead link.
 */
export function CitationChip({
  id,
  className,
}: {
  id: string;
  className?: string;
}) {
  const { index, focusCitation } = useMemoCitations();
  const target = index.get(id);

  if (!target) {
    return (
      <span
        className={cn(
          "mx-0.5 inline-flex items-center rounded border border-dashed px-1 align-baseline font-mono text-[0.7rem] text-muted-foreground line-through",
          className,
        )}
        title="This reference is not part of the memo's sources"
      >
        {id}
      </span>
    );
  }

  const Icon = target.kind === "statute" ? BookOpen : Gavel;

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={(event) => focusCitation(id, event.currentTarget)}
          aria-label={`${target.detail} (${id})`}
          data-citation={id}
          className={cn(
            "mx-0.5 inline-flex items-center gap-0.5 rounded border border-primary/30 bg-primary/5 px-1 align-baseline font-mono text-[0.7rem] font-medium leading-4 text-primary transition-colors hover:border-primary hover:bg-primary/10 print:border-0 print:bg-transparent print:px-0",
            className,
          )}
        >
          <Icon className="size-2.5 shrink-0 print:hidden" aria-hidden />
          <span className="print:hidden">{id}</span>
          {/* On paper the reader cannot hover: print the citation itself. */}
          <span className="hidden font-sans print:inline">
            [{target.label}]
          </span>
        </button>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs text-xs">
        {target.detail}
      </TooltipContent>
    </Tooltip>
  );
}

/** A row of citation chips for an item's `citations` array. */
export function CitationList({
  ids,
  className,
}: {
  ids: string[];
  className?: string;
}) {
  if (ids.length === 0) return null;
  return (
    <span
      className={cn("inline-flex flex-wrap items-center gap-y-1", className)}
    >
      {[...new Set(ids)].map((id) => (
        <CitationChip key={id} id={id} />
      ))}
    </span>
  );
}
