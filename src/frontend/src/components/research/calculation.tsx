import { Calculator } from "lucide-react";

import type { ResearchMemo } from "@/api/research";
import {
  CitationChip,
  CitationList,
} from "@/components/research/citation-chip";
import { Markdown } from "@/components/research/markdown";
import {
  AnnexBody,
  FieldLabel,
  MemoSection,
} from "@/components/research/memo-section";
import { MemoTable } from "@/components/research/memo-table";
import { useMemoCitations } from "@/hooks/use-memo-citations";
import {
  formatAmount,
  formatMemoNumber,
  formatRange,
  plural,
  type MemoLabels,
} from "@/lib/research-labels";
import {
  amountKindLabel,
  annexAmounts,
  bodyComparables,
  courtWithCanton,
  extraCitations,
  quantumRows,
  type AnnexAmountRow,
  type QuantumRow,
} from "@/lib/research-memo";

/** Rows of the complete amounts table shown before « show all ». */
const ANNEX_AMOUNT_ROWS = 10;

/** A decision reference that jumps to its card (or plain text if unknown). */
function DecisionRef({ id, fallback }: { id: string; fallback: string }) {
  const { index } = useMemoCitations();
  return index.has(id) ? <CitationChip id={id} /> : <span>{fallback}</span>;
}

/**
 * 9. « Chiffrage »: the summary, the calculation table (one row per head
 * of claim, then the other amount items: item, basis, calculation, low,
 * high, sources) and at most five comparables — awarded amounts only; the
 * other amounts are in the appendix.
 */
