import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronRight,
  CornerDownRight,
  FolderOpen,
  RotateCcw,
  Search,
  SearchX,
  Trash2,
} from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";

import {
  deleteProject,
  fetchHistoricalProjects,
  fetchRunningProjects,
  restartRunningProject,
  type ProjectListItem,
} from "@/api/projects";
import {
  stageIndex,
  useDeleteResearch,
  useResearchList,
  type ResearchSummary,
} from "@/api/research";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { LoadError } from "@/components/common/load-error";
import { ProgressDisplay } from "@/components/common/progress-display";
import { ResearchStatusBadge } from "@/components/research/research-status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { useDebounced } from "@/hooks/use-debounced";
import { useToast } from "@/hooks/use-toast";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";
import { analysisMatches, mergeDossiers, type DossierRow } from "@/lib/dossiers";
import { errorMessage } from "@/lib/errors";
import { projectFailed } from "@/lib/project-steps";
import { RESEARCH_STAGE_INFO } from "@/lib/research-labels";
import { routes } from "@/lib/routes";
import { formatRelativeTime } from "@/lib/relative-time";
import { clampPercent, cn, formatDate } from "@/lib/utils";

/** Typing pauses this long before the server is asked to filter. */
const FILTER_DEBOUNCE_MS = 300;

/** How often the running corpus analyses are polled for their progress. */
const PROJECT_POLL_INTERVAL_MS = 10_000;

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
 * The user's corpus analyses: the running ones (polled while there are
 * any) and the finished ones, each once. A shared corpus project appears in
 * both lists while it runs. When one finishes, the finished list reloads.
 */
function useAnalyses() {
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  const running = useQuery({
    queryKey: ["running"],
    queryFn: () => fetchRunningProjects(apiUrls),
    refetchInterval: (query) =>
      query.state.status !== "error" &&
      (query.state.data?.projects.length ?? 0) > 0
        ? PROJECT_POLL_INTERVAL_MS
        : false,
  });
  const finished = useQuery({
    queryKey: ["historical", "", "more_documents_first"],
    queryFn: () =>
      fetchHistoricalProjects(apiUrls, {
        search: "",
        sortType: "more_documents_first",
      }),
  });

  const runningIds = (running.data?.projects ?? []).map((p) => p.id).join(",");
  const previousIds = useRef(runningIds);
  useEffect(() => {
    const before = previousIds.current.split(",").filter(Boolean);
    previousIds.current = runningIds;
    const now = new Set(runningIds.split(","));
    if (before.some((id) => !now.has(id))) {
      void queryClient.invalidateQueries({ queryKey: ["historical"] });
    }
  }, [runningIds, queryClient]);

  const byId = new Map<number, ProjectListItem>();
  for (const project of [
    ...(running.data?.projects ?? []),
    ...(finished.data?.projects ?? []),
  ]) {
    if (!byId.has(project.id)) byId.set(project.id, project);
  }
  return {
    projects: [...byId.values()],
    isLoading: running.isLoading || finished.isLoading,
    isError: running.isError || finished.isError,
    refetch: () => {
      void running.refetch();
      void finished.refetch();
    },
  };
}

/**
 * A thin bar under a pending or running research, with its percentage and,
 * once it runs, the stage it is at. The list is polled while one runs, so
 * the bar advances without opening the dossier.
 */
