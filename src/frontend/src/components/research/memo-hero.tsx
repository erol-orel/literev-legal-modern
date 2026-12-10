import { Gauge, ShieldQuestion, TriangleAlert } from "lucide-react";

import type {
  AmountCalculation,
  ChancesRating,
  IssueConfidence,
  ResearchMemo,
} from "@/api/research";
import { CitationList } from "@/components/research/citation-chip";
import { Markdown } from "@/components/research/markdown";
import {
  Disclosure,
  FieldLabel,
  MemoSection,
  SectionPointer,
} from "@/components/research/memo-section";
import { MemoTable, type MemoColumn } from "@/components/research/memo-table";
import { VerificationSummary } from "@/components/research/verification-panel";
import type { MemoLabels } from "@/lib/research-labels";
import {
  calculationRange,
  essentialAmount,
  essentialTodo,
  ESSENTIAL_SCENARIOS,
  extraCitations,
  itemSources,
  shortDeadline,
  undeterminedReason,
  type TodoRow,
} from "@/lib/research-memo";
import { cn } from "@/lib/utils";

const CHANCES_LEVEL: Record<ChancesRating, number> = {
  good: 3,
  uncertain: 2,
  poor: 1,
};

/** Markdown in a table cell, with the item's other citations after it. */
export function CellText({
  text,
  citations = [],
}: {
  text: string;
  citations?: string[];
}) {
  return (
    <span className="leading-relaxed">
      <Markdown source={text} inline />
      <CitationList ids={extraCitations(citations, text)} className="ml-1" />
    </span>
  );
}

/**
 * A step's time limit: `deadline_short` in bold, else `deadline`; with
 * `full`, the deadline in full under the short one. The forfeiture flag
 * follows.
 */
export function Deadline({
  step,
  full = false,
  forfeiture = false,
  labels,
}: {
  step: Pick<TodoRow, "deadline" | "deadline_short">;
  full?: boolean;
  forfeiture?: boolean;
  labels: MemoLabels;
}) {
  const short = step.deadline_short;
  const long = full && short && step.deadline !== short ? step.deadline : "";
  return (
    <span className="block space-y-1">
      {short ? (
        <strong className="block font-semibold text-foreground">
          <Markdown source={short} inline />
        </strong>
      ) : (
        step.deadline && (
          <span className="block">
            <Markdown source={step.deadline} inline />
          </span>
        )
      )}
      {long && (
        <span className="block text-xs text-muted-foreground">
          <Markdown source={long} inline />
        </span>
      )}
      {forfeiture && (
        <span className="flex items-start gap-1 text-xs font-semibold text-foreground">
          <TriangleAlert
            className="mt-px size-3.5 shrink-0 text-warning"
            aria-hidden
          />
          {labels.forfeiture}
        </span>
      )}
    </span>
  );
}

/**
 * The chances as an estimate, never a verdict: a neutral three-step gauge
 * (no green/red), the rating in words, its reason and a note that it is an
 * estimate.
 */
function Chances({
  rating,
  reason,
  labels,
}: {
  rating: ChancesRating;
  reason: string;
  labels: MemoLabels;
}) {
  const level = CHANCES_LEVEL[rating];
  return (
    <div className="space-y-1.5 rounded-lg border bg-muted/20 p-3">
      <FieldLabel className="flex items-center gap-1.5">
        <Gauge className="size-3.5" aria-hidden />
        {labels.chances}
      </FieldLabel>
      <p className="flex items-center gap-2 text-sm font-semibold text-foreground">
        <span className="flex gap-0.5" aria-hidden>
          {[1, 2, 3].map((step) => (
            <span
              key={step}
              className={cn(
                "h-2 w-5 rounded-sm border border-foreground/40",
                step <= level ? "bg-foreground/70" : "bg-transparent",
              )}
            />
          ))}
        </span>
        <span>{labels.chancesRatings[rating]}</span>
      </p>
      {reason && (
        <Markdown source={reason} className="text-sm text-foreground/90" />
      )}
      <p className="text-xs italic text-muted-foreground">
        {labels.chancesNote}
      </p>
    </div>
  );
}