export function AmountsSection({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const { index } = useMemoCitations();
  const { summary } = memo.amounts;
  const rows = quantumRows(memo, labels);
  const comparables = bodyComparables(memo);
  const cantons = new Map(memo.case_law.map((d) => [d.id, d.canton]));
  const range = (row: QuantumRow) =>
    formatRange(row.low, row.high, row.currency, labels);

  return (
    <MemoSection
      id="memo-amounts"
      title={labels.sections.amounts}
      icon={Calculator}
    >
      <div className="space-y-4 text-sm">
        {summary && (
          <Markdown source={summary} className="text-foreground/90" />
        )}
        <MemoTable
          caption={labels.sections.amounts}
          labels={labels}
          rows={rows}
          rowKey={(_row, position) => String(position)}
          columns={[
            {
              key: "item",
              header: labels.columnItem,
              cell: (row) => <Markdown source={row.label} inline />,
              className: "font-medium text-foreground",
            },
            {
              key: "basis",
              header: labels.columnBasis,
              cell: (row) => <Markdown source={row.basis} inline />,
              has: (row) => Boolean(row.basis),
            },
            {
              key: "calculation",
              header: labels.columnCalculation,
              cell: (row) => (
                <span>
                  <Markdown source={row.calculation} inline />
                  {row.days !== null && (
                    <span className="text-muted-foreground">
                      {" "}
                      ({row.days} {labels.daysUnit})
                    </span>
                  )}
                </span>
              ),
            },
            {
              key: "low",
              header: labels.columnLow,
              cell: (row) =>
                row.low === null
                  ? ""
                  : formatRange(row.low, null, row.currency, labels),
              has: (row) => row.low !== null,
              numeric: true,
            },
            {
              key: "high",
              header: labels.columnHigh,
              cell: (row) =>
                row.high === null
                  ? ""
                  : formatRange(null, row.high, row.currency, labels),
              has: (row) => row.high !== null && range(row) !== "",
              numeric: true,
            },
            {
              key: "sources",
              header: labels.sources,
              cell: (row) => (
                <CitationList
                  ids={extraCitations(
                    row.citations,
                    row.label,
                    row.calculation,
                  )}
                />
              ),
              has: (row) =>
                extraCitations(row.citations, row.label, row.calculation)
                  .length > 0,
            },
          ]}
        />

        {comparables.rows.length > 0 && (
          <div className="space-y-1.5">
            <FieldLabel>{labels.comparables}</FieldLabel>
            <MemoTable
              caption={labels.comparables}
              labels={labels}
              rows={comparables.rows}
              rowKey={(row, position) => `${row.source_id}-${position}`}
              columns={[
                {
                  key: "decision",
                  header: labels.columnDecision,
                  cell: (row) => (
                    <DecisionRef
                      id={row.source_id}
                      fallback={index.get(row.source_id)?.label ?? row.court}
                    />
                  ),
                },
                {
                  key: "court",
                  header: labels.columnCourt,
                  cell: (row) =>
                    courtWithCanton(
                      row.court,
                      row.canton || (cantons.get(row.source_id) ?? ""),
                      labels,
                    ),
                  has: (row) => Boolean(row.court),
                },
                {
                  key: "year",
                  header: labels.columnYear,
                  cell: (row) => row.year ?? "",
                  has: (row) => row.year !== null,
                  numeric: true,
                },
                {
                  key: "amount",
                  header: labels.columnAwarded,
                  cell: (row) => formatAmount(row, labels),
                  numeric: true,
                  className: "font-semibold text-foreground",
                },
                {
                  key: "days",
                  header: labels.columnDays,
                  cell: (row) => row.days ?? "",
                  has: (row) => row.days !== null,
                  numeric: true,
                },
                {
                  key: "months",
                  header: labels.columnMonths,
                  cell: (row) =>
                    row.months === null
                      ? ""
                      : formatMemoNumber(row.months, labels),
                  has: (row) => row.months !== null,
                  numeric: true,
                },
                {
                  key: "rate",
                  header: labels.columnDailyRate,
                  cell: (row) =>
                    row.daily_rate === null
                      ? ""
                      : [row.currency, formatMemoNumber(row.daily_rate, labels)]
                          .filter(Boolean)
                          .join(" "),
                  has: (row) => row.daily_rate !== null,
                  numeric: true,
                },
                {
                  key: "basis",
                  header: labels.columnBasis,
                  cell: (row) => row.basis,
                  has: (row) => Boolean(row.basis),
                },
              ]}
            />
          </div>
        )}
        {comparables.more > 0 && (
          <p className="text-xs text-muted-foreground">
            {plural(labels.moreAmountsInAnnex, comparables.more, labels)}
          </p>
        )}
        {comparables.unclassified > 0 && (
          <p className="text-xs text-muted-foreground">
            {plural(
              labels.comparablesInAnnex,
              comparables.unclassified,
              labels,
            )}
          </p>
        )}
      </div>
    </MemoSection>
  );
}

/**
 * Appendix C, « Tableau complet des montants »: every amount extracted from
 * the decisions, with its kind (awarded, claimed, costs, other; « non
 * précisé » in older memos). Long tables collapse after ten rows on screen.
 */
export function AmountsAnnex({
  memo,
  labels,
  title,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
  title: string;
}) {
  const { index } = useMemoCitations();
  const rows = annexAmounts(memo);
  return (
    <MemoSection id="memo-annex-amounts" title={title} count={rows.length}>
      <AnnexBody count={rows.length} labels={labels}>
        <MemoTable<AnnexAmountRow>
          caption={title}
          labels={labels}
          rows={rows}
          limit={ANNEX_AMOUNT_ROWS}
          rowKey={(row, position) => `${row.sourceId}-${position}`}
          columns={[
            {
              key: "decision",
              header: labels.columnDecision,
              cell: (row) => (
                <DecisionRef
                  id={row.sourceId}
                  fallback={index.get(row.sourceId)?.label ?? row.court}
                />
              ),
            },
            {
              key: "year",
              header: labels.columnYear,
              cell: (row) => row.year ?? "",
              has: (row) => row.year !== null,
              numeric: true,
            },
            {
              key: "amount",
              header: labels.amount,
              cell: (row) => formatAmount(row, labels),
              numeric: true,
              className: "font-semibold text-foreground",
            },
            {
              key: "kind",
              header: labels.columnKind,
              cell: (row) => amountKindLabel(row.kind, labels),
            },
            {
              key: "days",
              header: labels.columnDays,
              cell: (row) => row.days ?? "",
              has: (row) => row.days !== null,
              numeric: true,
            },
            {
              key: "months",
              header: labels.columnMonths,
              cell: (row) =>
                row.months === null ? "" : formatMemoNumber(row.months, labels),
              has: (row) => row.months !== null,
              numeric: true,
            },
            {
              key: "basis",
              header: labels.columnBasis,
              cell: (row) => row.basis,
              has: (row) => Boolean(row.basis),
            },
            {
              key: "context",
              header: labels.columnContext,
              cell: (row) => (
                <Markdown
                  source={row.context}
                  inline
                  className="text-xs text-muted-foreground"
                />
              ),
              has: (row) => Boolean(row.context),
              className: "sm:w-[40%]",
            },
          ]}
        />
      </AnnexBody>
    </MemoSection>
  );
}
