import { useEffectEvent, useLayoutEffect } from "react";
import { useNavigationType } from "react-router";

/**
 * Scroll to the top when the page is reached by a link (or `key` changes
 * because of one). Back/forward navigation is left to the browser, which
 * restores the previous scroll position. A layout effect, so it runs before
 * any child's own scrolling (e.g. jumping to a highlighted passage).
 */
export function useScrollReset(key: unknown): void {
  const navigationType = useNavigationType();
  const resetUnlessBackOrForward = useEffectEvent(() => {
    if (navigationType !== "POP") window.scrollTo({ top: 0, left: 0 });
  });

  useLayoutEffect(() => {
    // Only `key` triggers a reset: replacing the URL's query string (e.g. to
    // remember a search term) must not jump to the top.
    resetUnlessBackOrForward();
  }, [key]);
}
