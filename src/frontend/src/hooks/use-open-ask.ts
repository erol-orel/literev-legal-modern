import { useSearchParams } from "react-router";

import { type AskScope, scopeParam } from "@/lib/ask-scope";

/**
 * Opens the « Interroger » step of the dossier shown on a theme or on a
 * decision and its neighbours (`?tab=ask&scope=`), as a new history entry
 * so « back » returns to the themes.
 */
export function useOpenAsk(): (scope: AskScope) => void {
  const [searchParams, setSearchParams] = useSearchParams();
  return (scope) => {
    const next = new URLSearchParams(searchParams);
    next.set("tab", "ask");
    next.set("scope", scopeParam(scope));
    next.delete("rag");
    setSearchParams(next);
    window.scrollTo({ top: 0, left: 0 });
  };
}