function ResearchProgressLine({ entry }: { entry: ResearchSummary }) {
  const t = useT(dossierMessages);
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

function RowDate({ date, now }: { date: string; now: number }) {
  return (
    <time dateTime={date} title={formatDate(date)}>
      <span className="print:hidden">{formatRelativeTime(date, now)}</span>
      <span className="hidden print:inline">{formatDate(date)}</span>
    </time>
  );
}

const ROW_CLASS =
  "group relative flex items-start gap-3 px-4 py-3.5 transition-colors hover:bg-accent/50 focus-within:bg-accent/50 sm:px-5";
const ROW_LINK_CLASS =
  "block rounded font-medium text-foreground after:absolute after:inset-0 after:content-[''] focus-visible:outline-hidden";
/**
 * The delete button shows on a pointer device when the row is hovered or
 * holds the focus (a keyboard reaches it by Tab), and always on a touch
 * screen, which has no hover.
 */
const DELETE_CLASS =
  "relative z-10 size-8 text-muted-foreground hover:bg-destructive/10 hover:text-destructive-text [@media(hover:hover)]:opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100";

/** A follow-up's indent under its dossier. */
const DEPTH_CLASS = ["", "pl-10 sm:pl-12", "pl-16 sm:pl-[4.75rem]"];

function RowChevron() {
  return (
    <ChevronRight
      className="size-4 text-muted-foreground/60 transition-transform duration-200 group-hover:translate-x-0.5 group-hover:text-foreground"
      aria-hidden
    />
  );
}

function ResearchRow({
  entry,
  depth,
  now,
  onDelete,
}: {
  entry: ResearchSummary;
  depth: number;
  now: number;
  onDelete: () => void;
}) {
  const t = useT(dossierMessages);
  const title = entry.title || entry.question;
  return (
    <li
      className={cn(
        ROW_CLASS,
        DEPTH_CLASS[Math.min(depth, DEPTH_CLASS.length - 1)],
        depth > 0 && "bg-muted/25",
      )}
      data-depth={depth}
    >
      <div className="min-w-0 flex-1">
        <Link to={routes.dossier(entry.id)} className={ROW_LINK_CLASS}>
          <span className="line-clamp-2 text-sm leading-snug">{title}</span>
        </Link>
        {entry.title && entry.title !== entry.question && (
          <p className="mt-0.5 line-clamp-1 text-xs text-muted-foreground">
            {entry.question}
          </p>
        )}
        <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground">
          <ResearchStatusBadge status={entry.status} />
          {entry.shared_by && (
            <Badge variant="muted">
              {t("sharedBy", { name: entry.shared_by })}
            </Badge>
          )}
          <RowDate date={entry.created_at} now={now} />
          {entry.parent != null && (
            <span className="inline-flex items-center gap-0.5">
              <CornerDownRight className="size-3" aria-hidden />{" "}
              {t("followUp")}
            </span>
          )}
        </div>
        {(entry.status === "pending" || entry.status === "running") && (
          <ResearchProgressLine entry={entry} />
        )}
      </div>
      <div className="flex shrink-0 items-center gap-0.5 self-center">
        {!entry.shared_by && (
          <Button
            variant="ghost"
            size="icon"
            onClick={onDelete}
            aria-label={t("deleteDossierNamed", { title })}
            className={DELETE_CLASS}
          >
            <Trash2 className="size-4" />
          </Button>
        )}
        <RowChevron />
      </div>
    </li>
  );
}

function AnalysisRow({
  project,
  now,
  onDelete,
  onRestart,
  restarting,
}: {
  project: ProjectListItem;
  now: number;
  onDelete: () => void;
  onRestart: () => void;
  restarting: boolean;
}) {
  const t = useT(dossierMessages);
  return (
    <li className={ROW_CLASS}>
      <div className="min-w-0 flex-1">
        {project.can_open_project ? (
          <Link to={project.project_url} className={ROW_LINK_CLASS}>
            <span className="line-clamp-2 text-sm leading-snug">
              {project.name}
            </span>
          </Link>
        ) : (
          <p className="line-clamp-2 text-sm font-medium leading-snug text-foreground">
            {project.name}
          </p>
        )}
        {project.query && (
          <p className="mt-0.5 line-clamp-1 font-mono text-xs text-muted-foreground">
            {project.query}
          </p>
        )}
        <div className="mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs text-muted-foreground">
          <ResearchStatusBadge
            status={
              project.is_finish
                ? "completed"
                : projectFailed(project)
                  ? "failed"
                  : "running"
            }
          />
          <Badge variant="outline" className="shrink-0">
            <FolderOpen className="size-3" aria-hidden />
            {t("corpusAnalysis")}
          </Badge>
          {project.is_shared && <Badge variant="muted">{t("shared")}</Badge>}
          {project.shared_by && (
            <Badge variant="muted">
              {t("sharedBy", { name: project.shared_by })}
            </Badge>
          )}
          <RowDate date={project.creation_date} now={now} />
          {project.is_finish && (
            <span className="tabular-nums">
              {t("decisionCount", { count: project.total_documents })}
            </span>
          )}
        </div>
        {!project.is_finish && (
          <div className="mt-2 max-w-md">
            <ProgressDisplay project={project} />
          </div>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-0.5 self-center">
        {project.can_restart && (
          <Button
            variant="ghost"
            size="icon"
            onClick={onRestart}
            disabled={restarting}
            aria-label={t("restartNamed", { title: project.name })}
            className="relative z-10 size-8 text-muted-foreground hover:text-foreground"
          >
            <RotateCcw className="size-4" />
          </Button>
        )}
        {project.can_delete && (
          <Button
            variant="ghost"
            size="icon"
            onClick={onDelete}
            aria-label={t("deleteDossierNamed", { title: project.name })}
            className={DELETE_CLASS}
          >
            <Trash2 className="size-4" />
          </Button>
        )}
        {project.can_open_project && <RowChevron />}
      </div>
    </li>
  );
}

/**
 * The lawyer's dossiers, newest first: their research (the server pages and
 * filters it, title or question, ignoring case and accents) and their corpus
 * analyses (filtered here, name or query), follow-ups under their dossier.
 * Running ones show their progress and refresh themselves. Delete asks
 * first. A part that fails to load keeps the other on screen.
 */
export function DossierList() {
  const t = useT(dossierMessages);
  const now = useNow();
  const headingId = useId();
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const [filter, setFilter] = useState("");
  const query = useDebounced(filter.trim(), FILTER_DEBOUNCE_MS);
  const list = useResearchList(query);
  const analyses = useAnalyses();
  const removeResearch = useDeleteResearch();
  const [pendingDelete, setPendingDelete] = useState<DossierRow | null>(null);

  const notifyError = (title: string) => (error: unknown) =>
    toast({
      variant: "destructive",
      title,
      description: errorMessage(error, t("pleaseRetry")),
    });
  const invalidateProjects = () => {
    void queryClient.invalidateQueries({ queryKey: ["running"] });
    void queryClient.invalidateQueries({ queryKey: ["historical"] });
  };
  const removeAnalysis = useMutation({
    mutationFn: (id: number) => deleteProject(apiUrls, id),
    onSuccess: invalidateProjects,
  });
  const restart = useMutation({
    mutationFn: (id: number) => restartRunningProject(apiUrls, id),
    onSuccess: () => {
      toast({ variant: "success", title: t("restartRequested") });
      invalidateProjects();
    },
    onError: notifyError(t("restartFailed")),
  });

  const entries = uniqueEntries(list.data?.pages ?? []);
  const matching = analyses.projects.filter(
    (project) => !query || analysisMatches(project, query),
  );
  const rows = mergeDossiers(entries, matching, Boolean(list.hasNextPage));
  const researchTotal = list.data?.pages[0]?.count ?? 0;
  const total = researchTotal + matching.length;
  // Shown rows may be the previous filter's while the new one loads.
  const filtering = list.isPlaceholderData;
  const remaining = Math.max(researchTotal - entries.length, 0);
  const loading = list.isLoading || (analyses.isLoading && !list.data);

  const deleting = removeResearch.isPending || removeAnalysis.isPending;
  const pendingTitle =
    pendingDelete?.kind === "research"
      ? pendingDelete.entry.title || pendingDelete.entry.question
      : (pendingDelete?.project.name ?? "");
  const confirmDelete = () => {
    if (!pendingDelete) return;
    const options = {
      onSuccess: () => {
        setPendingDelete(null);
        toast({ variant: "success", title: t("dossierDeleted") });
      },
      onError: notifyError(t("deleteFailed")),
    };
    if (pendingDelete.kind === "research") {
      removeResearch.mutate(pendingDelete.entry.id, options);
    } else {
      removeAnalysis.mutate(pendingDelete.project.id, options);
    }
  };

  return (
    <section aria-labelledby={headingId} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3 px-1">
        <h2
          id={headingId}
          className="flex items-center gap-2 text-sm font-semibold text-foreground"
        >
          {t("dossierCount", { count: total })}
        </h2>
        <div className="relative w-full sm:w-72">
          <Search
            className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <Input
            type="search"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            placeholder={t("filterDossiers")}
            aria-label={t("filterDossiersLabel")}
            className="h-9 pl-8"
          />
        </div>
      </div>

      {analyses.isError && list.data && (
        <Alert variant="warning">
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>{t("projectsFailed")}</span>
            <Button variant="outline" size="sm" onClick={analyses.refetch}>
              <RotateCcw className="size-3.5" /> {t("retry")}
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {list.pollError != null && list.data && (
        <LoadError
          variant="warning"
          title={t("progressStaleTitle")}
          error={list.pollError}
          retrying={list.isPollRetrying}
          onRetry={list.retryPoll}
        />
      )}

      {loading ? (
        <ul
          className="divide-y overflow-hidden rounded-2xl border bg-card shadow-soft"
          aria-label={t("loadingDossiers")}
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
          <AlertTitle>{t("dossiersUnavailable")}</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>{errorMessage(list.error, t("dossiersFailed"))}</span>
            <Button variant="outline" size="sm" onClick={() => list.refetch()}>
              <RotateCcw className="size-3.5" /> {t("retry")}
            </Button>
          </AlertDescription>
        </Alert>
      ) : rows.length === 0 && query ? (
        <EmptyState
          icon={SearchX}
          title={t("noDossierMatch", { query })}
          description={t("noMatchHint")}
          className="py-10"
        />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={FolderOpen}
          title={t("noDossiers")}
          description={t("noDossiersHint")}
          action={
            <Button asChild>
              <Link to={routes.newDossier()}>{t("navNewDossier")}</Link>
            </Button>
          }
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
            {rows.map((row) =>
              row.kind === "research" ? (
                <ResearchRow
                  key={row.key}
                  entry={row.entry}
                  depth={row.depth}
                  now={now}
                  onDelete={() => setPendingDelete(row)}
                />
              ) : (
                <AnalysisRow
                  key={row.key}
                  project={row.project}
                  now={now}
                  onDelete={() => setPendingDelete(row)}
                  onRestart={() => restart.mutate(row.project.id)}
                  restarting={restart.isPending}
                />
              ),
            )}
          </ul>
          {list.hasNextPage && (
            <div className="space-y-1 border-t px-4 py-2.5 text-center">
              {list.isFetchNextPageError && (
                <p className="text-xs text-destructive-text" role="alert">
                  {t("olderDossiersFailed")}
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
                {remaining > 0
                  ? t("olderDossiers", { count: remaining })
                  : ""}
              </Button>
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={pendingDelete !== null}
        title={t("deleteDossierTitle")}
        description={
          pendingDelete
            ? t(
                pendingDelete.kind === "research"
                  ? "deleteDossierBody"
                  : "deleteAnalysisBody",
                { title: pendingTitle },
              )
            : ""
        }
        confirmLabel={t("delete")}
        destructive
        loading={deleting}
        onCancel={() => setPendingDelete(null)}
        onConfirm={confirmDelete}
      />
    </section>
  );
}
