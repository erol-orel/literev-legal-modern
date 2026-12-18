import { useSearchParams } from "react-router";

import { type AskScope, scopeParam } from "@/lib/ask-scope";

/**
 * Opens the question to a theme or to a decision and its neighbours
 * (`scope=`), as a new history entry so « back » returns to the themes.
 * `tab` (a corpus dossier): its « Interroger » step, `?tab=ask`. `answer`
 * (a research dossier): « Poser une question » under the memo, aimed at
 * the decisions (`?ask=decisions`), which scrolls itself into view.
 */
export function useOpenAsk(
  target: "tab" | "answer" = "tab",
): (scope: AskScope) => void {
  const [searchParams, setSearchParams] = useSearchParams();
  return (scope) => {
    const next = new URLSearchParams(searchParams);
    if (target === "tab") {
      next.set("tab", "ask");
      window.scrollTo({ top: 0, left: 0 });
    } else {
      next.delete("tab");
      next.delete("view");
      next.delete("theme");
      next.set("ask", "decisions");
    }
    next.set("scope", scopeParam(scope));
    next.delete("rag");
    setSearchParams(next);
  };
}
