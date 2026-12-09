import {
  AlertTriangle,
  CalendarClock,
  ClipboardCheck,
  FileQuestion,
  Scale,
  SearchX,
} from "lucide-react";
import { useId, useState } from "react";

import type { IssueConfidence, MemoIssue, ResearchMemo } from "@/api/research";
import { CitationList } from "@/components/research/citation-chip";
import { InlineStatute } from "@/components/research/legal-bases";
import { Markdown } from "@/components/research/markdown";
import { CellText } from "@/components/research/memo-hero";
import { FieldLabel, MemoSection } from "@/components/research/memo-section";
import { MemoTable } from "@/components/research/memo-table";
import { Badge } from "@/components/ui/badge";
import { useMemoCitations } from "@/hooks/use-memo-citations";
import { extractCitations, markdownToText } from "@/lib/markdown";
import type { MemoLabels } from "@/lib/research-labels";
import {
  clientSection,
  evidenceSection,
  extraCitations,
  issueStatutes,
  limitsSection,
  risksSection,
  stripNumbering,
} from "@/lib/research-memo";
import { cn } from "@/lib/utils";

type SectionProps = { memo: ResearchMemo; labels: MemoLabels };

export function MarkdownList({
  items,
  ordered = false,
  className,
}: {
  items: string[];
  ordered?: boolean;
  className?: string;
}) {
  const Tag = ordered ? "ol" : "ul";
  return (
    <Tag
      className={cn(
        "space-y-1.5 pl-5 text-sm leading-relaxed text-foreground/90 marker:text-muted-foreground",
        ordered ? "list-decimal" : "list-disc",
        className,
      )}
    >
      {items.map((item, index) => (
        <li key={index} className="pl-1">
          <Markdown source={item} inline />
        </li>
      ))}
    </Tag>
  );
}

/**
 * 8. « À demander au client »: the facts to establish and the questions for
 * the client, once each; the assumptions in one line; the facts summary only
 * when it adds to the question.
 */
export function ClientSection({
  memo,
  labels,
  question,
}: SectionProps & { question: string }) {
  const { questions, assumptions, factsSummary } = clientSection(
    memo,
    question,
  );
  return (
    <MemoSection
      id="memo-client"
      title={labels.sections.client}
      icon={FileQuestion}
    >
      <div className="space-y-3 text-sm">
        {questions.length > 0 && <MarkdownList items={questions} />}
        {assumptions.length > 0 && (
          <p className="text-foreground/90">
            <span className="font-medium text-foreground">
              {labels.assumptions}
              {labels.colon}
            </span>
            {assumptions.map((assumption, index) => (
              <span key={index}>
                {index > 0 && " ; "}
                <Markdown source={assumption} inline />
              </span>
            ))}
          </p>
        )}
        {factsSummary && (
          <div className="space-y-1">
            <FieldLabel>{labels.factsSummary}</FieldLabel>
            <Markdown source={factsSummary} className="text-foreground/90" />
          </div>
        )}
      </div>
    </MemoSection>
  );
}

const CONFIDENCE_VARIANT: Record<
  IssueConfidence,
  "success" | "warning" | "destructive"
> = {
  high: "success",
  medium: "warning",
  low: "destructive",
};

function IssueCard({
  issue,
  number,
  labels,
  statutes,
}: {
  issue: MemoIssue;
  number: number;
  labels: MemoLabels;
  statutes: ResearchMemo["legal_bases"];
}) {
  const extra = extraCitations(
    issue.citations,
    issue.analysis,
    issue.conclusion,
  );
  return (
    <article className="space-y-3 border-t pt-4 first:border-t-0 first:pt-0 print:break-inside-avoid-page">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="flex items-start gap-2 text-sm font-semibold text-foreground">
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold tabular-nums text-primary-text">
            {number}
          </span>
          <span className="pt-0.5">
            <Markdown source={stripNumbering(issue.question)} inline />
          </span>
        </h3>
        <Badge
          variant={CONFIDENCE_VARIANT[issue.confidence]}
          className="shrink-0"
        >
          {labels.confidence}
          {labels.colon}
          {labels.confidenceLevels[issue.confidence]}
        </Badge>
      </div>
      {issue.analysis && (
        <Markdown
          source={issue.analysis}
          className="text-sm text-foreground/90"
        />
      )}
      {statutes.map((basis) => (
        <InlineStatute key={basis.id} basis={basis} labels={labels} />
      ))}
      {issue.conclusion && (
        <div className="rounded-md border-l-2 border-primary bg-muted/40 p-3">
          <FieldLabel>{labels.conclusion}</FieldLabel>
          <Markdown
            source={issue.conclusion}
            className="mt-1 text-sm font-medium text-foreground"
          />
        </div>
      )}
      {extra.length > 0 && (
        <div className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
          <span>
            {labels.sources}
            {labels.colon.trimEnd()}
          </span>
          <CitationList ids={extra} />
        </div>
      )}
    </article>
  );
}

/**
 * 10. « Analyse »: one part per issue — the reasoning with its citations,
 * the cited statute paragraph (collapsed), the conclusion and the
 * confidence — then the arguments for the client.
 */
