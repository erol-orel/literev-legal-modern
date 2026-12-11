import { ChevronDown, type LucideIcon } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { focusSection } from "@/lib/scroll";
import { cn } from "@/lib/utils";

/**
 * A line that sends the reader to another section (« Tous les délais … :
 * voir « Procédure et délais ». »): the `{section}` of `template` is a link
 * to it.
 */
export function SectionPointer({
  template,
  section,
  target,
  className,
}: {
  template: string;
  section: string;
  /** The `id` of the section. */
  target: string;
  className?: string;
}) {
  const [before, after = ""] = template.split("{section}");
  return (
    <p className={cn("text-xs text-muted-foreground", className)}>
      {before}
      <a
        href={`#${target}`}
        onClick={(event) => {
          event.preventDefault();
          focusSection(target);
        }}
        className="font-medium text-primary-text hover:underline"
      >
        {section}
      </a>
      {after}
    </p>
  );
}

/**
 * One memo section: a card with an `h2` heading (in the memo's language),
 * an optional count and an anchor id the table of contents scrolls to.
 * `accent` marks page 1 (« L'essentiel »).
 */
export function MemoSection({
  id,
  title,
  icon: Icon,
  count,
  accent = false,
  children,
  className,
}: {
  id: string;
  title: string;
  icon?: LucideIcon;
  count?: number;
  accent?: boolean;
  children: ReactNode;
  className?: string;
}) {
  const headingId = `${id}-heading`;
  return (
    <section
      id={id}
      aria-labelledby={headingId}
      tabIndex={-1}
      className={cn("scroll-mt-20 rounded-lg outline-hidden", className)}
    >
      <Card
        className={cn(
          "print:border-0 print:shadow-none",
          accent && "overflow-hidden",
        )}
      >
        {accent && (
          <div className="h-1 w-full bg-linear-to-r from-primary/70 to-primary print:hidden" />
        )}
        <div className="flex items-center gap-2 px-5 pb-3 pt-5 sm:px-6 print:break-after-avoid print:px-0">
          {Icon && (
            <Icon className="size-[1.1rem] shrink-0 text-primary-text" aria-hidden />
          )}
          <h2
            id={headingId}
            className="text-base font-semibold tracking-tight text-foreground"
          >
            {title}
          </h2>
          {count != null && (
            <Badge variant="muted" className="tabular-nums">
              {count}
            </Badge>
          )}
        </div>
        <CardContent className="px-5 pb-5 sm:px-6 print:px-0">
          {children}
        </CardContent>
      </Card>
    </section>
  );
}

/** A small uppercase field label inside a memo item. */
export function FieldLabel({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <p
      className={cn(
        "text-[0.7rem] font-semibold uppercase tracking-wide text-muted-foreground",
        className,
      )}
    >
      {children}
    </p>
  );
}

/**
 * A disclosure (button + region). The content stays in the DOM while
 * collapsed so printing the memo shows it in full, unless `printHidden`
 * keeps it off paper (the search queries).
 */
export function Disclosure({
  label,
  children,
  defaultOpen = false,
  printHidden = false,
  className,
  buttonClassName,
}: {
  label: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  printHidden?: boolean;
  className?: string;
  buttonClassName?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const regionId = useId();
  return (
    <div className={cn(printHidden && "print:hidden", className)}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={regionId}
        onClick={() => setOpen((value) => !value)}
        className={cn(
          "inline-flex items-center gap-1 rounded text-left text-xs font-medium text-primary-text hover:underline print:hidden",
          buttonClassName,
        )}
      >
        <ChevronDown
          className={cn(
            "size-3.5 shrink-0 transition-transform",
            open && "rotate-180",
          )}
          aria-hidden
        />
        {label}
      </button>
      {/* An inline style, not the `hidden` attribute (`!important` in
          Tailwind): paper shows the content in full. */}
      <div
        id={regionId}
        data-state={open ? "open" : "closed"}
        style={open ? undefined : { display: "none" }}
        className={cn(!open && !printHidden && "print:block!")}
      >
        {children}
      </div>
    </div>
  );
}
