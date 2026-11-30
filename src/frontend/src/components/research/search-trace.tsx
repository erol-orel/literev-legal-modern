import { ListTree } from "lucide-react";

import type { MemoSearchTrace } from "@/api/research";
import {
  Disclosure,
  FieldLabel,
  MemoSection,
} from "@/components/research/memo-section";
import { Badge } from "@/components/ui/badge";
import { useAppContext } from "@/hooks/use-app-context";
import type { MemoLabels } from "@/lib/research-labels";
import { formatNumber } from "@/lib/utils";

/**
 * How the memo was researched — the queries, the sources and how many
 * documents were weighed — collapsed by default at the end of the memo.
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
  const empty =
    trace.queries.length === 0 &&
    trace.sources_searched.length === 0 &&
    trace.decisions_considered === 0 &&
    trace.statutes_considered === 0;
  if (empty) return null;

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
          {formatNumber(trace.decisions_considered)}
        </span>
        {" · "}
        {labels.statutesConsidered}
        {labels.colon}
        <span className="font-semibold tabular-nums text-foreground">
          {formatNumber(trace.statutes_considered)}
        </span>
      </p>
      <Disclosure label="Show queries and sources" className="mt-3">
        <div className="mt-3 space-y-4">
          {trace.queries.length > 0 && (
            <div className="space-y-1.5">
              <FieldLabel>
                {labels.queries} ({trace.queries.length})
              </FieldLabel>
              <ul className="space-y-1">
                {trace.queries.map((query, index) => (
                  <li key={index} className="flex items-start gap-2 text-sm">
                    {query.language && (
                      <Badge
                        variant="outline"
                        className="mt-0.5 shrink-0 uppercase"
                      >
                        {query.language}
                      </Badge>
                    )}
                    <code className="break-words font-mono text-xs leading-6 text-foreground/90">
                      {query.query}
                    </code>
                  </li>
                ))}
              </ul>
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
                    <Badge variant="secondary" className="font-normal">
                      {sourceLabels.get(source) ?? source}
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
