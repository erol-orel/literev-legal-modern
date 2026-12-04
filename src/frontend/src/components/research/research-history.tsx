import {
  CornerDownRight,
  History,
  RotateCcw,
  Search,
  Trash2,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import {
  useDeleteResearch,
  useResearchList,
  type ResearchSummary,
} from "@/api/research";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { ResearchStatusBadge } from "@/components/research/research-status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/hooks/use-toast";
import { errorMessage } from "@/lib/errors";
import { formatRelativeTime } from "@/lib/relative-time";
import { cn, formatDate } from "@/lib/utils";

/** The filter box appears once the history is longer than this. */
const FILTER_FROM = 5;

/** Typing pauses this long before the server is asked to filter. */
const FILTER_DEBOUNCE_MS = 300;

/** `value`, once it has stopped changing for `delayMs`. */
function useDebounced<T>(value: T, delayMs: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), delayMs);
    return () => window.clearTimeout(timer);
  }, [value, delayMs]);
  return settled;
}

/** Re-render every minute so relative dates ("5 minutes ago") stay true. */
function useNow(intervalMs = 60_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}

function HistoryRow({
  entry,
  now,
  onDelete,
}: {
  entry: ResearchSummary;
  now: number;
  onDelete: (entry: ResearchSummary) => void;
}) {
  const title = entry.title || entry.question;
  return (
    <li className="group relative flex items-start gap-3 rounded-lg border p-3 transition-colors hover:border-primary/40 hover:bg-accent/40">
      <div className="min-w-0 flex-1">
        <Link
          to={`/research/${entry.id}/`}
          className="block rounded font-medium text-foreground after:absolute after:inset-0 after:content-[''] focus-visible:outline-none"
        >
          <span className="line-clamp-2 text-sm">{title}</span>
        </Link>
        {entry.title && entry.title !== entry.question && (
          <p className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">
            {entry.question}
          </p>
        )}
        <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <ResearchStatusBadge status={entry.status} />
          <time
            dateTime={entry.created_at}
            title={formatDate(entry.created_at)}
          >
            <span className="print:hidden">
              {formatRelativeTime(entry.created_at, now)}
            </span>
            <span className="hidden print:inline">
              {formatDate(entry.created_at)}
            </span>
          </time>
          {entry.parent != null && (
            <span className="inline-flex items-center gap-0.5">
              <CornerDownRight className="size-3" aria-hidden /> Follow-up
            </span>
          )}
        </div>
      </div>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => onDelete(entry)}
        aria-label={`Delete “${title}”`}
        className="relative z-10 size-8 shrink-0 text-muted-foreground opacity-70 hover:text-destructive hover:opacity-100 focus-visible:opacity-100"
      >
        <Trash2 className="size-4" />
      </Button>
    </li>
  );
}

/** Rows of all loaded pages, each research once. */
function uniqueEntries(
  pages: { results: ResearchSummary[] }[],
): ResearchSummary[] {
  const byId = new Map<number, ResearchSummary>();
  for (const entry of pages.flatMap((page) => page.results)) {
    if (!byId.has(entry.id)) byId.set(entry.id, entry);
  }
  return [...byId.values()];
}

/**
 * The lawyer's previous research, newest first: status, relative date and
 * delete (with confirmation). The server pages and filters the list (title
 * or question, ignoring case and accents); its first page refreshes itself
 * only while one of the user's research is pending or running. A page that
 * fails to load keeps the rows already shown.
 */
export function ResearchHistory() {
  const now = useNow();
  const [filter, setFilter] = useState("");
  const query = useDebounced(filter.trim(), FILTER_DEBOUNCE_MS);
  const list = useResearchList(query);
  const remove = useDeleteResearch();
  const { toast } = useToast();
  const [pendingDelete, setPendingDelete] = useState<ResearchSummary | null>(
    null,
  );

  const entries = uniqueEntries(list.data?.pages ?? []);
  const total = list.data?.pages[0]?.count ?? 0;
  // Shown rows may be the previous filter's while the new one loads.
  const filtering = list.isPlaceholderData;
  const remaining = Math.max(total - entries.length, 0);

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3 space-y-0 pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <History className="size-4 text-muted-foreground" aria-hidden />
          Recent research
        </CardTitle>
        {(filter !== "" || query !== "" || total > FILTER_FROM) && (
          <div className="relative w-full sm:w-64">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden
            />
            <Input
              type="search"
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
              placeholder="Filter by question or title"
              aria-label="Filter research history"
              className="pl-8"
            />
          </div>
        )}
      </CardHeader>
      <CardContent>
        {list.isLoading ? (
          <ul className="space-y-2" aria-label="Loading research history">
            {[0, 1, 2].map((row) => (
              <li key={row} className="space-y-2 rounded-lg border p-3">
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-3 w-1/3" />
              </li>
            ))}
          </ul>
        ) : list.isError && !list.data ? (
          <Alert variant="destructive">
            <AlertTitle>History unavailable</AlertTitle>
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>
                {errorMessage(
                  list.error,
                  "Your previous research could not be loaded.",
                )}
              </span>
              <Button
                variant="outline"
                size="sm"
                onClick={() => list.refetch()}
              >
                <RotateCcw className="size-3.5" /> Retry
              </Button>
            </AlertDescription>
          </Alert>
        ) : entries.length === 0 && query ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            No research matches “{query}”.
          </p>
        ) : entries.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            Your research will be listed here. Ask your first question above.
          </p>
        ) : (
          <>
            <ul
              className={cn("space-y-2", filtering && "opacity-60")}
              aria-busy={filtering || undefined}
            >
              {entries.map((entry) => (
                <HistoryRow
                  key={entry.id}
                  entry={entry}
                  now={now}
                  onDelete={setPendingDelete}
                />
              ))}
            </ul>
            {list.hasNextPage && (
              <div className="mt-3 space-y-1 text-center">
                {list.isFetchNextPageError && (
                  <p className="text-xs text-destructive" role="alert">
                    Older research could not be loaded.
                  </p>
                )}
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={list.isFetchingNextPage}
                  onClick={() => void list.fetchNextPage()}
                >
                  {list.isFetchingNextPage && <Spinner className="size-3.5" />}
                  {list.isFetchNextPageError ? "Try again" : "Show more"}
                  {remaining > 0 ? ` (${remaining} older)` : ""}
                </Button>
              </div>
            )}
          </>
        )}
      </CardContent>

      <ConfirmDialog
        open={pendingDelete !== null}
        title="Delete this research?"
        description={
          pendingDelete
            ? `“${
                pendingDelete.title || pendingDelete.question
              }” and its memo will be deleted. This cannot be undone.`
            : ""
        }
        confirmLabel="Delete"
        destructive
        loading={remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          if (!pendingDelete) return;
          remove.mutate(pendingDelete.id, {
            onSuccess: () => {
              setPendingDelete(null);
              toast({ variant: "success", title: "Research deleted" });
            },
            onError: (error) =>
              toast({
                variant: "destructive",
                title: "Delete failed",
                description: errorMessage(error, "Please try again."),
              }),
          });
        }}
      />
    </Card>
  );
}