export function AnalysisSection({ memo, labels }: SectionProps) {
  const statutes = issueStatutes(memo);
  return (
    <MemoSection
      id="memo-analysis"
      title={labels.sections.analysis}
      icon={Scale}
      count={memo.issues.length || undefined}
    >
      <div className="space-y-5">
        {memo.issues.map((issue, index) => (
          <IssueCard
            key={issue.id || index}
            issue={issue}
            number={index + 1}
            labels={labels}
            statutes={statutes.get(issue) ?? []}
          />
        ))}
        {memo.arguments.for.length > 0 && (
          <div className="space-y-1.5 border-t pt-4">
            <FieldLabel>{labels.argumentsFor}</FieldLabel>
            <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-foreground/90 marker:text-muted-foreground">
              {memo.arguments.for.map((argument, index) => (
                <li key={index} className="pl-1">
                  <CellText
                    text={argument.text}
                    citations={argument.citations}
                  />
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </MemoSection>
  );
}

/** 11. « Risques et arguments adverses ». */
export function RisksSection({ memo, labels }: SectionProps) {
  const risks = risksSection(memo);
  return (
    <MemoSection
      id="memo-risks"
      title={labels.sections.risks}
      icon={AlertTriangle}
    >
      <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-foreground/90 marker:text-muted-foreground">
        {risks.map((risk, index) => (
          <li key={index} className="pl-1">
            <CellText text={risk.text} citations={risk.citations} />
          </li>
        ))}
      </ul>
    </MemoSection>
  );
}

/** 12. « Procédure et délais »: the steps as a calendar table. */
export function ProcedureSection({ memo, labels }: SectionProps) {
  return (
    <MemoSection
      id="memo-procedure"
      title={labels.sections.procedure}
      icon={CalendarClock}
    >
      <MemoTable
        caption={labels.sections.procedure}
        labels={labels}
        rows={memo.procedure}
        rowKey={(_row, index) => String(index)}
        columns={[
          {
            key: "step",
            header: labels.columnStep,
            cell: (row) => (
              <div className="space-y-1">
                <p className="font-medium text-foreground">
                  <Markdown source={stripNumbering(row.step)} inline />
                </p>
                {row.details && (
                  <Markdown
                    source={row.details}
                    className="text-xs text-muted-foreground"
                  />
                )}
              </div>
            ),
            className: "sm:w-[40%]",
          },
          {
            key: "deadline",
            header: labels.columnDeadline,
            cell: (row) => <Markdown source={row.deadline} inline />,
            has: (row) => Boolean(row.deadline),
          },
          {
            key: "trigger",
            header: labels.columnTrigger,
            cell: (row) => <Markdown source={row.trigger} inline />,
            has: (row) => Boolean(row.trigger),
          },
          {
            key: "authority",
            header: labels.columnAuthority,
            cell: (row) => <Markdown source={row.authority} inline />,
            has: (row) => Boolean(row.authority),
          },
          {
            key: "basis",
            header: labels.columnBasis,
            cell: (row) => (
              <CitationList
                ids={extraCitations(
                  row.citations,
                  row.step,
                  row.details,
                  row.deadline,
                  row.trigger,
                  row.authority,
                )}
              />
            ),
            has: (row) =>
              extraCitations(
                row.citations,
                row.step,
                row.details,
                row.deadline,
                row.trigger,
                row.authority,
              ).length > 0,
          },
        ]}
      />
    </MemoSection>
  );
}

/** A checklist the lawyer can tick while preparing (not saved). */
function Checklist({ items, label }: { items: string[]; label: string }) {
  const { clean } = useMemoCitations();
  const [checked, setChecked] = useState<Set<number>>(() => new Set());
  const baseId = useId();
  return (
    <div className="space-y-2">
      <p
        className="text-right text-xs tabular-nums text-muted-foreground print:hidden"
        aria-live="polite"
        aria-label={label}
      >
        {checked.size}/{items.length}
      </p>
      <ul className="space-y-1.5">
        {items.map((item, index) => {
          const id = `${baseId}-${index}`;
          const isChecked = checked.has(index);
          // A label may only hold text: citation chips (buttons) and links
          // go next to it, so the checkbox's name is the item itself.
          const { text, ids } = extractCitations(clean(item));
          return (
            <li key={index} className="flex items-start gap-2.5">
              <input
                id={id}
                type="checkbox"
                checked={isChecked}
                onChange={() =>
                  setChecked((previous) => {
                    const next = new Set(previous);
                    if (next.has(index)) next.delete(index);
                    else next.add(index);
                    return next;
                  })
                }
                className="mt-0.5 size-4 shrink-0 cursor-pointer rounded border-input accent-primary"
              />
              <span className="text-sm leading-relaxed text-foreground/90">
                <label
                  htmlFor={id}
                  className={cn(
                    "cursor-pointer",
                    isChecked && "text-muted-foreground line-through",
                  )}
                >
                  {markdownToText(text)}
                </label>
                <CitationList ids={ids} className="ml-0.5" />
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** 13. « Pièces à réunir »: the evidence and the checklist, one list to tick. */
export function EvidenceSection({ memo, labels }: SectionProps) {
  return (
    <MemoSection
      id="memo-evidence"
      title={labels.sections.evidence}
      icon={ClipboardCheck}
    >
      <Checklist
        items={evidenceSection(memo)}
        label={labels.sections.evidence}
      />
    </MemoSection>
  );
}

/** 14. « Limites de la recherche ». */
export function LimitsSection({ memo, labels }: SectionProps) {
  return (
    <MemoSection id="memo-limits" title={labels.sections.limits} icon={SearchX}>
      <MarkdownList items={limitsSection(memo)} />
    </MemoSection>
  );
}
