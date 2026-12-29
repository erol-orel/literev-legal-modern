import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  Check,
  ChevronRight,
  Download,
  FileText,
  FilePlus2,
  HelpCircle,
  Loader2,
  MessagesSquare,
  RotateCcw,
  Repeat,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import {
  Link,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router";

import { LoadError } from "@/components/common/load-error";
import { PageHeader } from "@/components/common/page-header";
import { DocumentTopic } from "@/components/project/document-topic";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { saveFile } from "@/hooks/use-download";
import { useToast } from "@/hooks/use-toast";
import {
  activateTableSelectionIteration,
  askSelectedTableDocuments,
  deleteTableSelectionIteration,
  exportTableSelection,
  fetchTableSelectionState,
  iterateTableSelection,
  resetTableSelection,
  selectionPayloadFrom,
  setAllTableSelection,
  updateTableSelection,
  verdictFromRow,
  type TableSelectionIteration,
  type SelectionFilter,
  type TableSelectionRow,
  type TableSelectionFilters,
  type Verdict,
} from "@/api/table-selection";
import { rich, type TextKey } from "@/i18n/catalog";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { errorMessage } from "@/lib/errors";
import { routes } from "@/lib/routes";
import { sanitizeHtml } from "@/lib/sanitize";
import { formatDate, formatDecimal, formatNumber } from "@/lib/utils";

type CorpusKey = TextKey<typeof corpusMessages>;

const DEFAULT_SORT = "es_score";

/** A positive integer from a route or query parameter, else `null`. */
function positiveInt(value: string | null | undefined): number | null {
  if (!value || !/^\d+$/.test(value)) return null;
  const number = Number(value);
  return number > 0 ? number : null;
}

/** Whether a selection URL names the page the browser shows. */
function isCurrentSelection(url: string, pathname: string, search: string) {
  const target = new URL(url, window.location.origin);
  const current = new URLSearchParams(search);
  const withSlash = (path: string) => (path.endsWith("/") ? path : `${path}/`);
  return (
    withSlash(target.pathname) === withSlash(pathname) &&
    ["iteration", "page", "sort"].every(
      (key) => target.searchParams.get(key) === current.get(key),
    )
  );
}

/**
 * The decisions of one refinement, to triage (yes / maybe / no), iterate on
 * their neighbours, export or question. The iteration, page and sort order
 * are in the query string (`routes.selection`).
 */
export function SelectionPage() {
  const t = useT(corpusMessages);
  const { api: apiUrls } = useAppContext();
  const { toast } = useToast();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const params = useParams();
  const [searchParams] = useSearchParams();

  const projectId = positiveInt(params.projectId)?.toString() ?? null;
  const refinementId = positiveInt(params.refinementId)?.toString() ?? null;
  const iterationId = positiveInt(searchParams.get("iteration"));
  const page = positiveInt(searchParams.get("page")) ?? 1;
  const orderBy = searchParams.get("sort") || DEFAULT_SORT;

  const [verdicts, setVerdicts] = useState<Record<number, Verdict>>({});
  const [sortSelection, setSortSelection] = useState(orderBy);
  const [seededRows, setSeededRows] = useState<TableSelectionRow[] | null>(null);
  const [seededSort, setSeededSort] = useState<string | undefined>();

  const stateQuery = useQuery({
    queryKey: ["tableselect", projectId, refinementId, iterationId, page, orderBy],
    queryFn: () =>
      fetchTableSelectionState(apiUrls, {
        projectId: projectId as string,
        refinementId: refinementId as string,
        iterationId,
        page,
        orderBy,
      }),
    enabled: Boolean(projectId && refinementId),
    // Verdicts are saved as each page is left, and iterations change on the
    // server: a page kept in the cache would come back with its old verdicts
    // (and save them again on leaving), or reopen the old iteration.
    staleTime: 0,
    gcTime: 0,
    // Poll while the backend recomputes results for a new filter/iteration,
    // until a request fails.
    refetchInterval: (query) =>
      query.state.status !== "error" && query.state.data?.processing_filters
        ? 1300
        : false,
  });

  const data = stateQuery.data;
  const rows = useMemo(() => data?.table.rows ?? [], [data?.table.rows]);

  // The canonical URL wins: the backend resolves the active iteration/page.
  useEffect(() => {
    if (
      data?.canonical_url &&
      !isCurrentSelection(data.canonical_url, location.pathname, location.search)
    ) {
      navigate(data.canonical_url, { replace: true });
    }
  }, [data?.canonical_url, location.pathname, location.search, navigate]);

  // Seed the tri-state control from each freshly loaded page of rows, and the
  // sort control from the order the backend applied.
  if (rows !== seededRows) {
    setSeededRows(rows);
    setVerdicts(
      Object.fromEntries(rows.map((row) => [row.id, verdictFromRow(row)])),
    );
  }
  const appliedSort = data?.table.sort_by;
  if (appliedSort && appliedSort !== seededSort) {
    setSeededSort(appliedSort);
    setSortSelection(appliedSort);
  }

  useDocumentTitle(
    data?.project.name
      ? t("selectionOf", { name: data.project.name })
      : t("selection"),
  );

  const currentSelection = useMemo(
    () => selectionPayloadFrom(verdicts),
    [verdicts],
  );

  const notifyError = (title: CorpusKey) => (error: unknown) =>
    toast({
      variant: "destructive",
      title: t(title),
      description: errorMessage(error, t("unexpectedError")),
    });

  /** Read this page again and show its verdicts as the server has them. */
  const reload = async () => {
    await queryClient.invalidateQueries({ queryKey: ["tableselect"] });
    setSeededRows(null);
  };
  /** Verdicts chosen on this page that the server does not have yet. */
  const unsaved = rows.some(
    (row) => (verdicts[row.id] ?? "maybe") !== verdictFromRow(row),
  );

  function buildPath(nextPage: number, nextOrderBy: string): string {
    const selection = routes.selection(projectId as string, refinementId as string);
    if (!data?.current_iteration_id) return selection;
    return routes.selection(projectId as string, refinementId as string, {
      iteration: data.current_iteration_id,
      page: nextPage,
      sort: nextOrderBy,
    });
  }

  /** Persist the current page's verdicts before leaving it. */
  async function syncCurrentPage() {
    if (!data?.current_iteration_id) return;
    await updateTableSelection(apiUrls, {
      projectId: projectId as string,
      refinementId: refinementId as string,
      iterationId: data.current_iteration_id,
      selection: currentSelection,
    });
  }

  const navigatePage = useMutation({
    mutationFn: async (args: { page: number; orderBy: string }) => {
      await syncCurrentPage();
      return buildPath(args.page, args.orderBy);
    },
    onSuccess: (path) => navigate(path),
    onError: notifyError("pageUpdateFailed"),
  });

  const leave = useMutation({
    mutationFn: syncCurrentPage,
    onSuccess: () => navigate(routes.project(projectId as string)),
    onError: notifyError("pageUpdateFailed"),
  });

  const checkAll = useMutation({
    // check-all only supports bulk "yes"/"maybe" (no bulk "no").
    mutationFn: (mode: Exclude<Verdict, "no">) =>
      setAllTableSelection(apiUrls, {
        projectId: projectId as string,
        refinementId: refinementId as string,
        iterationId: data?.current_iteration_id ?? null,
        mode,
      }),
    onSuccess: () => {
      toast({
        variant: "success",
        title: t("selectionUpdated"),
      });
      return reload();
    },
    onError: notifyError("selectionUpdateFailed"),
  });

  const activate = useMutation({
    mutationFn: async (target: number) => {
      if (unsaved) await syncCurrentPage();
      return activateTableSelectionIteration(apiUrls, {
        projectId: projectId as string,
        refinementId: refinementId as string,
        iterationId: target,
        orderBy: data?.table.sort_by,
      });
    },
    onSuccess: (result) => navigate(result.url),
    onError: notifyError("iterationOpenFailed"),
  });

  const removeIteration = useMutation({
    mutationFn: (target: number) =>
      deleteTableSelectionIteration(apiUrls, {
        projectId: projectId as string,
        refinementId: refinementId as string,
        iterationId: target,
        orderBy: data?.table.sort_by,
      }),
    onSuccess: (result) => {
      toast({
        variant: "success",
        title: t("iterationRemoved"),
      });
      navigate(result.url);
    },
    onError: notifyError("iterationRemoveFailed"),
  });

  const iterate = useMutation({
    mutationFn: () =>
      iterateTableSelection(apiUrls, {
        projectId: projectId as string,
        refinementId: refinementId as string,
        iterationId: data?.current_iteration_id ?? null,
        selection: currentSelection,
      }),
    onSuccess: (result) => navigate(result.url),
    onError: notifyError("iterateFailed"),
  });

  const reset = useMutation({
    mutationFn: () =>
      resetTableSelection(apiUrls, {
        projectId: projectId as string,
        refinementId: refinementId as string,
      }),
    onSuccess: (result) => navigate(result.url),
    onError: notifyError("resetFailed"),
  });

  const askSelected = useMutation({
    mutationFn: () =>
      askSelectedTableDocuments(apiUrls, {
        projectId: projectId as string,
        refinementId: refinementId as string,
        iterationId: data?.current_iteration_id ?? null,
        selection: currentSelection,
      }),
    onSuccess: (result) => {
      // The question goes to this selection, never to the one before.
      queryClient.removeQueries({ queryKey: ["rag-context", projectId] });
      navigate(result.url);
    },
    onError: notifyError("prepareQuestionsFailed"),
  });

  const exportCsv = useMutation({
    mutationFn: () =>
      exportTableSelection(apiUrls, {
        projectId: projectId as string,
        refinementId: refinementId as string,
        iterationId: data?.current_iteration_id ?? null,
        selection: currentSelection,
      }),
    onSuccess: (file) => saveFile(file, "selected_documents_literev.csv"),
    onError: notifyError("exportFailed"),
  });

  const busy =
    navigatePage.isPending ||
    leave.isPending ||
    checkAll.isPending ||
    activate.isPending ||
    removeIteration.isPending ||
    iterate.isPending ||
    reset.isPending ||
    askSelected.isPending ||
    exportCsv.isPending;

  if (!projectId || !refinementId) {
    return (
      <>
        <PageHeader title={t("resultsTable")} />
        <Alert variant="destructive">
          <AlertTitle>{t("invalidLink")}</AlertTitle>
          <AlertDescription>{t("invalidSelectionLink")}</AlertDescription>
        </Alert>
      </>
    );
  }

  if (stateQuery.isLoading) {
    return (
      <>
        <PageHeader title={t("resultsTable")} />
        <div className="space-y-4">
          <Skeleton className="h-40 w-full" />
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-44 w-full" />
          ))}
        </div>
      </>
    );
  }

  const loadError = stateQuery.isError && (
    <LoadError
      title={t("resultsLoadFailed")}
      error={stateQuery.error}
      retrying={stateQuery.isFetching}
      onRetry={() => void stateQuery.refetch()}
    />
  );
  if (!data) {
    return (
      <>
        <PageHeader title={t("resultsTable")} />
        {loadError}
      </>
    );
  }

  const { project, counts, table } = data;

  const actionBar = (
    <div className="flex flex-wrap items-center gap-2">
      <Button asChild variant="outline" size="sm">
        <Link
          to={routes.project(projectId)}
          onClick={(event) => {
            // The verdicts are saved first; a new tab leaves this one open.
            if (!unsaved || event.ctrlKey || event.metaKey || event.shiftKey)
              return;
            event.preventDefault();
            if (!leave.isPending) leave.mutate();
          }}
        >
          <ArrowLeft className="size-4" /> {t("backToProject")}
        </Link>
      </Button>
      {project.can_iterate && (
        <Button
          variant="secondary"
          size="sm"
          onClick={() => iterate.mutate()}
          disabled={busy}
        >
          {iterate.isPending ? <Spinner className="size-4" /> : <Repeat className="size-4" />}
          {t("iterate")}
        </Button>
      )}
      <Button
        variant="ghost"
        size="sm"
        onClick={() => reset.mutate()}
        disabled={busy}
      >
        {reset.isPending ? <Spinner className="size-4" /> : <RotateCcw className="size-4" />}
        {t("reset")}
      </Button>
      <Button
        variant="outline"
        size="sm"
        onClick={() => exportCsv.mutate()}
        disabled={busy}
      >
        {exportCsv.isPending ? <Spinner className="size-4" /> : <Download className="size-4" />}
        {t("exportSelected")}
      </Button>
      <Button size="sm" onClick={() => askSelected.mutate()} disabled={busy}>
        {askSelected.isPending ? (
          <Spinner className="size-4" />
        ) : (
          <MessagesSquare className="size-4" />
        )}
        {t("askSelected")}
      </Button>
    </div>
  );

  return (
    <>
      <PageHeader
        title={t("resultsTable")}
        description={t("resultsDescription")}
        actions={actionBar}
      />

      {loadError && <div className="mb-6">{loadError}</div>}

      {data.processing_filters ? (
        <Card>
          <CardContent className="flex items-center justify-center gap-3 py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin text-primary-text" />
            <span className="text-sm">{t("processingResults")}</span>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-6">
          <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
            <ProjectDetails project={project} />
            <SelectionSummary
              counts={counts}
              filters={data.filters}
              busy={busy}
              onCheckAll={(mode) => checkAll.mutate(mode)}
            />
          </div>

          <IterationTrail
            iterations={data.iterations}
            busy={busy}
            onActivate={(id) => activate.mutate(id)}
            onDelete={(id) => removeIteration.mutate(id)}
          />

          <TableToolbar
            sortValue={sortSelection}
            sortOptions={table.sort_options}
            currentPage={table.current_page}
            totalPages={table.total_pages}
            busy={busy}
            onSortChange={setSortSelection}
            onApply={() => navigatePage.mutate({ page: 1, orderBy: sortSelection })}
          />

          <PaginationControls
            currentPage={table.current_page}
            totalPages={table.total_pages}
            busy={busy}
            onNavigate={(nextPage) =>
              navigatePage.mutate({ page: nextPage, orderBy: table.sort_by })
            }
          />

          {rows.length === 0 ? (
            <Card>
              <CardContent className="py-12 text-center text-sm text-muted-foreground">
                {t("noDocumentsOnPage")}
              </CardContent>
            </Card>
          ) : (
            <div className="space-y-4">
              {rows.map((row) => (
                <DocumentRow
                  key={row.id}
                  row={row}
                  verdict={verdicts[row.id] ?? "maybe"}
                  hasEsScores={table.has_es_scores}
                  hasHdbscanScores={table.has_hdbscan_scores}
                  onVerdict={(value) =>
                    setVerdicts((prev) => ({ ...prev, [row.id]: value }))
                  }
                />
              ))}
            </div>
          )}

          <PaginationControls
            currentPage={table.current_page}
            totalPages={table.total_pages}
            busy={busy}
            onNavigate={(nextPage) =>
              navigatePage.mutate({ page: nextPage, orderBy: table.sort_by })
            }
          />

          <Card>
            <CardContent className="flex items-center justify-between gap-3 py-4">
              <p className="text-sm text-muted-foreground">
                {t("documentsChecked")}{" "}
                <span className="font-semibold text-foreground">
                  {formatNumber(counts.chosen ?? 0)}
                </span>
              </p>
              {actionBar}
            </CardContent>
          </Card>
        </div>
      )}
    </>
  );
}

