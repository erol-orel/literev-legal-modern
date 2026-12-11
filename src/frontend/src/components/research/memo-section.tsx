import { ChevronDown, type LucideIcon } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { fill, type MemoLabels } from "@/lib/research-labels";
import { focusSection, OPEN_DISCLOSURE_EVENT } from "@/lib/scroll";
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
            <Icon
              className="size-[1.1rem] shrink-0 text-primary-text"
              aria-hidden
            />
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
 * keeps it off paper (the search queries). `openLabel` replaces the label
 * once open. A citation opens it before scrolling to what it holds
 * (`OPEN_DISCLOSURE_EVENT`, lib/scroll.ts): the region opens at once, so
 * the scroll that follows finds its target laid out. `annex` marks an
 * appendix's body (`revealSection`).
 */
export function Disclosure({
  label,
  openLabel,
  children,
  defaultOpen = false,
  printHidden = false,
  annex = false,
  className,
  buttonClassName,
}: {
  label: ReactNode;
  openLabel?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  printHidden?: boolean;
  annex?: boolean;
  className?: string;
  buttonClassName?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const regionId = useId();
  const regionRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const region = regionRef.current;
    if (!region) return;
    // Synchronous: the caller scrolls right after the event.
    const reveal = () => flushSync(() => setOpen(true));
    region.addEventListener(OPEN_DISCLOSURE_EVENT, reveal);
    return () => region.removeEventListener(OPEN_DISCLOSURE_EVENT, reveal);
  }, []);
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
        {open && openLabel ? openLabel : label}
      </button>
      {/* An inline style, not the `hidden` attribute (`!important` in
          Tailwind): paper shows the content in full. */}
      <div
        id={regionId}
        ref={regionRef}
        data-disclosure=""
        data-annex-body={annex ? "" : undefined}
        data-state={open ? "open" : "closed"}
        style={open ? undefined : { display: "none" }}
        className={cn(!open && !printHidden && "print:block!")}
      >
        {children}
      </div>
    </div>
  );
}

/**
 * An appendix's content, collapsed on screen behind « Tout afficher (n) »
 * (« Afficher » without a count), printed in full: the memo's body comes
 * first, its sources a click away (docs/legal-research.md, « The note and
 * the full dossier »).
 */
export function AnnexBody({
  count,
  labels,
  children,
}: {
  count?: number;
  labels: MemoLabels;
  children: ReactNode;
}) {
  return (
    <Disclosure
      annex
      label={
        count == null ? labels.showSection : fill(labels.showAll, { count })
      }
      openLabel={labels.showLess}
      buttonClassName="text-sm"
    >
      <div className="pt-3">{children}</div>
    </Disclosure>
  );
}
