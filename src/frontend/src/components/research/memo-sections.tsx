import {
  AlertTriangle,
  Banknote,
  CalendarClock,
  ClipboardCheck,
  FileQuestion,
  ListOrdered,
  Scale,
  ScrollText,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { useId, useState } from "react";

import type { IssueConfidence, MemoIssue, ResearchMemo } from "@/api/research";
import { CitationList } from "@/components/research/citation-chip";
import { Markdown } from "@/components/research/markdown";
import { FieldLabel, MemoSection } from "@/components/research/memo-section";
import { Badge } from "@/components/ui/badge";
import type { MemoLabels } from "@/lib/research-labels";
import { extractCitations, markdownToText } from "@/lib/markdown";
import { cn } from "@/lib/utils";

type SectionProps = { memo: ResearchMemo; labels: MemoLabels };

export function FactsSection({ memo, labels }: SectionProps) {
  const { summary, assumptions, missing_facts } = memo.facts;
  if (!summary && assumptions.length === 0 && missing_facts.length === 0) {
    return null;
  }
  return (
    <MemoSection id="memo-facts" title={labels.facts} icon={ScrollText}>
      <div className="space-y-4 text-sm">
        {summary && (
          <Markdown source={summary} className="text-foreground/90" />
        )}
        {(assumptions.length > 0 || missing_facts.length > 0) && (
          <div className="grid gap-4 md:grid-cols-2">
            {assumptions.length > 0 && (
              <div className="space-y-1.5">
                <FieldLabel>{labels.assumptions}</FieldLabel>
                <MarkdownList items={assumptions} />
              </div>
            )}
            {missing_facts.length > 0 && (
              <div className="space-y-1.5 rounded-lg border border-warning/40 bg-warning/5 p-3">
                <FieldLabel className="flex items-center gap-1 text-warning">
                  <FileQuestion className="size-3.5" aria-hidden />
                  {labels.missingFacts}
                </FieldLabel>
                <MarkdownList items={missing_facts} />
              </div>
            )}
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
  index,
  labels,
}: {
  issue: MemoIssue;
  index: number;
  labels: MemoLabels;
}) {
  return (
    <article className="space-y-3 rounded-lg border p-4 print:break-inside-avoid">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="flex items-start gap-2 text-sm font-semibold text-foreground">
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold tabular-nums text-primary">
            {index + 1}
          </span>
          <span className="pt-0.5">{issue.question}</span>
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
        <div className="space-y-1">
          <FieldLabel>{labels.analysis}</FieldLabel>
          <Markdown
            source={issue.analysis}
            className="text-sm text-foreground/90"
          />
        </div>
      )}
      {issue.conclusion && (
        <div className="rounded-md border-l-2 border-primary bg-muted/40 p-3">
          <FieldLabel>{labels.conclusion}</FieldLabel>
          <Markdown
            source={issue.conclusion}
            className="mt-1 text-sm font-medium text-foreground"
          />
        </div>
      )}
      {issue.citations.length > 0 && (
        <div className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
          <span>
            {labels.sources}
            {labels.colon.trimEnd()}
          </span>
          <CitationList ids={issue.citations} />
        </div>
      )}
    </article>
  );
}

export function IssuesSection({ memo, labels }: SectionProps) {
  if (memo.issues.length === 0) return null;
  return (
    <MemoSection
      id="memo-issues"
      title={labels.issues}
      icon={Scale}
      count={memo.issues.length}
    >
      <div className="space-y-3">
        {memo.issues.map((issue, index) => (
          <IssueCard
            key={issue.id || index}
            issue={issue}
            index={index}
            labels={labels}
          />
        ))}
      </div>
    </MemoSection>
  );
}

export function AmountsSection({ memo, labels }: SectionProps) {
  const { summary, items } = memo.amounts;
  if (!summary && items.length === 0) return null;
  return (
    <MemoSection id="memo-amounts" title={labels.amounts} icon={Banknote}>
      <div className="space-y-4">
        {summary && (
          <Markdown source={summary} className="text-sm text-foreground/90" />
        )}
        {items.length > 0 && (
          <div className="overflow-x-auto rounded-md border">
            <table className="w-full text-sm">
              <tbody>
                {items.map((item, index) => (
                  <tr key={index} className="border-b last:border-0">
                    <th
                      scope="row"
                      className="px-3 py-2 text-left align-top font-medium text-foreground"
                    >
                      {item.label}
                    </th>
                    <td className="px-3 py-2 align-top font-semibold tabular-nums text-foreground">
                      {item.value}
                    </td>
                    <td className="px-3 py-2 text-right align-top">
                      <CitationList
                        ids={item.citations}
                        className="justify-end"
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </MemoSection>
  );
}

export function ArgumentsSection({ memo, labels }: SectionProps) {
  const { for: pro, against } = memo.arguments;
  if (pro.length === 0 && against.length === 0) return null;
  const columns = [
    {
      key: "for",
      title: labels.argumentsFor,
      items: pro,
      icon: ThumbsUp,
      tone: "text-success",
    },
    {
      key: "against",
      title: labels.argumentsAgainst,
      items: against,
      icon: ThumbsDown,
      tone: "text-destructive",
    },
  ];
  return (
    <MemoSection id="memo-arguments" title={labels.arguments} icon={Scale}>
      <div className="grid gap-4 md:grid-cols-2">
        {columns.map((column) => (
          <div key={column.key} className="space-y-2">
            <h3
              className={cn(
                "flex items-center gap-1.5 text-sm font-semibold",
                column.tone,
              )}
            >
              <column.icon className="size-4" aria-hidden />
              {column.title}
            </h3>
            {column.items.length === 0 ? (
              <p className="text-sm text-muted-foreground">—</p>
            ) : (
              <ul className="space-y-2">
                {column.items.map((argument, index) => (
                  <li
                    key={index}
                    className="rounded-md border bg-muted/20 p-3 text-sm text-foreground/90"
                  >
                    <Markdown source={argument.text} />
                    {argument.citations.length > 0 && (
                      <CitationList
                        ids={argument.citations}
                        className="mt-1.5"
                      />
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>
    </MemoSection>
  );
}

export function ProcedureSection({ memo, labels }: SectionProps) {
  if (memo.procedure.length === 0) return null;
  return (
    <MemoSection
      id="memo-procedure"
      title={labels.procedure}
      icon={ListOrdered}
    >
      <ol className="space-y-4">
        {memo.procedure.map((step, index) => (
          <li key={index} className="flex gap-3">
            <span
              className="flex size-6 shrink-0 items-center justify-center rounded-full border bg-background text-xs font-semibold tabular-nums text-foreground"
              aria-hidden
            >
              {index + 1}
            </span>
            <div className="min-w-0 flex-1 space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold text-foreground">
                  {step.step}
                </h3>
                {step.deadline && (
                  <Badge variant="warning" className="font-medium">
                    <CalendarClock className="size-3" aria-hidden />
                    {labels.deadline}
                    {labels.colon}
                    {step.deadline}
                  </Badge>
                )}
                <CitationList ids={step.citations} />
              </div>
              {step.details && (
                <Markdown
                  source={step.details}
                  className="text-sm text-foreground/90"
                />
              )}
            </div>
          </li>
        ))}
      </ol>
    </MemoSection>
  );
}

function Checklist({ items, label }: { items: string[]; label: string }) {
  const [checked, setChecked] = useState<Set<number>>(() => new Set());
  const baseId = useId();
  const done = checked.size;
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <FieldLabel>{label}</FieldLabel>
        <span
          className="text-xs tabular-nums text-muted-foreground"
          aria-live="polite"
        >
          {done}/{items.length}
        </span>
      </div>
      <ul className="space-y-1.5">
        {items.map((item, index) => {
          const id = `${baseId}-${index}`;
          const isChecked = checked.has(index);
          // A label may only hold text: citation chips (buttons) and links
          // go next to it, so the checkbox's name is the item itself.
          const { text, ids } = extractCitations(item);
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
              <span className="text-sm text-foreground/90">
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

function MarkdownList({
  items,
  ordered = false,
}: {
  items: string[];
  ordered?: boolean;
}) {
  const Tag = ordered ? "ol" : "ul";
  return (
    <Tag
      className={cn(
        "space-y-1 pl-5 text-sm text-foreground/90 marker:text-muted-foreground",
        ordered ? "list-decimal" : "list-disc",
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

export function CourtPreparationSection({ memo, labels }: SectionProps) {
  const prep = memo.court_preparation;
  if (
    prep.checklist.length +
      prep.evidence.length +
      prep.client_questions.length +
      prep.pleading_outline.length ===
    0
  ) {
    return null;
  }
  return (
    <MemoSection
      id="memo-preparation"
      title={labels.courtPreparation}
      icon={ClipboardCheck}
    >
      <div className="grid gap-5 md:grid-cols-2">
        {prep.checklist.length > 0 && (
          <Checklist items={prep.checklist} label={labels.checklist} />
        )}
        {prep.evidence.length > 0 && (
          <div className="space-y-2">
            <FieldLabel>{labels.evidence}</FieldLabel>
            <MarkdownList items={prep.evidence} />
          </div>
        )}
        {prep.client_questions.length > 0 && (
          <div className="space-y-2">
            <FieldLabel>{labels.clientQuestions}</FieldLabel>
            <MarkdownList items={prep.client_questions} />
          </div>
        )}
        {prep.pleading_outline.length > 0 && (
          <div className="space-y-2">
            <FieldLabel>{labels.pleadingOutline}</FieldLabel>
            <MarkdownList items={prep.pleading_outline} ordered />
          </div>
        )}
      </div>
    </MemoSection>
  );
}

export function RisksSection({ memo, labels }: SectionProps) {
  if (memo.risks.length === 0) return null;
  return (
    <MemoSection
      id="memo-risks"
      title={labels.risks}
      icon={AlertTriangle}
      count={memo.risks.length}
    >
      <ul className="space-y-2">
        {memo.risks.map((risk, index) => (
          <li key={index} className="flex gap-2.5 text-sm text-foreground/90">
            <AlertTriangle
              className="mt-0.5 size-4 shrink-0 text-warning"
              aria-hidden
            />
            <Markdown source={risk} className="min-w-0 flex-1" />
          </li>
        ))}
      </ul>
    </MemoSection>
  );
}
