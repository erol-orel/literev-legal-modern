import { ListTree } from "lucide-react";

import type { MemoSearchTrace, SearchTraceQuery } from "@/api/research";
import {
  Disclosure,
  FieldLabel,
  MemoSection,
} from "@/components/research/memo-section";
import { Badge } from "@/components/ui/badge";
import { useAppContext } from "@/hooks/use-app-context";
import type { MemoLabels } from "@/lib/research-labels";
import { DECISION_LEVELS } from "@/lib/research-memo";
import { formatNumber } from "@/lib/utils";

function QueryList({
  queries,
  labels,
}: {
  queries: SearchTraceQuery[];
  labels: MemoLabels;
}) {
  return (
    <ul className="space-y-1">
      {queries.map((query, index) => (
        <li key={index} className="flex items-start gap-2 text-sm">
          {query.language && (
            <Badge variant="outline" className="mt-0.5 shrink-0 uppercase">
              {query.language}
            </Badge>
          )}
          {query.kind && (
            <Badge variant="secondary" className="mt-0.5 shrink-0 font-normal">
              {labels.searchKinds[query.kind]}
            </Badge>
          )}
          <code className="wrap-break-word font-mono text-xs leading-6 text-foreground/90">
            {query.query}
          </code>
          {query.issues.length > 0 && (
            <span className="shrink-0 text-xs leading-6 text-muted-foreground">
              {query.issues.join(", ")}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

/**
 * How the memo was researched — the queries (with what each looked for and
 * the issues it served), the sources and how many documents were weighed —
 * collapsed by default at the end of the memo.
 */
export function SearchTraceSection({
  trace,
  labels,
}: {
  trace: MemoSearchTrace;
  labels: MemoLabels;
}) {
  const { search } = useAppContext();
  const sourceLabels = new Map(search.sources.map((s) => [s.value, s.label]));
  const levels = DECISION_LEVELS.filter((level) => trace.levels[level]);
  const empty =
    trace.queries.length === 0 &&
    trace.dropped.length === 0 &&
    trace.sources_searched.length === 0 &&
    levels.length === 0 &&
    trace.decisions_considered === null &&
    trace.statutes_considered === null;
  if (empty) return null;
  const show = (value: number | null) =>
    value === null ? "—" : formatNumber(value);
  const withoutResults = new Set(trace.sources_without_results);

  return (
    <MemoSection
      id="memo-search-trace"
      title={labels.searchTrace}
      icon={ListTree}
    >
      <p className="text-sm text-muted-foreground">
        {labels.decisionsConsidered}
        {labels.colon}
        <span className="font-semibold tabular-nums text-foreground">
          {show(trace.decisions_considered)}
        </span>
        {" · "}
        {labels.statutesConsidered}
        {labels.colon}
        <span className="font-semibold tabular-nums text-foreground">
          {show(trace.statutes_considered)}
        </span>
        {trace.forum_canton && (
          <>
            {" · "}
            {labels.forumCanton}
            {labels.colon}
            <span className="font-semibold text-foreground">
              {trace.forum_canton}
            </span>
          </>
        )}
      </p>
      {levels.length > 0 && (
        <div className="mt-3 overflow-x-auto rounded-md border">
          <table className="w-full text-sm">
            <caption className="sr-only">{labels.coverage}</caption>
            <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
              <tr>
                <th scope="col" className="px-3 py-1.5 font-medium">
                  {labels.coverage}
                </th>
                <th scope="col" className="px-3 py-1.5 text-right font-medium">
                  {labels.coverageFound}
                </th>
                <th scope="col" className="px-3 py-1.5 text-right font-medium">
                  {labels.coverageRead}
                </th>
                <th scope="col" className="px-3 py-1.5 text-right font-medium">
                  {labels.coverageRetained}
                </th>
              </tr>
            </thead>
            <tbody>
              {levels.map((level) => {
                const row = trace.levels[level];
                return (
                  <tr key={level} className="border-t">
                    <th
                      scope="row"
                      className="px-3 py-1.5 text-left font-normal"
                    >
                      {labels.levels[level]}
                    </th>
                    <td className="px-3 py-1.5 text-right tabular-nums">
                      {show(row?.found ?? null)}
                    </td>
                    <td className="px-3 py-1.5 text-right tabular-nums">
                      {show(row?.read ?? null)}
                    </td>
                    <td className="px-3 py-1.5 text-right font-semibold tabular-nums">
                      {show(row?.retained ?? null)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <Disclosure label="Show queries and sources" className="mt-3">
        <div className="mt-3 space-y-4">
          {trace.queries.length > 0 && (
            <div className="space-y-1.5">
              <FieldLabel>
                {labels.queries} ({trace.queries.length})
              </FieldLabel>
              <QueryList queries={trace.queries} labels={labels} />
            </div>
          )}
          {trace.dropped.length > 0 && (
            <div className="space-y-1.5">
              <FieldLabel>
                {labels.droppedQueries} ({trace.dropped.length})
              </FieldLabel>
              <QueryList queries={trace.dropped} labels={labels} />
            </div>
          )}
          {trace.sources_searched.length > 0 && (
            <div className="space-y-1.5">
              <FieldLabel>
                {labels.sourcesSearched} ({trace.sources_searched.length})
              </FieldLabel>
              <ul className="flex flex-wrap gap-1.5">
                {trace.sources_searched.map((source) => (
                  <li key={source}>
                    <Badge
                      variant={
                        withoutResults.has(source) ? "outline" : "secondary"
                      }
                      className="font-normal"
                    >
                      {sourceLabels.get(source) ?? source}
                      {withoutResults.has(source) && (
                        <span className="text-muted-foreground"> · 0</span>
                      )}
                    </Badge>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </Disclosure>
    </MemoSection>
  );
}