/** How far the research can be relied on, and why. */
function Reliability({
  level,
  reason,
  labels,
}: {
  level: IssueConfidence;
  reason: string;
  labels: MemoLabels;
}) {
  return (
    <div className="space-y-1.5 rounded-lg border bg-muted/20 p-3">
      <FieldLabel className="flex items-center gap-1.5">
        <ShieldQuestion className="size-3.5" aria-hidden />
        {labels.reliability}
      </FieldLabel>
      <p className="text-sm font-semibold text-foreground">
        {labels.reliabilityLevels[level]}
      </p>
      {reason && (
        <Markdown source={reason} className="text-sm text-foreground/90" />
      )}
    </div>
  );
}

/** « Montant »: the checked calculation, or why there is no figure. */
function AmountLine({
  calculation,
  labels,
}: {
  calculation: AmountCalculation;
  labels: MemoLabels;
}) {
  const range = calculationRange(calculation, labels);
  // Only an explicitly determined calculation shows a figure; otherwise
  // « Montant non déterminé » and its reason, never its text (which may
  // carry the figure the engine did not confirm).
  const { determined } = calculation;
  const text = determined ? calculation.text : undeterminedReason(calculation);
  return (
    <div className="space-y-1">
      <FieldLabel>{labels.amount}</FieldLabel>
      <p className="text-sm leading-relaxed text-foreground">
        {determined ? (
          range && (
            <strong className="mr-1.5 font-semibold tabular-nums">
              {range}
            </strong>
          )
        ) : (
          <strong className="mr-1.5 font-semibold">
            {labels.amountUndetermined}
            {text ? labels.colon : ""}
          </strong>
        )}
        {text && <Markdown source={text} inline />}
        <CitationList
          ids={extraCitations(
            [...calculation.citations, ...(calculation.rate?.citations ?? [])],
            text,
          )}
          className="ml-1"
        />
      </p>
      {calculation.interest && (
        <p className="text-sm text-foreground/90">
          <span className="font-medium">
            {labels.interest}
            {labels.colon}
          </span>
          <Markdown source={calculation.interest} inline />
        </p>
      )}
    </div>
  );
}

/**
 * What page 1 leaves out of a to-do row (the note has it in « Procédure et
 * délais »): its deadline in full when the short one shows, what starts it
 * and before whom. Collapsed on screen, printed.
 */
function TodoDetails({ row, labels }: { row: TodoRow; labels: MemoLabels }) {
  const details = [
    {
      name: labels.columnDeadline,
      // Shown in the row when there is no short form.
      text:
        row.deadline_short && row.deadline_short !== row.deadline
          ? row.deadline
          : "",
    },
    { name: labels.columnTrigger, text: row.trigger },
    { name: labels.columnAuthority, text: row.authority },
  ].filter((detail) => detail.text);
  if (details.length === 0) return null;
  return (
    <Disclosure
      label={details.map((detail) => detail.name).join(" · ")}
      className="mt-1"
    >
      <dl className="mt-1 space-y-0.5 text-xs font-normal text-foreground/90">
        {details.map((detail) => (
          <div key={detail.name}>
            <dt className="inline font-medium">
              {detail.name}
              {labels.colon}
            </dt>
            <dd className="inline">
              <Markdown source={detail.text} inline />
            </dd>
          </div>
        ))}
      </dl>
    </Disclosure>
  );
}

/** A page-1 row's sources that its action and deadline do not mark. */
function todoBasis(row: TodoRow): string[] {
  return extraCitations(
    itemSources(row.citations, row.deadline, row.trigger, row.authority),
    row.action,
    shortDeadline(row),
  );
}

function todoColumns(labels: MemoLabels): MemoColumn<TodoRow>[] {
  return [
    {
      key: "action",
      header: labels.columnAction,
      cell: (row) => (
        <>
          <Markdown source={row.action} inline />
          <TodoDetails row={row} labels={labels} />
        </>
      ),
      className: "font-medium text-foreground",
    },
    {
      key: "deadline",
      header: labels.columnDeadline,
      cell: (row) => (
        <Deadline step={row} forfeiture={row.forfeiture} labels={labels} />
      ),
      has: (row) => Boolean(shortDeadline(row)) || row.forfeiture,
    },
    {
      key: "basis",
      header: labels.columnBasis,
      cell: (row) => <CitationList ids={todoBasis(row)} />,
      has: (row) => todoBasis(row).length > 0,
    },
  ];
}

