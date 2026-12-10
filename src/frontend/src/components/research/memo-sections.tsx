import {
  AlertTriangle,
  CalendarClock,
  FileQuestion,
  Scale,
  SearchX,
} from "lucide-react";
import { useId, useState } from "react";

import type {
  IssueConfidence,
  MemoArgument,
  MemoIssue,
  MemoLegalBasis,
  ResearchMemo,
} from "@/api/research";
import { CitationList } from "@/components/research/citation-chip";
import { Markdown } from "@/components/research/markdown";
import { CellText, Deadline } from "@/components/research/memo-hero";
import {
  Disclosure,
  FieldLabel,
  MemoSection,
  SectionPointer,
} from "@/components/research/memo-section";
import { MemoTable, type MemoColumn } from "@/components/research/memo-table";
import { Badge } from "@/components/ui/badge";
import { useMemoCitations } from "@/hooks/use-memo-citations";
import { extractCitations, markdownToText } from "@/lib/markdown";
import type { MemoLabels } from "@/lib/research-labels";
import {
  essentialTodo,
  extraCitations,
  isProcedureIssue,
  issueArguments,
  issueProvisions,
  limitsSection,
  presentSections,
  stripNumbering,
  toCompleteSection,
  type IssueArguments,
  type TodoRow,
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

const CONFIDENCE_VARIANT: Record<
  IssueConfidence,
  "success" | "warning" | "destructive"
> = {
  high: "success",
  medium: "warning",
  low: "destructive",
};

/** « Pour » or « Contre » under an issue: the arguments (and risks) it shares sources with. */
function IssueArgumentList({
  label,
  items,
}: {
  label: string;
  items: MemoArgument[];
}) {
  if (items.length === 0) return null;
  return (
    <div className="space-y-1">
      <FieldLabel>{label}</FieldLabel>
      <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-foreground/90 marker:text-muted-foreground">
        {items.map((item, index) => (
          <li key={index} className="pl-1">
            <CellText text={item.text} citations={item.citations} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function IssueCard({
  issue,
  number,
  labels,
  provisions,
  args,
  procedure,
  procedureSection,
}: {
  issue: MemoIssue;
  number: number;
  labels: MemoLabels;
  /** The statutes it cites: markers, their text in appendix B. */
  provisions: MemoLegalBasis[];
  args: IssueArguments;
  /** It restates the procedure: its analysis collapses under the conclusion. */
  procedure: boolean;
  /** « Procédure et délais » is on the page, to point to. */
  procedureSection: boolean;
}) {
  const provisionIds = provisions.map((basis) => basis.id);
  const extra = extraCitations(
    issue.citations,
    issue.analysis,
    issue.conclusion,
  ).filter((id) => !provisionIds.includes(id));
  const analysis = issue.analysis && (
    <Markdown source={issue.analysis} className="text-sm text-foreground/90" />
  );
  const cited = provisions.length > 0 && (
    <p className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
      <span>
        {labels.citedProvisions}
        {labels.colon.trimEnd()}
      </span>
      <CitationList ids={provisionIds} />
    </p>
  );
  const conclusion = issue.conclusion && (
    <div className="rounded-md border-l-2 border-primary bg-muted/40 p-3">
      <FieldLabel>{labels.conclusion}</FieldLabel>
      <Markdown
        source={issue.conclusion}
        className="mt-1 text-sm font-medium text-foreground"
      />
    </div>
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
      {procedure ? (
        <>
          {conclusion}
          {procedureSection && (
            <SectionPointer
              template={labels.procedureInSection}
              section={labels.sections.procedure}
              target="memo-procedure"
            />
          )}
          {(analysis || cited) && (
            <Disclosure label={labels.sections.analysis}>
              <div className="mt-2 space-y-3">
                {analysis}
                {cited}
              </div>
            </Disclosure>
          )}
        </>
      ) : (
        <>
          {analysis}
          {cited}
          {conclusion}
        </>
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
      <IssueArgumentList label={labels.issueFor} items={args.for} />
      <IssueArgumentList label={labels.issueAgainst} items={args.against} />
    </article>
  );
}

/**
 * « Analyse »: one part per issue — the reasoning, the provisions it cites
 * (markers whose preview shows the article), the conclusion and the
 * confidence, then « Pour » and « Contre »: the arguments and risks that
 * share its sources. An issue that restates the procedure shows its
 * conclusion first, its analysis collapsed. Then the arguments for the
 * client that go under no issue.
 */
export function AnalysisSection({
  memo,
  labels,
  question,
}: SectionProps & { question: string }) {
  const args = issueArguments(memo);
  const procedureSection = presentSections(memo, question).includes(
    "procedure",
  );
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
            provisions={issueProvisions(memo, issue)}
            args={args.issues[index]}
            procedure={isProcedureIssue(memo, issue)}
            procedureSection={procedureSection}
          />
        ))}
        {args.for.length > 0 && (
          <div className="space-y-1.5 border-t pt-4">
            <FieldLabel>{labels.argumentsFor}</FieldLabel>
            <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-foreground/90 marker:text-muted-foreground">
              {args.for.map((argument, index) => (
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

/** « Risques et arguments adverses »: the risks and arguments under no issue. */
export function RisksSection({ memo, labels }: SectionProps) {
  const risks = issueArguments(memo).risks;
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

/**
 * « Procédure et délais »: the one table of time limits — each step with
 * its short deadline in bold and the deadline in full — then « Autres
 * actions », the next steps page 1 leaves out.
 */
export function ProcedureSection({ memo, labels }: SectionProps) {
  const { otherActions } = essentialTodo(memo);
  return (
    <MemoSection
      id="memo-procedure"
      title={labels.sections.procedure}
      icon={CalendarClock}
    >
      <div className="space-y-4">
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
              cell: (row) => <Deadline step={row} full labels={labels} />,
              has: (row) => Boolean(row.deadline || row.deadline_short),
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
                    row.deadline_short,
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
                  row.deadline_short,
                  row.trigger,
                  row.authority,
                ).length > 0,
            },
          ]}
        />
        {otherActions.length > 0 && (
          <div className="space-y-1.5">
            <h3 className="text-sm font-semibold text-foreground">
              {labels.otherActions}
            </h3>
            <MemoTable
              caption={labels.otherActions}
              labels={labels}
              rows={otherActions}
              rowKey={(_row, index) => String(index)}
              columns={otherActionColumns(labels)}
            />
          </div>
        )}
      </div>
    </MemoSection>
  );
}

/** Citations of a next step that none of its texts marks. */
function actionBasis(row: TodoRow): string[] {
  return extraCitations(
    row.citations,
    row.action,
    row.deadline,
    row.deadline_short,
    row.trigger,
    row.authority,
  );
}

function otherActionColumns(labels: MemoLabels): MemoColumn<TodoRow>[] {
  return [
    {
      key: "action",
      header: labels.columnAction,
      cell: (row) => <Markdown source={row.action} inline />,
      className: "font-medium text-foreground sm:w-[35%]",
    },
    {
      key: "deadline",
      header: labels.columnDeadline,
      cell: (row) => (
        <Deadline
          step={row}
          full
          forfeiture={row.forfeiture}
          labels={labels}
        />
      ),
      has: (row) =>
        Boolean(row.deadline || row.deadline_short) || row.forfeiture,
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
      cell: (row) => <CitationList ids={actionBasis(row)} />,
      has: (row) => actionBasis(row).length > 0,
    },
  ];
}

/** A checklist the lawyer can tick while preparing (not saved). */
function Checklist({ items }: { items: string[] }) {
  const { clean } = useMemoCitations();
  const [checked, setChecked] = useState<Set<number>>(() => new Set());
  const baseId = useId();
  return (
    <div className="space-y-2">
      {/* Each checkbox says its own state: the count is for the eye. */}
      <p
        className="text-right text-xs tabular-nums text-muted-foreground print:hidden"
        aria-hidden="true"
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

/**
 * « À compléter »: what the lawyer must still obtain — by theme when the
 * memo groups it (the theme, its questions, its documents), else the
 * questions for the client and the documents to gather; the documents are a
 * list to tick. Then the assumptions in one line, and the facts summary
 * only when it adds to the question.
 */
export function ToCompleteSection({
  memo,
  labels,
  question,
}: SectionProps & { question: string }) {
  const { entries, assumptions, factsSummary } = toCompleteSection(
    memo,
    question,
  );
  return (
    <MemoSection
      id="memo-to-complete"
      title={labels.sections.toComplete}
      icon={FileQuestion}
    >
      <div className="space-y-4 text-sm">
        {entries.map((entry, index) => (
          <div key={index} className="space-y-2">
            {entry.theme ? (
              <h3 className="text-sm font-semibold text-foreground">
                <Markdown source={entry.theme} inline />
              </h3>
            ) : (
              entry.questions.length > 0 && (
                <FieldLabel>{labels.questionsLabel}</FieldLabel>
              )
            )}
            {entry.questions.length > 0 && (
              <MarkdownList items={entry.questions} />
            )}
            {entry.documents.length > 0 && (
              <div className="space-y-1">
                <FieldLabel>{labels.documentsLabel}</FieldLabel>
                <Checklist items={entry.documents} />
              </div>
            )}
          </div>
        ))}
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

/** « Limites de la recherche ». */
export function LimitsSection({ memo, labels }: SectionProps) {
  return (
    <MemoSection id="memo-limits" title={labels.sections.limits} icon={SearchX}>
      <MarkdownList items={limitsSection(memo)} />
    </MemoSection>
  );
}
