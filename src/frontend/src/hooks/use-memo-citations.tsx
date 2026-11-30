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
import { buildCitationIndex, type CitationTarget } from "@/lib/research-memo";
import { scrollToElement } from "@/lib/scroll";

/** How long a cited item stays highlighted after its marker is clicked. */
export const CITATION_HIGHLIGHT_MS = 2500;

/** DOM id of the memo item a citation id points to. */
export function citationElementId(id: string): string {
  return `memo-ref-${id}`;
}

interface MemoCitations {
  index: Map<string, CitationTarget>;
  highlightedId: string | null;
  focusCitation: (id: string) => void;
}

const EMPTY: MemoCitations = {
  index: new Map(),
  highlightedId: null,
  focusCitation: () => undefined,
};

const MemoCitationsContext = createContext<MemoCitations>(EMPTY);

/**
 * Makes the memo's `[L1]` / `[S1]` markers navigable: a marker resolves to
 * its statute or decision, and following it scrolls to that item, moves
 * keyboard focus there and briefly highlights it.
 */
export function MemoCitationsProvider({
  memo,
  children,
}: {
  memo: ResearchMemo;
  children: ReactNode;
}) {
  const index = useMemo(() => buildCitationIndex(memo), [memo]);
  const [highlightedId, setHighlightedId] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const focusCitation = useCallback((id: string) => {
    const element = document.getElementById(citationElementId(id));
    if (!element) return;
    scrollToElement(element, "center");
    element.focus({ preventScroll: true });
    setHighlightedId(id);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(
      () => setHighlightedId(null),
      CITATION_HIGHLIGHT_MS,
    );
  }, []);

  const value = useMemo(
    () => ({ index, highlightedId, focusCitation }),
    [index, highlightedId, focusCitation],
  );

  return (
    <MemoCitationsContext.Provider value={value}>
      {children}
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