/**
 * Page 1, « L'essentiel »: what a lawyer needs to call the client back —
 * the answer (with the scenarios when a decisive fact is open), the amount
 * when it was checked, what to do and by when, the main risk, the chances
 * and how reliable the research is, and one line on what was verified.
 */
export function EssentialsSection({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const assessment = memo.assessment;
  const scenarios = assessment?.scenarios ?? [];
  const amount = essentialAmount(memo);
  const todo = essentialTodo(memo);
  const chances = assessment?.chances ?? null;
  const confidence = assessment?.confidence ?? null;

  return (
    <MemoSection
      id="memo-essentials"
      title={labels.sections.essentials}
      accent
      className="print:break-after-page"
    >
      <div className="space-y-5">
        <div className="space-y-1">
          <FieldLabel>{labels.answer}</FieldLabel>
          {memo.short_answer ? (
            <Markdown
              source={memo.short_answer}
              className="font-serif text-[1.05rem] leading-7 text-foreground"
            />
          ) : (
            <p className="text-sm text-muted-foreground">—</p>
          )}
        </div>

        {scenarios.length > 0 && (
          <div className="space-y-1.5">
            <FieldLabel>{labels.scenarios}</FieldLabel>
            <MemoTable
              caption={labels.scenarios}
              labels={labels}
              rows={scenarios}
              limit={ESSENTIAL_SCENARIOS}
              rowKey={(row, index) => row.id || String(index)}
              columns={[
                {
                  key: "condition",
                  header: labels.columnScenario,
                  cell: (row) => (
                    <span>
                      {row.id && (
                        <span className="mr-1 font-semibold">{row.id}.</span>
                      )}
                      <Markdown source={row.condition} inline />
                    </span>
                  ),
                  className: "sm:w-[30%]",
                },
                {
                  key: "outcome",
                  header: labels.columnResult,
                  cell: (row) => (
                    <CellText text={row.outcome} citations={row.citations} />
                  ),
                },
                {
                  key: "range",
                  header: labels.columnRange,
                  cell: (row) => <Markdown source={row.amount_range} inline />,
                  has: (row) => Boolean(row.amount_range),
                  className: "sm:w-[18%]",
                },
              ]}
            />
          </div>
        )}

        {amount?.kind === "calculation" && (
          <AmountLine calculation={amount.calculation} labels={labels} />
        )}
        {amount?.kind === "items" && (
          <div className="space-y-1">
            <FieldLabel>{labels.amount}</FieldLabel>
            <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed marker:text-muted-foreground">
              {amount.items.map((item, index) => (
                <li key={index} className="pl-1">
                  <span className="font-medium text-foreground">
                    <Markdown source={item.label} inline />
                    {labels.colon}
                  </span>
                  <Markdown source={item.value} inline />
                  {item.basis && (
                    <span className="text-muted-foreground">
                      {" "}
                      (<Markdown source={item.basis} inline />)
                    </span>
                  )}
                  <CitationList
                    ids={extraCitations(item.citations, item.label, item.value)}
                    className="ml-1"
                  />
                </li>
              ))}
            </ul>
          </div>
        )}

        {todo.rows.length > 0 && (
          <div className="space-y-1.5">
            <FieldLabel>{labels.todo}</FieldLabel>
            <MemoTable
              caption={labels.todo}
              labels={labels}
              rows={todo.rows}
              rowKey={(_row, index) => String(index)}
              columns={todoColumns(labels)}
            />
            {todo.pointToProcedure && (
              <SectionPointer
                template={labels.allDeadlinesIn}
                section={labels.sections.procedure}
                target="memo-procedure"
              />
            )}
          </div>
        )}

        {memo.risks[0] && (
          <div className="space-y-1">
            <FieldLabel>{labels.mainRisk}</FieldLabel>
            <Markdown
              source={memo.risks[0]}
              className="text-sm text-foreground/90"
            />
          </div>
        )}

        {(chances || confidence) && (
          <div className="grid gap-3 md:grid-cols-2">
            {chances && (
              <Chances
                rating={chances.rating}
                reason={chances.reason}
                labels={labels}
              />
            )}
            {confidence && (
              <Reliability
                level={confidence.level}
                reason={confidence.reason}
                labels={labels}
              />
            )}
          </div>
        )}

        <VerificationSummary memo={memo} labels={labels} />
      </div>
    </MemoSection>
  );
}
