import type { ResearchMemo, SearchTraceQuery } from "@/api/research";
import { Disclosure, FieldLabel } from "@/components/research/memo-section";
import { Badge } from "@/components/ui/badge";
import { issueNumbersLabel, type MemoLabels } from "@/lib/research-labels";
import { searchQueryGroups } from "@/lib/research-memo";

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
    <ul className="space-y-1 print:space-y-0">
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
 * served), the semantic searches of the dense leg and the searches the cap
 * left out: collapsed on screen, one line each on paper, so the printed memo
 * says how it was found.
 */
export function SearchQueries({
  memo,
  labels,
  issueNumbers,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
  issueNumbers: ReadonlyMap<string, number>;
}) {
  const trace = memo.search_trace;
  const groups = searchQueryGroups(memo, labels);
  if (groups.length === 0) return null;
  return (
    <Disclosure
      label={`${labels.showQueries} (${trace.queries.length + trace.similar.length})`}
    >
      <div className="mt-3 space-y-4 print:mt-1 print:space-y-2">
        {groups.map((group) => (
          <div key={group.label} className="space-y-1.5 print:space-y-0.5">
            <FieldLabel>
              {group.label} ({group.queries.length})
            </FieldLabel>
            <QueryList
              queries={group.queries}
              labels={labels}
              issueNumbers={issueNumbers}
            />
          </div>
        ))}
      </div>
    </Disclosure>
  );
}
