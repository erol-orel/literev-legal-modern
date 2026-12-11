import { CornerUpLeft } from "lucide-react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import type { ResearchMemo } from "@/api/research";
import { useAppContext } from "@/hooks/use-app-context";
import { memoLabels, type MemoLabels } from "@/lib/research-labels";
import {
  memoContext,
  type CitationTarget,
  type MemoContext,
} from "@/lib/research-memo";
import { revealElement, scrollToElement } from "@/lib/scroll";

/** How long a cited item stays highlighted after its marker is clicked. */
export const CITATION_HIGHLIGHT_MS = 2500;

/** How long the "back to the text" button stays after a jump. */
export const RETURN_BUTTON_MS = 30_000;

/** DOM id of the memo item a citation id points to. */
export function citationElementId(id: string): string {
  return `memo-ref-${id}`;
}

const quietlyFocused = new WeakSet<HTMLElement>();

/**
 * Give `element` focus back without what its focus handler does on arrival
 * (a citation marker opening its preview card): returning to the text is
 * not a request to read the preview again.
 */
export function focusQuietly(element: HTMLElement): void {
  quietlyFocused.add(element);
  try {
    element.focus({ preventScroll: true });
  } finally {
    quietlyFocused.delete(element);
  }
}

/** Whether `element` is receiving focus from {@link focusQuietly}. */
export function isQuietFocus(element: HTMLElement): boolean {
  return quietlyFocused.has(element);
}

interface MemoCitations {
  index: Map<string, CitationTarget>;
  /** Labels in the memo's language (for the citation previews). */
  labels: MemoLabels;
  /** Puts engine text in a lawyer's words (court names, issue numbers). */
  clean: (text: string) => string;
  /** The memo with its labels, citations and sources; null outside a memo. */
  context: MemoContext | null;
  highlightedId: string | null;
  /** Jump to the cited item; `origin` is where to come back to. */
  focusCitation: (id: string, origin?: HTMLElement | null) => void;
}

const EMPTY: MemoCitations = {
  index: new Map(),
  labels: memoLabels(null),
  clean: (text) => text,
  context: null,
  highlightedId: null,
  focusCitation: () => undefined,
};

const MemoCitationsContext = createContext<MemoCitations>(EMPTY);

/**
 * Makes the memo's `[L1]` / `[S1]` markers navigable: a marker resolves to
 * its statute or decision, and following it scrolls to that item, moves
 * keyboard focus there and briefly highlights it. A floating "back to the
 * text" button then returns to the marker — on a phone the cited item can be
 * screens away from the sentence that cited it.
 */
export function MemoCitationsProvider({
  memo,
  children,
}: {
  memo: ResearchMemo;
  children: ReactNode;
}) {
  const { search } = useAppContext();
  const context = useMemo(
    () =>
      memoContext(
        memo,
        new Map(search.sources.map((source) => [source.value, source.label])),
      ),
    [memo, search.sources],
  );
  const [highlightedId, setHighlightedId] = useState<string | null>(null);
  const [returnTo, setReturnTo] = useState<HTMLElement | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const returnTimer = useRef<number | undefined>(undefined);

  useEffect(
    () => () => {
      window.clearTimeout(timer.current);
      window.clearTimeout(returnTimer.current);
    },
    [],
  );

  const focusCitation = useCallback(
    (id: string, origin?: HTMLElement | null) => {
      const element = document.getElementById(citationElementId(id));
      if (!element) return;
      // The appendix holding the source opens first.
      revealElement(element);
      scrollToElement(element, "center");
      element.focus({ preventScroll: true });
      setHighlightedId(id);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(
        () => setHighlightedId(null),
        CITATION_HIGHLIGHT_MS,
      );
      setReturnTo(origin ?? null);
      window.clearTimeout(returnTimer.current);
      if (origin) {
        returnTimer.current = window.setTimeout(
          () => setReturnTo(null),
          RETURN_BUTTON_MS,
        );
      }
    },
    [],
  );

  const goBack = () => {
    if (returnTo?.isConnected) {
      scrollToElement(returnTo, "center");
      focusQuietly(returnTo);
    }
    setReturnTo(null);
    window.clearTimeout(returnTimer.current);
  };

  const value = useMemo(
    () => ({
      index: context.index,
      labels: context.labels,
      clean: context.clean,
      context,
      highlightedId,
      focusCitation,
    }),
    [context, highlightedId, focusCitation],
  );

  return (
    <MemoCitationsContext.Provider value={value}>
      {children}
      {returnTo && (
        <button
          type="button"
          onClick={goBack}
          className="fixed bottom-5 left-1/2 z-40 inline-flex -translate-x-1/2 items-center gap-1.5 rounded-full border bg-card px-4 py-2 text-sm font-medium text-foreground shadow-lg transition-colors hover:bg-accent print:hidden"
        >
          <CornerUpLeft className="size-4" aria-hidden />
          {context.labels.backToText}
        </button>
      )}
    </MemoCitationsContext.Provider>
  );
}

export function useMemoCitations(): MemoCitations {
  return useContext(MemoCitationsContext);
}

/** Props that make a memo item a citation target (id, focusable, highlight). */
export function useCitationTarget(id: string): {
  id: string;
  tabIndex: -1;
  "data-highlighted": boolean;
} {
  const { highlightedId } = useMemoCitations();
  return {
    id: citationElementId(id),
    tabIndex: -1,
    "data-highlighted": highlightedId === id,
  };
}
