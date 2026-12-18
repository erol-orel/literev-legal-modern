import {
  ListChecks,
  MessageSquareText,
  Network,
  ShieldCheck,
  type LucideIcon,
} from "lucide-react";
import { useSearchParams } from "react-router";

import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";

type GuideKey = "guideSources" | "guideThemes" | "guideChoose" | "guideAsk";

/**
 * « Et maintenant ? », after the memo: the path through the dossier —
 * check the sources, explore the themes, choose what to read or set aside
 * and run again, ask a question (to the dossier or to the decisions).
 */
export function DossierGuide() {
  const t = useT(dossierMessages);
  const [searchParams, setSearchParams] = useSearchParams();

  const open = (change: (next: URLSearchParams) => void) => {
    const next = new URLSearchParams(searchParams);
    change(next);
    setSearchParams(next, { replace: true });
    window.scrollTo({ top: 0, left: 0 });
  };
  const items: { key: GuideKey; icon: LucideIcon; onClick: () => void }[] = [
    {
      key: "guideSources",
      icon: ShieldCheck,
      onClick: () => open((next) => next.set("view", "sources")),
    },
    {
      key: "guideThemes",
      icon: Network,
      onClick: () => open((next) => next.set("tab", "themes")),
    },
    {
      key: "guideChoose",
      icon: ListChecks,
      onClick: () => open((next) => next.set("tab", "decisions")),
    },
    {
      key: "guideAsk",
      icon: MessageSquareText,
      onClick: () =>
        document
          .getElementById("ask")
          ?.scrollIntoView?.({ behavior: "smooth", block: "start" }),
    },
  ];

  return (
    <nav
      aria-labelledby="guide-title"
      className="rounded-xl border bg-card p-4 print:hidden"
    >
      <h2 id="guide-title" className="mb-3 text-sm font-semibold">
        {t("guideTitle")}
      </h2>
      <ol className="grid gap-2 sm:grid-cols-2">
        {items.map(({ key, icon: Icon, onClick }, index) => (
          <li key={key}>
            <button
              type="button"
              onClick={onClick}
              className="flex h-full w-full items-start gap-3 rounded-lg border border-transparent p-2.5 text-left transition-colors hover:border-border hover:bg-muted/60 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span
                aria-hidden
                className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary"
              >
                <Icon className="size-4" />
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-medium">
                  <span className="sr-only">{index + 1}. </span>
                  {t(key)}
                </span>
                <span className="block text-xs text-muted-foreground">
                  {t(`${key}Body`)}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}
