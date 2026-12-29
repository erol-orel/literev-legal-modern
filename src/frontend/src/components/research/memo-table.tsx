import { useId, useState, type ReactNode } from "react";

import type { MemoLabels } from "@/lib/research-labels";
import { fill } from "@/lib/research-labels";
import { cn } from "@/lib/utils";

/** One column of a memo table; columns with no value in any row are left out. */
export interface MemoColumn<T> {
  key: string;
  header: string;
  cell: (row: T) => ReactNode;
  /** Whether the row has a value in this column (empty columns are dropped). */
  has?: (row: T) => boolean;
  className?: string;
  /** Right-aligned figures. */
  numeric?: boolean;
}

/**
 * A memo table. Without the room its columns need, each row becomes a small
 * block whose cells carry their column name, so nothing scrolls sideways; explicit roles keep it a
 * table for screen readers, whose cells then read their column name as
 * text. With `limit`, rows past it are collapsed behind « Tout afficher
 * (n) » — on screen only: the printed page shows them all.
 */
export function MemoTable<T>({
  columns,
  rows,
  caption,
  labels,
  limit,
  rowKey,
  rowProps,
  className,
}: {
  columns: MemoColumn<T>[];
  rows: T[];
  caption: string;
  labels: MemoLabels;
  limit?: number;
  rowKey: (row: T, index: number) => string;
  rowProps?: (row: T) => Record<string, unknown>;
  className?: string;
}) {
  const [all, setAll] = useState(false);
  const bodyId = useId();
  const shown = columns.filter((column) =>
    rows.some((row) => (column.has ? column.has(row) : true)),
  );
  const overflow = limit !== undefined && rows.length > limit;
  if (rows.length === 0 || shown.length === 0) return null;

  return (
    <div
      className={cn(
        "space-y-2",
        shown.length > 3
          ? "[container:memo-table-wide/inline-size]"
          : "[container:memo-table/inline-size]",
        className,
      )}
    >
      <div className="rounded-md border stack:border-0">
        {/* Too narrow for its columns, the table, its body and rows are
            blocks (`stack`, index.css): a wide cell must wrap, never widen
            the page. */}
        <table
          role="table"
          className="w-full border-collapse text-left text-sm stack:block"
        >
          <caption className="sr-only">{caption}</caption>
          <thead
            role="rowgroup"
            className="bg-muted/40 text-xs text-muted-foreground stack:hidden"
          >
            <tr role="row">
              {shown.map((column) => (
                <th
                  key={column.key}
                  role="columnheader"
                  scope="col"
                  className={cn(
                    "px-3 py-2 align-bottom font-medium",
                    column.numeric && "text-right",
                  )}
                >
                  {column.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody
            id={bodyId}
            role="rowgroup"
            className="divide-y stack:block stack:divide-y-0"
          >
            {rows.map((row, index) => {
              const collapsed = overflow && !all && index >= (limit ?? 0);
              return (
                <tr
                  key={rowKey(row, index)}
                  role="row"
                  {...rowProps?.(row)}
                  // Collapsed rows stay on paper.
                  style={collapsed ? { display: "none" } : undefined}
                  className={cn(
                    "align-top outline-hidden transition-shadow duration-300 data-[highlighted=true]:bg-primary/5 data-[highlighted=true]:ring-2 data-[highlighted=true]:ring-primary/40 print:break-inside-avoid",
                    collapsed
                      ? "print:table-row!"
                      : "stack:block stack:space-y-1 stack:rounded-md stack:border stack:p-3 stack:not-last:mb-2",
                  )}
                >
                  {shown.map((column) => (
                    <td
                      key={column.key}
                      role="cell"
                      className={cn(
                        "px-3 py-2 stack:flex stack:gap-3 stack:p-0",
                        column.has && !column.has(row) && "stack:hidden",
                        column.numeric &&
                          "text-right tabular-nums stack:text-left",
                        column.className,
                      )}
                    >
                      {/* The column name once stacked, when the header row is
                          hidden. */}
                      <span className="hidden w-28 shrink-0 text-xs font-medium text-muted-foreground stack:inline">
                        {column.header}
                      </span>
                      <div className="min-w-0 break-words stack:flex-1 stack:hyphens-auto">
                        {column.cell(row)}
                      </div>
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {overflow && (
        <ShowAllButton
          expanded={all}
          total={rows.length}
          controls={bodyId}
          labels={labels}
          onToggle={() => setAll((value) => !value)}
        />
      )}
    </div>
  );
}

/** « Tout afficher (12) » / « Afficher moins »; never printed. */
export function ShowAllButton({
  expanded,
  total,
  controls,
  labels,
  onToggle,
}: {
  expanded: boolean;
  total: number;
  controls: string;
  labels: MemoLabels;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      aria-expanded={expanded}
      aria-controls={controls}
      onClick={onToggle}
      className="rounded text-xs font-medium text-primary-text hover:underline print:hidden"
    >
      {expanded ? labels.showLess : fill(labels.showAll, { count: total })}
    </button>
  );
}

/**
 * A list whose items past `limit` collapse behind « Tout afficher (n) » on
 * screen; the printed page shows every item.
 */
export function CollapsibleList<T>({
  items,
  limit,
  labels,
  render,
  ordered = false,
  className,
}: {
  items: T[];
  limit: number;
  labels: MemoLabels;
  render: (item: T, index: number) => ReactNode;
  ordered?: boolean;
  className?: string;
}) {
  const [all, setAll] = useState(false);
  const listId = useId();
  if (items.length === 0) return null;
  const overflow = items.length > limit;
  const List = ordered ? "ol" : "ul";
  return (
    <div className="space-y-2">
      <List
        id={listId}
        className={cn(
          ordered ? "list-decimal" : "list-disc",
          "space-y-1.5 pl-5 text-sm leading-relaxed marker:text-muted-foreground",
          className,
        )}
      >
        {items.map((item, index) => (
          <li
            key={index}
            style={
              overflow && !all && index >= limit
                ? { display: "none" }
                : undefined
            }
            className={cn(
              "pl-1",
              overflow && !all && index >= limit && "print:list-item!",
            )}
          >
            {render(item, index)}
          </li>
        ))}
      </List>
      {overflow && (
        <ShowAllButton
          expanded={all}
          total={items.length}
          controls={listId}
          labels={labels}
          onToggle={() => setAll((value) => !value)}
        />
      )}
    </div>
  );
}
