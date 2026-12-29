import { ListTree } from "lucide-react";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

import type { ResearchMemo } from "@/api/research";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ConclusionsSection } from "@/components/research/assessment";
import {
  AmountsAnnex,
  AmountsSection,
} from "@/components/research/calculation";
import { CaseLawAnnex } from "@/components/research/case-law";
import { StatutesAnnex } from "@/components/research/legal-bases";
import { Markdown } from "@/components/research/markdown";
import { EssentialsSection } from "@/components/research/memo-hero";
import {
  AnalysisSection,
  LimitsSection,
  ProcedureSection,
  RisksSection,
  ToCompleteSection,
} from "@/components/research/memo-sections";
import { MethodAnnex } from "@/components/research/verification-panel";
import { MemoCitationsProvider } from "@/hooks/use-memo-citations";
import { memoLabels, type MemoLabels } from "@/lib/research-labels";
import {
  annexTitle,
  presentAnnexes,
  presentSections,
} from "@/lib/research-memo";
import { focusSection } from "@/lib/scroll";

interface TocEntry {
  id: string;
  label: string;
}

/**
 * Table of contents built from the sections actually rendered (each one is a
 * `section[id]` labelled by its heading), so it can never list an empty one.
 */
function MemoToc({ entries, label }: { entries: TocEntry[]; label: string }) {
  if (entries.length === 0) return null;
  return (
    <nav
      aria-label={label}
      className="sticky top-20 max-h-[calc(100vh-6rem)] overflow-y-auto print:hidden"
    >
      <ul className="space-y-0.5 border-l">
        {entries.map((entry) => (
          <li key={entry.id}>
            <a
              href={`#${entry.id}`}
              onClick={(event) => {
                event.preventDefault();
                focusSection(entry.id);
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
 * The table of contents below the wide screens, where the side rail is
 * hidden: a « Sommaire » menu that stays at hand while reading.
 */
function MemoTocMenu({
  entries,
  label,
}: {
  entries: TocEntry[];
  label: string;
}) {
  if (entries.length === 0) return null;
  return (
    <div className="sticky top-[7.25rem] z-10 -mb-4 flex justify-end xl:hidden print:hidden">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" className="bg-card/90 backdrop-blur">
            <ListTree aria-hidden /> {label}
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align="end"
          className="max-h-[60vh] w-72 overflow-y-auto"
        >
          {entries.map((entry) => (
            <DropdownMenuItem
              key={entry.id}
              className="cursor-pointer"
              onSelect={() => focusSection(entry.id)}
            >
              {entry.label}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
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
      {/* A reading measure: lines of a long memo stay easy to follow. */}
      <div className="min-w-0 max-w-[54rem] space-y-6">{children}</div>
      {/* Not an <aside>: the table of contents in it is a named landmark. */}
      <div className="hidden xl:block">{aside}</div>
    </div>
  );
}

type SectionKey = ReturnType<typeof presentSections>[number];
type AnnexKey = ReturnType<typeof presentAnnexes>[number]["key"];

function BodySection({
  name,
  memo,
  labels,
  question,
}: {
  name: SectionKey;
  memo: ResearchMemo;
  labels: MemoLabels;
  question: string;
}) {
  switch (name) {
    case "essentials":
      return <EssentialsSection memo={memo} labels={labels} />;
    case "analysis":
      return (
        <AnalysisSection memo={memo} labels={labels} />
      );
    case "amounts":
      return <AmountsSection memo={memo} labels={labels} />;
    case "risks":
      return <RisksSection memo={memo} labels={labels} />;
    case "procedure":
      return <ProcedureSection memo={memo} labels={labels} />;
    case "toComplete":
      return (
        <ToCompleteSection memo={memo} labels={labels} question={question} />
      );
    case "limits":
      return <LimitsSection memo={memo} labels={labels} />;
    case "conclusions":
      return <ConclusionsSection memo={memo} labels={labels} />;
  }
}

function AnnexSection({
  name,
  title,
  memo,
  labels,
}: {
  name: AnnexKey;
  title: string;
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  switch (name) {
    case "caseLaw":
      return <CaseLawAnnex memo={memo} labels={labels} title={title} />;
    case "statutes":
      return <StatutesAnnex memo={memo} labels={labels} title={title} />;
    case "amounts":
      return <AmountsAnnex memo={memo} labels={labels} title={title} />;
    case "method":
      return <MethodAnnex memo={memo} labels={labels} title={title} />;
  }
}

/**
 * The research memo in the order of the note (docs/legal-research.md, « The
 * note and the full dossier »): page 1 « L'essentiel », the body sections
 * that have content, then the appendices A–D, the follow-up questions and
 * the disclaimer. It shows everything: what the note leaves out is
 * collapsed, and printed. Every heading is in the memo's language.
 */
export function MemoView({
  memo,
  question,
  children,
}: {
  memo: ResearchMemo;
  /** The lawyer's question: the client section omits facts it states. */
  question: string;
  /** Rendered after the appendices (e.g. feedback and the follow-up box). */
  children?: ReactNode;
}) {
  const labels = memoLabels(memo.language);
  const memoRef = useRef<HTMLDivElement>(null);
  const [toc, setToc] = useState<TocEntry[]>([]);
  const sections = presentSections(memo, question);
  const annexes = presentAnnexes(memo);

  useLayoutEffect(() => {
    const elements = memoRef.current?.querySelectorAll<HTMLElement>(
      ":scope > section[id][aria-labelledby]",
    );
    setToc(
      Array.from(elements ?? []).map((section) => ({
        id: section.id,
        label:
          document
            .getElementById(section.getAttribute("aria-labelledby") ?? "")
            ?.textContent?.trim() ?? section.id,
      })),
    );
  }, [memo, question]);

  return (
    <MemoCitationsProvider memo={memo}>
      <MemoLayout aside={<MemoToc entries={toc} label={labels.contents} />}>
        <MemoTocMenu entries={toc} label={labels.contents} />
        <div ref={memoRef} lang={memo.language} className="space-y-6">
          {sections.map((name) => (
            <BodySection
              key={name}
              name={name}
              memo={memo}
              labels={labels}
              question={question}
            />
          ))}
          {annexes.length > 0 && (
            <h2 className="border-t pt-6 font-serif text-xl font-semibold tracking-tight text-foreground print:break-before-page print:border-0 print:pt-0">
              {labels.sections.annex}
            </h2>
          )}
          {annexes.map(({ key, letter }) => (
            <AnnexSection
              key={key}
              name={key}
              title={annexTitle(key, letter, memo, labels)}
              memo={memo}
              labels={labels}
            />
          ))}
          {memo.follow_up_questions.length > 0 && (
            // On screen the follow-up box offers them; on paper, a list.
            <div style={{ display: "none" }} className="space-y-2 print:block!">
              <h2 className="text-base font-semibold">
                {labels.sections.followUp}
              </h2>
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {memo.follow_up_questions.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
        {children}
        <div lang={memo.language}>
          <Markdown
            source={memo.disclaimer || labels.disclaimer}
            className="border-t pt-4 text-xs leading-relaxed text-muted-foreground"
          />
        </div>
      </MemoLayout>
    </MemoCitationsProvider>
  );
}
