import { useEffect, useRef, type ReactNode } from "react";
import { useSearchParams } from "react-router";

import type { Research } from "@/api/research";
import { DossierAnalysis } from "@/components/dossier/dossier-analysis";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";
import { cn } from "@/lib/utils";

type AskMode = "dossier" | "decisions";

/**
 * « Poser une question », under the memo: to the dossier (a follow-up
 * research, starting from this memo) or to the decisions (one answer per
 * selected decision, a theme, or a decision and its neighbours). The mode
 * is in `?ask=decisions`; opened from a theme or a decision, the section
 * scrolls itself into view.
 */
export function DossierAsk({
  research,
  followUp,
}: {
  research: Research;
  followUp: ReactNode;
}) {
  const t = useT(dossierMessages);
  const [searchParams, setSearchParams] = useSearchParams();
  const mode: AskMode =
    searchParams.get("ask") === "decisions" ? "decisions" : "dossier";
  const sectionRef = useRef<HTMLElement>(null);
  const scope = searchParams.get("scope");
  const rag = searchParams.get("rag");

  useEffect(() => {
    if (mode !== "decisions" || (!scope && !rag)) return;
    sectionRef.current?.scrollIntoView?.({ block: "start" });
  }, [mode, scope, rag]);

  const setMode = (value: AskMode) => {
    const next = new URLSearchParams(searchParams);
    if (value === "decisions") next.set("ask", "decisions");
    else {
      next.delete("ask");
      next.delete("scope");
      next.delete("rag");
    }
    setSearchParams(next, { replace: true });
  };
  const option = (value: AskMode, label: string) => (
    <button
      type="button"
      aria-pressed={mode === value}
      onClick={() => setMode(value)}
      className={cn(
        "inline-flex items-center rounded-md px-3 py-1 text-sm font-medium transition-all hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
        mode === value && "bg-card text-foreground shadow-soft",
      )}
    >
      {label}
    </button>
  );

  return (
    <section
      id="ask"
      ref={sectionRef}
      aria-labelledby="ask-title"
      className="scroll-mt-28 space-y-4 border-t pt-6 print:hidden"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="ask-title" className="font-serif text-xl font-semibold">
          {t("askTitle")}
        </h2>
        <div
          role="group"
          aria-label={t("askTarget")}
          className="inline-flex h-9 items-center rounded-lg border bg-muted/70 p-0.5 text-muted-foreground"
        >
          {option("dossier", t("askDossier"))}
          {option("decisions", t("askDecisions"))}
        </div>
      </div>
      <p className="text-sm text-muted-foreground">
        {t(mode === "dossier" ? "askDossierHint" : "askDecisionsHint")}
      </p>
      {mode === "dossier" ? (
        followUp
      ) : (
        <DossierAnalysis
          research={research}
          onOpenThemes={() => {
            const next = new URLSearchParams(searchParams);
            next.set("tab", "themes");
            next.delete("ask");
            next.delete("scope");
            next.delete("rag");
            setSearchParams(next, { replace: true });
            window.scrollTo({ top: 0, left: 0 });
          }}
        />
      )}
    </section>
  );
}
