import { useEffect } from "react";

/** Set the browser tab title while a page is mounted, then restore it. */
export function useDocumentTitle(title: string | null | undefined): void {
  useEffect(() => {
    if (!title) return;
    const previous = document.title;
    document.title = `${title} · LiteRev Legal`;
    return () => {
      document.title = previous;
    };
  }, [title]);
}
