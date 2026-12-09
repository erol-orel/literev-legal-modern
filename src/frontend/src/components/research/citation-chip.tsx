import { Popover as PopoverPrimitive } from "radix-ui";
import {
  BadgeCheck,
  BookOpen,
  ExternalLink,
  FileText,
  Gavel,
  LocateFixed,
} from "lucide-react";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { Link } from "react-router";

import { DECISION_LINK_STATE } from "@/api/research";
import { Badge } from "@/components/ui/badge";
import {
  focusQuietly,
  isQuietFocus,
  useMemoCitations,
} from "@/hooks/use-memo-citations";
import type { MemoLabels } from "@/lib/research-labels";
import type { CitationTarget } from "@/lib/research-memo";
import { cn } from "@/lib/utils";

/** Fedlex is a name: the same in every language. */
const FEDLEX = "Fedlex";

/** Hover delays: open deliberately, close late enough to reach the card. */
const OPEN_DELAY_MS = 250;
const CLOSE_DELAY_MS = 200;

const TABBABLE = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "details > summary:first-of-type",
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

/**
 * Whether Tab can reach `element`: not taken out of the tab order
 * (`tabindex="-1"`), nor hidden by CSS, `hidden` or `inert`.
 */
function reachable(element: HTMLElement): boolean {
  if (element.getAttribute("tabindex") === "-1") return false;
  if (element.closest("[hidden], [inert]")) return false;
  // Without layout (jsdom) there is no checkVisibility: count it as shown.
  return typeof element.checkVisibility === "function"
    ? element.checkVisibility({ checkVisibilityCSS: true })
    : true;
}

function tabbables(root: ParentNode): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(TABBABLE)).filter(
    reachable,
  );
}

/** Focus what follows `element` in the page's tab order, skipping `skip`. */
function focusAfter(element: HTMLElement, skip: HTMLElement | null): void {
  const order = tabbables(document).filter(
    (candidate) => candidate === element || !skip?.contains(candidate),
  );
  order[order.indexOf(element) + 1]?.focus();
}