function ProjectDetails({
  project,
}: {
  project: {
    name: string;
    creation_date: string;
    query: string;
    range_begin_date: string;
    range_end_date: string;
    processed_documents: number;
  };
}) {
  const t = useT(corpusMessages);
  const rows: [string, React.ReactNode][] = [
    [t("project"), project.name],
    [t("created"), formatDate(project.creation_date)],
    [t("query"), project.query],
    [
      t("dateRange"),
      `${formatDate(project.range_begin_date)} → ${formatDate(project.range_end_date)}`,
    ],
    [t("documents"), formatNumber(project.processed_documents)],
  ];

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">{t("details")}</CardTitle>
      </CardHeader>
      <CardContent>
        <dl className="divide-y text-sm">
          {rows.map(([label, value]) => (
            <div key={label} className="grid grid-cols-3 gap-2 py-2">
              <dt className="font-medium text-muted-foreground">{label}</dt>
              <dd className="col-span-2 wrap-break-word text-foreground">{value}</dd>
            </div>
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}

function SelectionSummary({
  counts,
  filters,
  busy,
  onCheckAll,
}: {
  counts: { initial?: number; neighbour?: number; chosen?: number };
  filters?: TableSelectionFilters;
  busy: boolean;
  onCheckAll: (mode: Exclude<Verdict, "no">) => void;
}) {
  const t = useT(corpusMessages);
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">{t("selection")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        <div className="grid grid-cols-3 gap-2 text-center">
          <SummaryStat label={t("initial")} value={counts.initial ?? 0} />
          <SummaryStat
            label={t("newNeighbours")}
            value={counts.neighbour ?? 0}
          />
          <SummaryStat label={t("checked")} value={counts.chosen ?? 0} />
        </div>

        {filters &&
          (filters.groups.length > 0 || filters.excluded.length > 0) && (
            <div className="space-y-2 rounded-md border bg-muted/30 p-3 text-xs">
              {filters.groups.length > 0 && (
                <div>
                  <p className="font-medium text-muted-foreground">
                    {t("refinementCriteria")}
                  </p>
                  <ul className="space-y-1">
                    {filters.groups.map((group, index) => (
                      <li key={index}>
                        {index > 0 && (
                          <span className="mr-1 font-medium text-muted-foreground">
                            {t("or")}
                          </span>
                        )}
                        <CriteriaList criteria={group} joiner="and" />
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {filters.excluded.length > 0 && (
                <div>
                  <p className="font-medium text-muted-foreground">{t("excluded")}</p>
                  <CriteriaList criteria={filters.excluded} joiner="or" />
                </div>
              )}
            </div>
          )}

        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => onCheckAll("yes")}
            disabled={busy}
          >
            <Check className="size-4 text-success" /> {t("allToYes")}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => onCheckAll("maybe")}
            disabled={busy}
          >
            <HelpCircle className="size-4 text-muted-foreground" />{" "}
            {t("allToMaybe")}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function SummaryStat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-md border bg-card p-2">
      <p className="text-lg font-semibold text-foreground">{formatNumber(value)}</p>
      <p className="text-xs text-muted-foreground">{label}</p>
    </div>
  );
}

/** Criteria joined by « and » (one group) or « or » (the excluded ones). */
function CriteriaList({
  criteria,
  joiner,
}: {
  criteria: SelectionFilter[];
  joiner: "and" | "or";
}) {
  const t = useT(corpusMessages);
  return (
    <span className="text-foreground">
      {criteria.map((criterion, index) => (
        <span key={`${criterion.label}-${criterion.value}-${index}`}>
          {index > 0 && (
            <span className="text-muted-foreground"> {t(joiner)} </span>
          )}
          <span className="text-muted-foreground">{criterion.label}:</span>{" "}
          <span title={criterion.hint || undefined}>{criterion.value}</span>
        </span>
      ))}
    </span>
  );
}

function IterationTrail({
  iterations,
  busy,
  onActivate,
  onDelete,
}: {
  iterations: TableSelectionIteration[];
  busy: boolean;
  onActivate: (id: number) => void;
  onDelete: (id: number) => void;
}) {
  const t = useT(corpusMessages);
  if (!iterations.length) return null;

  return (
    <div className="flex flex-wrap items-center gap-2">
      {iterations.map((iteration) => {
        const canDelete = !iteration.is_parent && !iteration.is_root;
        const name = t("stepName", {
          step: iteration.step,
          count: iteration.documents,
        });
        return (
          <div key={iteration.id} className="flex items-center gap-1">
            {iteration.is_active ? (
              <Badge variant="default" className="px-3 py-1">
                {name}
              </Badge>
            ) : (
              <Button
                variant="outline"
                size="sm"
                onClick={() => onActivate(iteration.id)}
                disabled={busy}
              >
                {name}
              </Button>
            )}
            {canDelete && (
              <Button
                variant="ghost"
                size="icon"
                className="size-7 text-destructive-text hover:bg-destructive/10 hover:text-destructive-text"
                onClick={() => onDelete(iteration.id)}
                disabled={busy}
                aria-label={t("deleteNamed", { name })}
              >
                <X className="size-3.5" />
              </Button>
            )}
            {iteration.is_parent && (
              <ChevronRight className="size-4 text-muted-foreground" />
            )}
          </div>
        );
      })}
    </div>
  );
}

function TableToolbar({
  sortValue,
  sortOptions,
  currentPage,
  totalPages,
  busy,
  onSortChange,
  onApply,
}: {
  sortValue: string;
  sortOptions: { value: string; label: string }[];
  currentPage: number;
  totalPages: number;
  busy: boolean;
  onSortChange: (value: string) => void;
  onApply: () => void;
}) {
  const t = useT(corpusMessages);
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex items-center gap-2">
        <span className="text-sm font-medium text-muted-foreground">
          {t("sortBy")}
        </span>
        <Select value={sortValue} onValueChange={onSortChange}>
          <SelectTrigger className="w-56">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {sortOptions.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                {option.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button size="sm" onClick={onApply} disabled={busy}>
          {t("apply")}
        </Button>
      </div>
      <p className="text-sm text-muted-foreground">
        {rich(t("pageOf", { pages: totalPages }), {
          page: (
            <span className="font-semibold text-foreground">
              {formatNumber(currentPage)}
            </span>
          ),
        })}
      </p>
    </div>
  );
}

function PaginationControls({
  currentPage,
  totalPages,
  busy,
  onNavigate,
}: {
  currentPage: number;
  totalPages: number;
  busy: boolean;
  onNavigate: (page: number) => void;
}) {
  const t = useT(corpusMessages);
  if (totalPages <= 1) return null;

  return (
    <div className="flex items-center justify-between">
      <Button
        variant="outline"
        size="sm"
        onClick={() => onNavigate(currentPage - 1)}
        disabled={busy || currentPage <= 1}
      >
        {t("previous")}
      </Button>
      <Button
        variant="outline"
        size="sm"
        onClick={() => onNavigate(currentPage + 1)}
        disabled={busy || currentPage >= totalPages}
      >
        {t("next")}
      </Button>
    </div>
  );
}

const VERDICT_OPTIONS: {
  value: Verdict;
  label: CorpusKey;
  icon: typeof Check;
  activeClass: string;
}[] = [
  { value: "yes", label: "yes", icon: Check, activeClass: "bg-success text-white" },
  {
    value: "maybe",
    label: "maybe",
    icon: HelpCircle,
    activeClass: "bg-secondary text-secondary-foreground",
  },
  { value: "no", label: "no", icon: X, activeClass: "bg-destructive text-white" },
];

function VerdictSelector({
  value,
  documentId,
  onChange,
}: {
  value: Verdict;
  documentId: number;
  onChange: (value: Verdict) => void;
}) {
  const t = useT(corpusMessages);
  return (
    <div
      role="radiogroup"
      aria-label={t("documentVerdict")}
      className="grid grid-cols-3 gap-1 rounded-lg border bg-muted/40 p-1 sm:grid-cols-1"
    >
      {VERDICT_OPTIONS.map((option) => {
        const active = value === option.value;
        const Icon = option.icon;
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={active}
            id={`verdict-${option.value}-${documentId}`}
            onClick={() => onChange(option.value)}
            className={`inline-flex items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-sm font-medium transition-colors focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring ${
              active
                ? option.activeClass
                : "text-muted-foreground hover:bg-background hover:text-foreground"
            }`}
          >
            <Icon className="size-4" />
            {t(option.label)}
          </button>
        );
      })}
    </div>
  );
}

function DocumentRow({
  row,
  verdict,
  hasEsScores,
  hasHdbscanScores,
  onVerdict,
}: {
  row: TableSelectionRow;
  verdict: Verdict;
  hasEsScores: boolean;
  hasHdbscanScores: boolean;
  onVerdict: (value: Verdict) => void;
}) {
  const t = useT(corpusMessages);
  return (
    <Card>
      <CardContent className="grid gap-4 p-5 sm:grid-cols-[10rem_1fr]">
        <VerdictSelector
          value={verdict}
          documentId={row.id}
          onChange={onVerdict}
        />

        <div className="min-w-0 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              {hasEsScores && row.es_score !== undefined && (
                <Badge variant="secondary">
                  {t("queryRelevance", {
                    score: formatDecimal(Number(row.es_score), 2),
                  })}
                </Badge>
              )}
              {row.is_initial === false && (
                <Badge variant="warning">
                  <FilePlus2 className="size-3.5" /> {t("newNeighbour")}
                </Badge>
              )}
            </div>
            <Button asChild variant="outline" size="sm">
              <Link to={row.content_url}>
                <FileText className="size-4" />
                {row.procedure_type || t("openDocument")}
              </Link>
            </Button>
          </div>

          <div className="text-sm text-foreground">
            <span className="font-semibold">{row.decision_type || "—"}</span>
            {row.decision_date ? `, ${formatDate(row.decision_date)}` : ""}
            {"  "}
            <span className="text-muted-foreground">{t("resultLabel")}</span>{" "}
            {row.result || "—"}
          </div>

          <div className="text-sm">
            <span className="font-semibold text-muted-foreground">
              {t("normsLabel")}
            </span>{" "}
            {row.standards || "—"}
          </div>

          <div className="text-sm">
            <span className="font-semibold text-muted-foreground">
              {t("excerptLabel")}
            </span>{" "}
            {/* Server-rendered excerpt, sanitized before injection. */}
            <span
              className="text-foreground/90"
              dangerouslySetInnerHTML={{
                __html: sanitizeHtml(`${row.sample_document || ""} …`),
              }}
            />
          </div>

          {hasHdbscanScores && (
            <DocumentTopic
              topic={row.topic}
              keywords={row.topic_keywords}
              color={row.color}
              score={row.hdbscan_score}
            />
          )}
        </div>
      </CardContent>
    </Card>
  );
}
