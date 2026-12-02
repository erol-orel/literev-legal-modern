import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

import type { ResearchMemo } from "@/api/research";
import {
  DraftSection,
  ScenariosSection,
} from "@/components/research/assessment";
import { CalculationSection } from "@/components/research/calculation";
import { CaseLawSection } from "@/components/research/case-law";
import { LegalBasesSection } from "@/components/research/legal-bases";
import { MemoHero } from "@/components/research/memo-hero";
import {
  ArgumentsSection,
  CourtPreparationSection,
  FactsSection,
  IssuesSection,
  ProcedureSection,
  RisksAndGapsSection,
} from "@/components/research/memo-sections";
import { Markdown } from "@/components/research/markdown";
import { SearchTraceSection } from "@/components/research/search-trace";
import { VerificationPanel } from "@/components/research/verification-panel";
import { MemoCitationsProvider } from "@/hooks/use-memo-citations";
import { memoLabels } from "@/lib/research-labels";
import { scrollToElement } from "@/lib/scroll";

interface TocEntry {
  id: string;
  label: string;
}

/**
 * Table of contents built from the sections actually rendered (each one is a
 * `section[id]` labelled by its heading), so it can never list an empty one.
 */
function MemoToc({ entries }: { entries: TocEntry[] }) {
  if (entries.length === 0) return null;
  return (
    <nav
      aria-label="Memo sections"
      className="sticky top-20 max-h-[calc(100vh-6rem)] overflow-y-auto print:hidden"
    >
      <ul className="space-y-0.5 border-l">
        {entries.map((entry) => (
          <li key={entry.id}>
            <a
              href={`#${entry.id}`}
              onClick={(event) => {
                event.preventDefault();
                const element = document.getElementById(entry.id);
                scrollToElement(element);
                // Move keyboard focus along with the scroll position.
                element?.focus({ preventScroll: true });
              }}
              className="-ml-px block border-l border-transparent py-1 pl-3 text-sm text-muted-foreground transition-colors hover:border-primary hover:text-foreground"
            >
              {entry.label}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/**
 * The memo page grid: the reading column plus, on wide screens, a side rail
 * for the table of contents. The running state uses the same grid so the
 * column does not change width when the memo lands.
 */
export function MemoLayout({
  children,
  aside,
}: {
  children: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_12rem]">
      <div className="min-w-0 space-y-6">{children}</div>
      <aside className="hidden xl:block">{aside}</aside>
    </div>
  );
}

/**
 * The research memo in the order a lawyer reads it: the bottom line (short
 * answer, chances, next step), scenarios, facts to establish, the
 * calculation, the analysis by issue, arguments, procedure, court
 * preparation, the draft outline, legal bases and case law by level, risks
 * and gaps, verification and — collapsed — the search trace. Every section
 * after the hero is optional. Headings follow the memo language.
 */
export function MemoView({
  memo,
  children,
}: {
  memo: ResearchMemo;
  /** Rendered at the end of the reading column (e.g. the follow-up box). */
  children?: ReactNode;
}) {
  const labels = memoLabels(memo.language);
  const memoRef = useRef<HTMLDivElement>(null);
  const [toc, setToc] = useState<TocEntry[]>([]);

  useLayoutEffect(() => {
    const sections = memoRef.current?.querySelectorAll<HTMLElement>(
      ":scope > section[id][aria-labelledby]",
    );
    setToc(
      Array.from(sections ?? []).map((section) => ({
        id: section.id,
        label:
          document
            .getElementById(section.getAttribute("aria-labelledby") ?? "")
            ?.textContent?.trim() ?? section.id,
      })),
    );
  }, [memo]);

  return (
    <MemoCitationsProvider memo={memo}>
      <MemoLayout aside={<MemoToc entries={toc} />}>
        <div ref={memoRef} lang={memo.language} className="space-y-6">
          {/* The order a lawyer reads on a Monday morning (legal-research.md). */}
          <MemoHero memo={memo} labels={labels} />
          <ScenariosSection memo={memo} labels={labels} />
          <FactsSection memo={memo} labels={labels} />
          <CalculationSection memo={memo} labels={labels} />
          <IssuesSection memo={memo} labels={labels} />
          <ArgumentsSection memo={memo} labels={labels} />
          <ProcedureSection memo={memo} labels={labels} />
          <CourtPreparationSection memo={memo} labels={labels} />
          <DraftSection memo={memo} labels={labels} />
          <LegalBasesSection memo={memo} labels={labels} />
          <CaseLawSection memo={memo} labels={labels} />
          <RisksAndGapsSection memo={memo} labels={labels} />
          <VerificationPanel memo={memo} labels={labels} />
          <SearchTraceSection trace={memo.search_trace} labels={labels} />
          {memo.disclaimer && (
            <Markdown
              source={memo.disclaimer}
              className="border-t pt-4 text-xs leading-relaxed text-muted-foreground"
            />
          )}
        </div>
        {children}
      </MemoLayout>
    </MemoCitationsProvider>
  );
}
