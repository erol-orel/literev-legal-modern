import {
  ChevronRight,
  CornerDownRight,
  History,
  MessageSquareText,
  RotateCcw,
  Search,
  SearchX,
  Trash2,
} from "lucide-react";
import { useEffect, useId, useState } from "react";
import { Link } from "react-router";

import {
  stageIndex,
  useDeleteResearch,
  useResearchList,
  type ResearchSummary,
} from "@/api/research";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { ResearchStatusBadge } from "@/components/research/research-status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useDebounced } from "@/hooks/use-debounced";
import { useToast } from "@/hooks/use-toast";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { errorMessage } from "@/lib/errors";
import { RESEARCH_STAGE_INFO } from "@/lib/research-labels";
import { routes } from "@/lib/routes";
import { formatRelativeTime } from "@/lib/relative-time";
import { clampPercent, cn, formatDate } from "@/lib/utils";

/** The filter box appears once the history is longer than this. */
const FILTER_FROM = 5;

/** Typing pauses this long before the server is asked to filter. */
const FILTER_DEBOUNCE_MS = 300;

/** Re-render every minute so relative dates ("5 minutes ago") stay true. */
function useNow(intervalMs = 60_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}

/**
 * A thin bar under a pending or running research, with its percentage and,
 * once it runs, the stage it is at. The list is polled while one runs, so
 * the bar advances without opening the research.
 */
function RowProgress({ entry }: { entry: ResearchSummary }) {
  const t = useT(researchMessages);
  const percent = clampPercent(entry.progress);
  const index = Math.min(
    stageIndex(entry.stage, percent),
    RESEARCH_STAGE_INFO.length - 1,
  );
  return (
    <div className="mt-2 flex max-w-md items-center gap-2.5 text-xs text-muted-foreground">
      <Progress
        value={percent}
        aria-label={t("progressLabel")}
        className="h-1.5 flex-1"
      />
      <span className="shrink-0 tabular-nums">
        {Math.round(percent)}%
        {entry.status === "running" &&
          ` · ${t(RESEARCH_STAGE_INFO[index].label)}`}
      </span>
    </div>
  );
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
  const t = useT(researchMessages);
  const title = entry.title || entry.question;
  return (
    <li className="group relative flex items-start gap-3 px-4 py-3.5 transition-colors hover:bg-accent/50 focus-within:bg-accent/50 sm:px-5">
      <div className="min-w-0 flex-1">
        <Link
          to={routes.researchDetail(entry.id)}
          className="block rounded font-medium text-foreground after:absolute after:inset-0 after:content-[''] focus-visible:outline-hidden"
        >
          <span className="line-clamp-2 text-sm leading-snug">{title}</span>
        </Link>
        {entry.title && entry.title !== entry.question && (
          <p className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">
            {entry.question}
          </p>
        )}
        <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground">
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
              <CornerDownRight className="size-3" aria-hidden />{" "}
              {t("followUp")}
            </span>
          )}
        </div>
        {(entry.status === "pending" || entry.status === "running") && (
          <RowProgress entry={entry} />
        )}
      </div>
      <div className="flex shrink-0 items-center gap-0.5 self-center">
        <Button
          variant="ghost"
          size="icon"
          onClick={() => onDelete(entry)}
          aria-label={t("deleteResearchNamed", { title })}
          className="relative z-10 size-8 text-muted-foreground opacity-60 hover:bg-destructive/10 hover:text-destructive-text hover:opacity-100 focus-visible:opacity-100 group-hover:opacity-100"
        >
          <Trash2 className="size-4" />
        </Button>
        <ChevronRight
          className="size-4 text-muted-foreground/60 transition-transform duration-200 group-hover:translate-x-0.5 group-hover:text-foreground"
          aria-hidden
        />
      </div>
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
  const t = useT(researchMessages);
  const now = useNow();
  const headingId = useId();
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
    <section aria-labelledby={headingId} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3 px-1">
        <h2
          id={headingId}
          className="flex items-center gap-2 text-sm font-semibold text-foreground"
        >
          <History className="size-4 text-muted-foreground" aria-hidden />
          {t("recentResearch")}
          {total > 0 && (
            <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium tabular-nums text-muted-foreground">
              {total}
            </span>
          )}
        </h2>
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
              placeholder={t("filterHistory")}
              aria-label={t("filterHistoryLabel")}
              className="h-9 pl-8"
            />
          </div>
        )}
      </div>

      {list.isLoading ? (
        <ul
          className="divide-y overflow-hidden rounded-2xl border bg-card shadow-soft"
          aria-label={t("loadingHistory")}
        >
          {[0, 1, 2].map((row) => (
            <li key={row} className="space-y-2.5 px-4 py-4 sm:px-5">
              <Skeleton className="h-4 w-3/4" />
              <Skeleton className="h-3 w-1/3" />
            </li>
          ))}
        </ul>
      ) : list.isError && !list.data ? (
        <Alert variant="destructive">
          <AlertTitle>{t("historyUnavailable")}</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {errorMessage(list.error, t("historyFailed"))}
            </span>
            <Button variant="outline" size="sm" onClick={() => list.refetch()}>
              <RotateCcw className="size-3.5" /> {t("retry")}
            </Button>
          </AlertDescription>
        </Alert>
      ) : entries.length === 0 && query ? (
        <EmptyState
          icon={SearchX}
          title={t("noMatch", { query })}
          description={t("noMatchHint")}
          className="py-10"
        />
      ) : entries.length === 0 ? (
        <EmptyState
          icon={MessageSquareText}
          title={t("noResearch")}
          description={t("noResearchHint")}
          className="py-10"
        />
      ) : (
        <div className="overflow-hidden rounded-2xl border bg-card shadow-soft">
          <ul
            className={cn(
              "divide-y transition-opacity",
              filtering && "opacity-60",
            )}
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
            <div className="space-y-1 border-t px-4 py-2.5 text-center">
              {list.isFetchNextPageError && (
                <p className="text-xs text-destructive-text" role="alert">
                  {t("olderFailed")}
                </p>
              )}
              <Button
                variant="ghost"
                size="sm"
                disabled={list.isFetchingNextPage}
                onClick={() => void list.fetchNextPage()}
              >
                {list.isFetchingNextPage && <Spinner className="size-3.5" />}
                {t(list.isFetchNextPageError ? "retry" : "showMore")}
                {remaining > 0 ? t("olderCount", { count: remaining }) : ""}
              </Button>
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={pendingDelete !== null}
        title={t("deleteTitle")}
        description={
          pendingDelete
            ? t("deleteBody", {
                title: pendingDelete.title || pendingDelete.question,
              })
            : ""
        }
        confirmLabel={t("delete")}
        destructive
        loading={remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          if (!pendingDelete) return;
          remove.mutate(pendingDelete.id, {
            onSuccess: () => {
              setPendingDelete(null);
              toast({ variant: "success", title: t("deleted") });
            },
            onError: (error) =>
              toast({
                variant: "destructive",
                title: t("deleteFailed"),
                description: errorMessage(error, t("pleaseRetry")),
              }),
          });
        }}
      />
    </section>
  );
}
