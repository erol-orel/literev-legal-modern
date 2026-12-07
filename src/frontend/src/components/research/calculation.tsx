import { ArrowDown, ArrowUp, ArrowUpDown, Calculator } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";

import {
  DECISION_LINK_STATE,
  decisionPath,
  type AmountComparable,
  type ResearchMemo,
} from "@/api/research";
import {
  CitationChip,
  CitationList,
} from "@/components/research/citation-chip";
import { Markdown } from "@/components/research/markdown";
import { MemoSection } from "@/components/research/memo-section";
import { formatAmount, type MemoLabels } from "@/lib/research-labels";
import { cn } from "@/lib/utils";

type SortKey = "year" | "amount" | "days" | "daily_rate";
type Sort = { key: SortKey; direction: "asc" | "desc" } | null;

/** Rows sorted by `sort`; missing values always go last. Memo order otherwise. */
function sortComparables(
  rows: AmountComparable[],
  sort: Sort,
): AmountComparable[] {
  if (!sort) return rows;
  const factor = sort.direction === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const left = a[sort.key];
    const right = b[sort.key];
    if (left === null && right === null) return 0;
    if (left === null) return 1;
    if (right === null) return -1;
    return (left - right) * factor;
  });
}

function SortHeader({
  label,
  column,
  sort,
  onSort,
}: {
  label: string;
  column: SortKey;
  sort: Sort;
  onSort: (column: SortKey) => void;
}) {
  const active = sort?.key === column;
  const Icon = !active
    ? ArrowUpDown
    : sort.direction === "asc"
    ? ArrowUp
    : ArrowDown;
  return (
    <th
      scope="col"
      aria-sort={
        active
          ? sort.direction === "asc"
            ? "ascending"
            : "descending"
          : "none"
      }
      className="px-3 py-2 text-right font-medium"
    >
      <button
        type="button"
        onClick={() => onSort(column)}
        className="inline-flex items-center gap-1 whitespace-nowrap rounded hover:text-foreground print:pointer-events-none"
      >
        {label}
        <Icon
          className={cn("size-3", !active && "opacity-50", "print:hidden")}
          aria-hidden
        />
      </button>
    </th>
  );
}

/**
 * The engine-built table of comparable awards: court, year, amount, days and
 * the implied daily rate, sortable by any figure, each row linking to the
 * decision it comes from.
 */
function ComparablesTable({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const [sort, setSort] = useState<Sort>(null);
  const rows = useMemo(
    () => sortComparables(memo.amounts.comparables, sort),
    [memo.amounts.comparables, sort],
  );
  const decisions = new Map(memo.case_law.map((d) => [d.id, d]));
  const number = new Intl.NumberFormat(labels.locale, {
    maximumFractionDigits: 2,
  });

  const onSort = (column: SortKey) =>
    setSort((current) =>
      current?.key !== column
        ? { key: column, direction: "desc" }
        : current.direction === "desc"
        ? { key: column, direction: "asc" }
        : null,
    );

  return (
    <div className="space-y-2">
      <p
        id="memo-comparables-heading"
        className="text-[0.7rem] font-semibold uppercase tracking-wide text-muted-foreground"
      >
        {labels.comparables}
      </p>
      <div className="overflow-x-auto rounded-md border">
        <table
          className="w-full text-sm"
          aria-labelledby="memo-comparables-heading"
        >
          <thead className="bg-muted/40 text-xs text-muted-foreground">
            <tr>
              <th scope="col" className="px-3 py-2 text-left font-medium">
                {labels.columnDecision}
              </th>
              <SortHeader
                label={labels.columnYear}
                column="year"
                sort={sort}
                onSort={onSort}
              />
              <SortHeader
                label={labels.columnAmount}
                column="amount"
                sort={sort}
                onSort={onSort}
              />
              <SortHeader
                label={labels.columnDays}
                column="days"
                sort={sort}
                onSort={onSort}
              />
              <SortHeader
                label={labels.columnDailyRate}
                column="daily_rate"
                sort={sort}
                onSort={onSort}
              />
              <th scope="col" className="px-3 py-2 text-left font-medium">
                {labels.columnBasis}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => {
              const decision = decisions.get(row.source_id);
              const canOpen = Boolean(decision?.source && decision.record_key);
              return (
                <tr
                  key={`${row.source_id}-${index}`}
                  className="border-t align-top"
                >
                  <th scope="row" className="px-3 py-2 text-left font-normal">
                    <span className="flex flex-wrap items-center gap-1">
                      {canOpen && decision ? (
                        <Link
                          to={decisionPath(
                            decision.source,
                            decision.record_key,
                          )}
                          state={DECISION_LINK_STATE}
                          className="font-medium text-primary-text underline-offset-2 hover:underline"
                        >
                          {decision.citation || row.court}
                        </Link>
                      ) : (
                        <span className="font-medium">
                          {decision?.citation || row.court}
                        </span>
                      )}
                      {row.source_id && <CitationChip id={row.source_id} />}
                    </span>
                    <span className="block text-xs text-muted-foreground">
                      {[row.court, row.context].filter(Boolean).join(" · ")}
                    </span>
                  </th>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {row.year ?? "—"}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
                    {formatAmount(row, labels)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {row.days === null ? "—" : number.format(row.days)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right font-semibold tabular-nums">
                    {row.daily_rate === null
                      ? "—"
                      : `${row.currency} ${number.format(row.daily_rate)}`}
                  </td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">
                    {row.basis || "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** The calculation: how much, on which basis, and what courts awarded. */
export function CalculationSection({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const { summary, items, comparables } = memo.amounts;
  if (!summary && items.length === 0 && comparables.length === 0) return null;
  return (
    <MemoSection id="memo-amounts" title={labels.calculation} icon={Calculator}>
      <div className="space-y-4">
        {summary && (
          <Markdown source={summary} className="text-sm text-foreground/90" />
        )}
        {items.length > 0 && (
          <div className="overflow-x-auto rounded-md border">
            <table className="w-full text-sm">
              <caption className="sr-only">{labels.amounts}</caption>
              <tbody>
                {items.map((item, index) => (
                  <tr key={index} className="border-b align-top last:border-0">
                    <th
                      scope="row"
                      className="px-3 py-2 text-left font-medium text-foreground"
                    >
                      {item.label}
                      {item.basis && (
                        <span className="block text-xs font-normal text-muted-foreground">
                          {item.basis}
                        </span>
                      )}
                    </th>
                    <td className="px-3 py-2 font-semibold tabular-nums text-foreground">
                      {item.value}
                      {item.days !== null && (
                        <span className="block text-xs font-normal text-muted-foreground">
                          {item.days} {labels.daysUnit}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-right">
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
        {comparables.length > 0 && (
          <ComparablesTable memo={memo} labels={labels} />
        )}
      </div>
    </MemoSection>
  );
}