/** What the marker cites: excerpt, verified passage and where to read it. */
function PreviewCard({
  target,
  labels,
  onShowInMemo,
}: {
  target: CitationTarget;
  labels: MemoLabels;
  onShowInMemo: () => void;
}) {
  return (
    <div className="space-y-2">
      <p className="font-semibold leading-snug text-foreground">
        {target.detail}
      </p>
      {target.stance && (
        <Badge
          variant={target.stance === "adverse" ? "warning" : "muted"}
          title={labels.assessment}
        >
          <span className="sr-only">
            {labels.assessment}
            {labels.colon}
          </span>
          {labels.stances[target.stance]}
        </Badge>
      )}
      {target.excerpt && (
        <p className="line-clamp-5 whitespace-pre-line text-foreground/90">
          {target.excerpt}
        </p>
      )}
      {target.quote && (
        <figure className="space-y-1">
          <blockquote className="line-clamp-4 border-l-2 border-primary/40 pl-2 font-serif italic text-foreground/80">
            « {target.quote} »
          </blockquote>
          <figcaption className="flex flex-wrap items-center gap-1 pl-2 text-success">
            <BadgeCheck className="size-3" aria-hidden />
            {labels.quoteVerified}
            {target.pinpoint && (
              <span className="text-muted-foreground">
                {" "}
                · {target.pinpoint}
              </span>
            )}
          </figcaption>
        </figure>
      )}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 font-medium">
        {target.passagePath && (
          <Link
            to={target.passagePath}
            state={DECISION_LINK_STATE}
            className="inline-flex items-center gap-1 text-primary-text hover:underline"
          >
            <FileText className="size-3" aria-hidden />
            {target.quote ? labels.openAtPassage : labels.openDecision}
          </Link>
        )}
        {target.kind === "statute" && target.url && (
          <a
            href={target.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-primary-text hover:underline"
          >
            <ExternalLink className="size-3" aria-hidden />
            {FEDLEX}
            <span className="sr-only">{labels.newTab}</span>
          </a>
        )}
        <button
          type="button"
          onClick={onShowInMemo}
          className="inline-flex items-center gap-1 text-primary-text hover:underline"
        >
          <LocateFixed className="size-3" aria-hidden />
          {labels.showInMemo}
        </button>
      </div>
    </div>
  );
}

/**
 * An inline `[L1]` / `[S1]` marker. Clicking it (or Enter/Space) scrolls to
 * the cited article or decision in the memo and highlights it. Hovering it,
 * or reaching it with the keyboard, opens a card with the holding and the
 * verified passage (or the article's text) and links to read it: Tab moves
 * into the card, Tab past its last link moves on in the text, Escape closes
 * it. Touch screens skip the card: a tap jumps to the item, which has the
 * same links. Unknown ids — a citation the verifier dropped — render as an
 * inert, struck-through marker instead of a dead link.
 *
 * The chip reads as the reference (« ATF 143 IV 339 », « Art. 429 CPP »);
 * `compact` shows only its icon, where the sentence already names it.
 */
export function CitationChip({
  id,
  compact = false,
  className,
}: {
  id: string;
  compact?: boolean;
  className?: string;
}) {
  const { index, labels, focusCitation } = useMemoCitations();
  const target = index.get(id);
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);
  // A click focuses the marker too, but it jumps away: no card for that.
  const pointerDown = useRef(false);
  const contentId = useId();

  useEffect(() => () => window.clearTimeout(timer.current), []);

  if (!target) {
    return (
      <span
        className={cn(
          "mx-0.5 inline-flex items-center rounded border border-dashed px-1 align-baseline font-mono text-[0.7rem] text-muted-foreground line-through",
          className,
        )}
        title={labels.inertCitation}
      >
        {id}
      </span>
    );
  }

  const setOpenLater = (next: boolean, delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(next), delay);
  };
  const close = () => {
    window.clearTimeout(timer.current);
    setOpen(false);
  };
  // Focus put back on the marker (by the card, or "back to the text")
  // must not reopen the card.
  const focusChip = () => {
    if (triggerRef.current) focusQuietly(triggerRef.current);
  };
  const showInMemo = () => {
    close();
    focusCitation(id, triggerRef.current);
  };
  const isMouse = (event: PointerEvent) => event.pointerType === "mouse";

  const onChipKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key !== "Tab" || event.shiftKey || !open) return;
    const first = contentRef.current ? tabbables(contentRef.current)[0] : null;
    if (first) {
      event.preventDefault();
      first.focus();
    }
  };

  const onCardKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "Tab" || !contentRef.current) return;
    const items = tabbables(contentRef.current);
    if (event.shiftKey && document.activeElement === items[0]) {
      event.preventDefault();
      focusChip();
    } else if (
      !event.shiftKey &&
      document.activeElement === items[items.length - 1] &&
      triggerRef.current
    ) {
      event.preventDefault();
      close();
      focusAfter(triggerRef.current, contentRef.current);
    }
  };

  const Icon = target.kind === "statute" ? BookOpen : Gavel;

  return (
    <PopoverPrimitive.Root open={open} onOpenChange={setOpen}>
      <PopoverPrimitive.Anchor asChild>
        <button
          ref={triggerRef}
          type="button"
          onClick={(event) => {
            pointerDown.current = false;
            close();
            focusCitation(id, event.currentTarget);
          }}
          onPointerDown={() => {
            pointerDown.current = true;
          }}
          onPointerEnter={(event) => {
            if (isMouse(event)) setOpenLater(true, OPEN_DELAY_MS);
          }}
          onPointerLeave={(event) => {
            if (isMouse(event)) setOpenLater(false, CLOSE_DELAY_MS);
          }}
          onFocus={(event) => {
            if (pointerDown.current || isQuietFocus(event.currentTarget))
              return;
            window.clearTimeout(timer.current);
            setOpen(true);
          }}
          onBlur={(event) => {
            pointerDown.current = false;
            if (!contentRef.current?.contains(event.relatedTarget as Node)) {
              close();
            }
          }}
          onKeyDown={onChipKeyDown}
          aria-label={target.detail}
          aria-describedby={open ? contentId : undefined}
          data-citation={id}
          className={cn(
            "mx-0.5 inline-flex max-w-full items-center gap-1 rounded border border-primary/30 bg-primary/5 px-1 align-baseline text-[0.75rem] font-medium leading-4 text-primary-text transition-colors hover:border-primary hover:bg-primary/10 print:border-0 print:bg-transparent print:px-0",
            compact && "px-0.5 print:hidden",
            className,
          )}
        >
          <Icon className="size-2.5 shrink-0 print:hidden" aria-hidden />
          {!compact && (
            // On paper the reader cannot hover: the reference in brackets.
            <span className="truncate" title={target.label}>
              <span className="hidden print:inline">(</span>
              {target.label}
              <span className="hidden print:inline">)</span>
            </span>
          )}
        </button>
      </PopoverPrimitive.Anchor>
      <PopoverPrimitive.Portal>
        <PopoverPrimitive.Content
          ref={contentRef}
          id={contentId}
          aria-label={target.detail}
          side="top"
          align="start"
          sideOffset={6}
          collisionPadding={12}
          // A preview: focus stays on the marker until the user tabs in.
          onOpenAutoFocus={(event) => event.preventDefault()}
          onCloseAutoFocus={(event) => event.preventDefault()}
          onFocusOutside={(event) => {
            if (event.target === triggerRef.current) event.preventDefault();
          }}
          onEscapeKeyDown={(event) => {
            if (contentRef.current?.contains(document.activeElement)) {
              event.preventDefault();
              close();
              focusChip();
            }
          }}
          onPointerEnter={() => window.clearTimeout(timer.current)}
          onPointerLeave={(event) => {
            if (isMouse(event)) setOpenLater(false, CLOSE_DELAY_MS);
          }}
          onKeyDown={onCardKeyDown}
          // Portalled out of the memo: restate the memo's language.
          lang={labels.locale}
          className="z-50 w-80 max-w-[calc(100vw-2rem)] rounded-md border bg-popover p-3 text-xs text-popover-foreground shadow-md outline-hidden animate-in fade-in-0 zoom-in-95 print:hidden"
        >
          <PreviewCard
            target={target}
            labels={labels}
            onShowInMemo={showInMemo}
          />
        </PopoverPrimitive.Content>
      </PopoverPrimitive.Portal>
    </PopoverPrimitive.Root>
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
