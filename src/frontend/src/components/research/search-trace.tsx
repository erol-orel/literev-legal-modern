import type { MemoSearchTrace, SearchTraceQuery } from "@/api/research";
import { Disclosure, FieldLabel } from "@/components/research/memo-section";
import { Badge } from "@/components/ui/badge";
import { issueNumbersLabel, type MemoLabels } from "@/lib/research-labels";

function QueryList({
  queries,
  labels,
  issueNumbers,
}: {
  queries: SearchTraceQuery[];
  labels: MemoLabels;
  issueNumbers: ReadonlyMap<string, number>;
}) {
  return (
    <ul className="space-y-1">
      {queries.map((query, index) => {
        const issues = issueNumbersLabel(query.issues, issueNumbers, labels);
        return (
          <li key={index} className="flex flex-wrap items-start gap-2 text-sm">
            {query.language && (
              <Badge variant="outline" className="mt-0.5 shrink-0 uppercase">
                {query.language}
              </Badge>
            )}
            {query.kind && (
              <Badge
                variant="secondary"
                className="mt-0.5 shrink-0 font-normal"
              >
                {labels.searchKinds[query.kind]}
              </Badge>
            )}
            <code className="min-w-0 wrap-break-word font-mono text-xs leading-6 text-foreground/90">
              {query.query}
            </code>
            {issues && (
              <span className="shrink-0 text-xs leading-6 text-muted-foreground">
                {issues}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/**
 * The searches the engine ran (with what each looked for and the issues it
 * served), collapsed and never printed: they are for checking the method,
 * not for the client file.
 */
export function SearchQueries({
  trace,
  labels,
  issueNumbers,
}: {
  trace: MemoSearchTrace;
  labels: MemoLabels;
  issueNumbers: ReadonlyMap<string, number>;
}) {
  if (trace.queries.length === 0 && trace.dropped.length === 0) return null;
  return (
    <Disclosure
      label={`${labels.showQueries} (${trace.queries.length})`}
      printHidden
    >
      <div className="mt-3 space-y-4">
        {trace.queries.length > 0 && (
          <div className="space-y-1.5">
            <FieldLabel>
              {labels.queries} ({trace.queries.length})
            </FieldLabel>
            <QueryList
              queries={trace.queries}
              labels={labels}
              issueNumbers={issueNumbers}
            />
          </div>
        )}
        {trace.dropped.length > 0 && (
          <div className="space-y-1.5">
            <FieldLabel>
              {labels.droppedQueries} ({trace.dropped.length})
            </FieldLabel>
            <QueryList
              queries={trace.dropped}
              labels={labels}
              issueNumbers={issueNumbers}
            />
          </div>
        )}
      </div>
    </Disclosure>
  );
}
