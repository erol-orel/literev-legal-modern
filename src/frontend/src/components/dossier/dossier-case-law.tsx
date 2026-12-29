import { useQueryClient } from "@tanstack/react-query";
import {
  Ban,
  BookOpenCheck,
  FileText,
  Map as MapIcon,
  RefreshCw,
  Scale,
  Search,
  X,
} from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { isOverviewRedirect } from "@/api/project-overview";
import {
  DECISION_LINK_STATE,
  decisionPath,
  isResearchActive,
  useRerunWithSelection,
  researchKeys,
  useStartAnalysis,
  type CourtLevel,
  type Research,
  type ResearchMemo,
} from "@/api/research";
import {
  ProjectOverviewPanel,
  ProjectOverviewSkeleton,
} from "@/components/project/project-overview-panel";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { KeywordAnalysis } from "@/components/dossier/keyword-analysis";
import {
  type DecisionChoice,
  useDecisionChoices,
} from "@/hooks/use-decision-choices";
import { useOpenAsk } from "@/hooks/use-open-ask";
import { useProjectOverview } from "@/hooks/use-project-overview";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";
import { LoadError } from "@/components/common/load-error";
import { SelectionNotFound } from "@/components/dossier/lawyer-selection";
import { StartError } from "@/components/research/start-error";
import { projectFailed } from "@/lib/project-steps";
import { errorMessage } from "@/lib/errors";
import { routes } from "@/lib/routes";
import { themeColours } from "@/lib/theme-colours";
import { cn } from "@/lib/utils";
import {
  caseLawRows,
  countBy,
  previewRows,
  filterCaseLaw,
  NO_FILTERS,
  type CaseLawFilters,
  type CaseLawRow,
} from "@/lib/found-decisions";
import { formatMemoDate, memoLabels } from "@/lib/research-labels";
import { courtWithCanton, holdingLine } from "@/lib/research-memo";

/** Rows shown at first, and added by « Afficher plus ». */
const PAGE = 50;

const LEVEL_ORDER: CourtLevel[] = [
  "federal",
  "cantonal",
  "international",
  "administrative",
  "arbitration",
];

const LEVEL_KEYS = {
  federal: "levelFederal",
  cantonal: "levelCantonal",
  international: "levelInternational",
  administrative: "levelAdministrative",
  arbitration: "levelArbitration",
} as const;

/**
 * « Décisions »: every decision the searches found, filterable by level,
 * what the memo did with it, issue and words.
 */
export function DossierDecisions({ research }: { research: Research }) {
  const t = useT(dossierMessages);
  const memo = research.result;
  const preview = research.preview;
  const memoRows = useMemo(() => (memo ? caseLawRows(memo) : null), [memo]);
  const runningRows = useMemo(
    () => (!memo && preview?.found.length ? previewRows(preview) : null),
    [memo, preview],
  );
  if (memo && memoRows) {
    return (
      <DecisionList
        rows={memoRows}
        issues={memo.issues}
        language={memo.language}
        research={research}
      />
    );
  }
  if (preview && runningRows) {
    return (
      <DecisionList
        rows={runningRows}
        issues={preview.issues}
        language={preview.language}
        research={research}
        provisional
      />
    );
  }
  return (
    <EmptyState
      icon={Scale}
      title={t(
        isResearchActive(research.status) ? "caseLawWaiting" : "noMemoTitle",
      )}
      className="py-10"
    />
  );
}

/**
 * « Thèmes »: the corpus analysis of the research's decisions, started on
 * its own once the memo is stored (by hand for a research of before): its
 * preparation, then its figures, theme map, themes and refinements.
 */
export function DossierThemes({ research }: { research: Research }) {
  const t = useT(dossierMessages);
  const memo = research.result;
  if (!memo) {
    return (
      <EmptyState
        icon={MapIcon}
        title={t(
          isResearchActive(research.status) ? "themesWaiting" : "noMemoTitle",
        )}
        className="py-10"
      />
    );
  }
  return <AnalysisSection research={research} memo={memo} />;
}

function AnalysisSection({
  research,
  memo,
}: {
  research: Research;
  memo: ResearchMemo;
}) {
  const t = useT(dossierMessages);
  // « Nouvelle analyse » over one there is: choose again, then replace it.
  const [choosing, setChoosing] = useState(false);
  const analysis = research.analysis;
  if (analysis && !choosing) {
    return (
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="min-w-0 text-sm text-muted-foreground">
            {analysis.mode === "keywords" && (
              <>
                {t("analysisOfQuery")}{" "}
                <code className="wrap-break-word rounded bg-muted px-1.5 py-0.5 font-mono text-xs text-foreground">
                  {analysis.query}
                </code>
              </>
            )}
          </p>
          {/* Replacing deletes the analysis: the owner's alone (ADR 0011). */}
          {!research.shared_by && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setChoosing(true)}
            >
              <RefreshCw aria-hidden /> {t("analysisNew")}
            </Button>
          )}
        </div>
        <AnalysisOverview
          projectId={String(analysis.project_id)}
          research={research}
        />
      </div>
    );
  }
  return (
    <AnalysisStart
      key={analysis?.project_id ?? "none"}
      research={research}
      memo={memo}
      replace={analysis != null}
      onCancel={analysis ? () => setChoosing(false) : undefined}
      onStarted={() => setChoosing(false)}
    />
  );
}

/**
 * The themes being prepared (while the decisions are collected, then
 * grouped), then the map, themes and refinements, where decisions can be
 * marked « À lire » or « Écarter » as in « Décisions » (the same choices).
 */
function AnalysisOverview({
  projectId,
  research,
}: {
  projectId: string;
  research: Research;
}) {
  const t = useT(dossierMessages);
  const queryClient = useQueryClient();
  const restart = useStartAnalysis(research.id);
  const overview = useProjectOverview(projectId);
  const openAsk = useOpenAsk("answer");
  const choices = useDecisionChoices(research.id, research.options);
  const [searchParams, setSearchParams] = useSearchParams();
  const showDecisions = (clusterId: number) => {
    const next = new URLSearchParams(searchParams);
    next.set("tab", "decisions");
    next.set("theme", String(clusterId));
    setSearchParams(next);
    window.scrollTo({ top: 0, left: 0 });
  };
  const data =
    overview.data && !isOverviewRedirect(overview.data) ? overview.data : null;
  if (data && projectFailed(data.project)) {
    // Started again, the analysis is another project, which the research in
    // the cache then names.
    return (
      <LoadError
        title={t("themesFailedTitle")}
        error={restart.error}
        retryLabel={t("themesRestart")}
        retrying={restart.isPending}
        onRetry={() => restart.mutate({})}
      >
        {restart.error == null ? t("themesFailedBody") : undefined}
      </LoadError>
    );
  }
  const loadError = overview.isError && (
    <LoadError
      title={t(data ? "progressStaleTitle" : "themesLoadFailed")}
      variant={data ? "warning" : "destructive"}
      error={overview.error}
      retrying={overview.isFetching}
      onRetry={() => {
        // The project may have been replaced: the research says by which.
        void queryClient.invalidateQueries({
          queryKey: researchKeys.detail(research.id),
        });
        void overview.refetch();
      }}
    />
  );
  if (loadError && !data) return loadError;
  if (data?.project.is_finish) {
    return (
      <div className="space-y-6">
        <ProjectOverviewPanel
          projectId={projectId}
          overview={data}
          onAsk={openAsk}
          choices={choices}
          onShowDecisions={showDecisions}
        />
        <SelectionBar research={research} choices={choices} />
      </div>
    );
  }
  return (
    <div className="space-y-6">
      {loadError || <ThemesPreparing />}
      {data ? (
        <ProjectOverviewPanel projectId={projectId} overview={data} />
      ) : (
        <ProjectOverviewSkeleton />
      )}
    </div>
  );
}

function ThemesPreparing() {
  const t = useT(dossierMessages);
  return (
    <Card className="border-primary/25 bg-primary/[0.03]">
      <CardContent role="status" className="flex items-start gap-3 py-4">
        <Spinner className="mt-0.5 size-5 shrink-0 text-primary-text" />
        <div className="space-y-1">
          <p className="text-sm font-medium text-foreground">
            {t("themesPreparingTitle")}
          </p>
          <p className="text-sm text-muted-foreground">
            {t("themesPreparingBody")}
          </p>
        </div>
      </CardContent>
    </Card>
  );
}

/**
 * What the analysis does, and how to start it: the decisions the research
 * found, or a keyword query of the lawyer's own.
 */
function AnalysisStart({
  research,
  memo,
  replace,
  onCancel,
  onStarted,
}: {
  research: Research;
  memo: ResearchMemo;
  replace: boolean;
  onCancel?: () => void;
  onStarted: () => void;
}) {
  const t = useT(dossierMessages);
  const start = useStartAnalysis(research.id);
  const [byKeywords, setByKeywords] = useState(false);
  const count = caseLawRows(memo).length;
  const ready = research.status === "completed";
  const tooFew = count < 2;
  const conflict =
    start.error instanceof ApiError && start.error.status === 409;

  if (byKeywords) {
    return (
      <KeywordAnalysis
        research={research}
        replace={replace}
        onCancel={() => setByKeywords(false)}
        onStarted={onStarted}
      />
    );
  }
  return (
    <Card className="border-primary/25 bg-primary/[0.03]">
      <CardContent className="flex flex-col gap-4 py-5 sm:flex-row sm:items-center">
        <MapIcon
          className="hidden size-8 shrink-0 text-primary-text sm:block"
          aria-hidden
        />
        <div className="min-w-0 flex-1 space-y-1">
          <h2 className="text-base font-semibold text-foreground">
            {t("analysisTitle")}
          </h2>
          <p className="text-sm text-muted-foreground">
            {!ready ? t("analysisNotReady") : t("analysisStartBody", { count })}
          </p>
          {replace && (
            <p className="text-sm text-muted-foreground">
              {t("analysisReplaceWarning")}
            </p>
          )}
          {start.error != null && (
            <p className="text-sm font-medium text-destructive-text">
              {conflict
                ? t("analysisTooFew")
                : errorMessage(start.error, t("analysisStartFailed"))}
            </p>
          )}
        </div>
        {ready && (
          <div className="flex shrink-0 flex-col gap-2 self-start sm:self-center">
            {!tooFew && (
              <Button
                disabled={start.isPending}
                onClick={() =>
                  start.mutate({ replace }, { onSuccess: onStarted })
                }
              >
                {start.isPending ? (
                  <Spinner className="size-4 text-primary-foreground" />
                ) : (
                  <MapIcon aria-hidden />
                )}
                {t("analysisFound", { count })}
              </Button>
            )}
            <Button variant="outline" onClick={() => setByKeywords(true)}>
              <Search aria-hidden /> {t("analysisByKeywords")}
            </Button>
            {onCancel && (
              <Button variant="ghost" onClick={onCancel}>
                {t("cancel")}
              </Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function DecisionList({
  rows,
  issues: allIssues,
  language,
  research,
  provisional = false,
}: {
  rows: CaseLawRow[];
  issues: { id: string; question: string }[];
  language: string;
  research: Research;
  /** The research still runs: the list grows as decisions are read. */
  provisional?: boolean;
}) {
  const t = useT(dossierMessages);
  const choices = useDecisionChoices(research.id, research.options);
  const [filters, setFilters] = useState<CaseLawFilters>(NO_FILTERS);
  const [shown, setShown] = useState(PAGE);
  const update = (patch: Partial<CaseLawFilters>) => {
    setFilters((current) => ({ ...current, ...patch }));
    setShown(PAGE);
  };
  // « Voir ses décisions » of a theme: `?theme=<cluster id>`.
  const [searchParams, setSearchParams] = useSearchParams();
  const overview = useProjectOverview(research.analysis?.project_id ?? null);
  const themes =
    overview.data &&
    !isOverviewRedirect(overview.data) &&
    overview.data.project.is_finish &&
    !overview.data.no_clusters
      ? overview.data
      : null;
  const themeOf = useMemo(
    () =>
      new Map(
        (themes?.map ?? []).map((point) => [
          `${point.source}|${point.record_key}`,
          point.cluster_id,
        ]),
      ),
    [themes],
  );
  const colours = useMemo(
    () => themeColours(themes?.cluster_summaries ?? []),
    [themes],
  );
  const themeParam = Number(searchParams.get("theme"));
  const theme =
    themes &&
    themes.cluster_summaries.some((item) => item.cluster_id === themeParam)
      ? themeParam
      : null;
  const setTheme = (value: number | null) => {
    const next = new URLSearchParams(searchParams);
    if (value === null) next.delete("theme");
    else next.set("theme", String(value));
    setSearchParams(next, { replace: true });
    setShown(PAGE);
  };
  const kept = useMemo(() => {
    const matching = filterCaseLaw(rows, filters);
    return theme === null
      ? matching
      : matching.filter(
          (row) => themeOf.get(`${row.source}|${row.record_key}`) === theme,
        );
  }, [rows, filters, theme, themeOf]);
  const levels = useMemo(() => countBy(rows, (row) => row.level), [rows]);
  const statuses = useMemo(
    () => ({
      cited: rows.filter((row) => row.status === "cited").length,
      read: rows.filter((row) => row.status !== "found").length,
      found: rows.filter((row) => row.status === "found").length,
    }),
    [rows],
  );
  const issues = allIssues.filter((issue) =>
    rows.some((row) => row.issues.includes(issue.id)),
  );
  const filtered =
    filters.text !== "" ||
    filters.level !== "all" ||
    filters.status !== "all" ||
    filters.issue !== "all" ||
    theme !== null;
  const olderMemo =
    rows.length > 0 && rows.every((row) => !row.court && !row.title);

  if (rows.length === 0) {
    return (
      <EmptyState icon={Scale} title={t("caseLawEmpty")} className="py-10" />
    );
  }

  return (
    <section aria-labelledby="case-law-heading" className="space-y-4">
      <SelectionNotFound research={research} />
      <div className="space-y-1">
        <h2
          id="case-law-heading"
          className="text-lg font-semibold text-foreground"
        >
          {t("decisionsHeading")}
        </h2>
        <p className="text-sm text-muted-foreground">{t("caseLawLead")}</p>
        {provisional && (
          <p className="text-sm text-primary-text" role="status">
            {t("caseLawProvisional")}
          </p>
        )}
        {olderMemo && (
          <p className="text-sm text-warning">{t("caseLawOlderMemo")}</p>
        )}
      </div>

      <div
        role="group"
        aria-label={t("caseLawFilterLabel")}
        className="flex flex-wrap items-center gap-2"
      >
        <div className="relative min-w-56 flex-1">
          <Search
            className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden
          />
          <Input
            type="search"
            value={filters.text}
            onChange={(event) => update({ text: event.target.value })}
            placeholder={t("caseLawFilterText")}
            aria-label={t("caseLawFilterLabel")}
            className="pl-9"
          />
        </div>
        <Select
          value={filters.status}
          onValueChange={(value) =>
            update({ status: value as CaseLawFilters["status"] })
          }
        >
          <SelectTrigger
            className="w-auto min-w-44"
            aria-label={t("statusLabel")}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">
              {t("statusAll")} ({rows.length})
            </SelectItem>
            <SelectItem value="cited" disabled={statuses.cited === 0}>
              {t("statusCited")} ({statuses.cited})
            </SelectItem>
            <SelectItem value="read" disabled={statuses.read === 0}>
              {t("statusRead")} ({statuses.read})
            </SelectItem>
            <SelectItem value="found" disabled={statuses.found === 0}>
              {t("statusFound")} ({statuses.found})
            </SelectItem>
          </SelectContent>
        </Select>
        {levels.size > 1 && (
          <Select
            value={filters.level}
            onValueChange={(value) =>
              update({ level: value as CaseLawFilters["level"] })
            }
          >
            <SelectTrigger
              className="w-auto min-w-40"
              aria-label={t("levelLabel")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("levelAll")}</SelectItem>
              {LEVEL_ORDER.filter((level) => levels.has(level)).map((level) => (
                <SelectItem key={level} value={level}>
                  {t(LEVEL_KEYS[level])} ({levels.get(level)})
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        {issues.length > 1 && (
          <Select
            value={filters.issue}
            onValueChange={(value) => update({ issue: value })}
          >
            <SelectTrigger
              className="w-auto min-w-44 max-w-72"
              aria-label={t("issueLabel")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("issueAll")}</SelectItem>
              {issues.map((issue) => (
                <SelectItem key={issue.id} value={issue.id}>
                  {issue.question || issue.id}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        {themes && (
          <Select
            value={theme === null ? "all" : String(theme)}
            onValueChange={(value) =>
              setTheme(value === "all" ? null : Number(value))
            }
          >
            <SelectTrigger
              className="w-auto min-w-44 max-w-72"
              aria-label={t("themeLabel")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("themeAll")}</SelectItem>
              {themes.cluster_summaries.map((item) => (
                <SelectItem
                  key={item.cluster_id}
                  value={String(item.cluster_id)}
                >
                  <span className="inline-flex items-center gap-2">
                    <span
                      aria-hidden
                      className="size-2.5 shrink-0 rounded-full"
                      style={{ background: colours.get(item.cluster_id) }}
                    />
                    {item.topic_label}
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        <Select
          value={filters.sort}
          onValueChange={(value) =>
            update({ sort: value as CaseLawFilters["sort"] })
          }
        >
          <SelectTrigger
            className="w-auto min-w-36"
            aria-label={t("sortLabel")}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="rank">{t("sortRank")}</SelectItem>
            <SelectItem value="date">{t("sortDate")}</SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground">
        <p aria-live="polite">
          {t("caseLawShown", { count: kept.length, total: rows.length })}
        </p>
        {filtered && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              update({ ...NO_FILTERS, sort: filters.sort });
              setTheme(null);
            }}
          >
            <X aria-hidden /> {t("clearFilters")}
          </Button>
        )}
      </div>

      {kept.length === 0 ? (
        <p className="rounded-2xl border bg-card py-8 text-center text-sm text-muted-foreground">
          {t("caseLawNoMatch")}
        </p>
      ) : (
        <ul className="divide-y overflow-hidden rounded-2xl border bg-card shadow-soft">
          {kept.slice(0, shown).map((row) => (
            <DecisionRow
              key={row.key}
              row={row}
              language={language}
              choice={choices.choiceOf(row.source, row.record_key)}
              onChoice={(choice) =>
                choices.toggle(
                  {
                    source: row.source,
                    record_key: row.record_key,
                    citation: row.citation,
                  },
                  choice,
                )
              }
            />
          ))}
        </ul>
      )}
      {kept.length > shown && (
        <div className="flex justify-center">
          <Button variant="outline" onClick={() => setShown(shown + PAGE)}>
            {t("showMoreDecisions", {
              count: Math.min(PAGE, kept.length - shown),
            })}
          </Button>
        </div>
      )}
      <SelectionBar research={research} choices={choices} />
    </section>
  );
}

/**
 * « Mettre à jour avec ma sélection »: once the lawyer marked decisions to
 * read or set aside, the research runs again with them (a new dossier).
 */
function SelectionBar({
  research,
  choices,
}: {
  research: Research;
  choices: ReturnType<typeof useDecisionChoices>;
}) {
  const t = useT(dossierMessages);
  const navigate = useNavigate();
  const rerun = useRerunWithSelection();
  const [confirming, setConfirming] = useState(false);
  const { read, exclude } = choices.selection;
  if (!choices.changed) return null;
  const running = isResearchActive(research.status);
  return (
    <div className="sticky bottom-4 z-10 flex flex-wrap items-center justify-between gap-3 rounded-2xl border bg-card/95 px-4 py-3 shadow-soft backdrop-blur print:hidden">
      <p className="text-sm text-foreground" aria-live="polite">
        {t("selectionSummary", { read: read.length, exclude: exclude.length })}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="ghost" size="sm" onClick={choices.clear}>
          {t("selectionClear")}
        </Button>
        <Button
          size="sm"
          disabled={running}
          title={running ? t("selectionWhileRunning") : undefined}
          onClick={() => setConfirming(true)}
        >
          <RefreshCw aria-hidden /> {t("selectionUpdate")}
        </Button>
      </div>
      <ConfirmDialog
        open={confirming}
        title={t("selectionConfirmTitle")}
        description={
          <>
            {t("selectionConfirmBody")}
            {rerun.error != null && (
              <span className="mt-2 block font-medium text-destructive-text">
                {errorMessage(rerun.error, t("selectionFailed"))}
              </span>
            )}
          </>
        }
        confirmLabel={t("selectionUpdate")}
        loading={rerun.isPending}
        onCancel={() => {
          setConfirming(false);
          rerun.reset();
        }}
        onConfirm={() =>
          rerun.start(
            { id: research.id, selection: choices.selection },
            (next) => {
              setConfirming(false);
              choices.clear();
              navigate(routes.dossier(next.id));
            },
          )
        }
      />
    </div>
  );
}

function DecisionRow({
  row,
  language,
  choice,
  onChoice,
}: {
  row: CaseLawRow;
  language: string;
  choice: DecisionChoice | undefined;
  onChoice: (choice: DecisionChoice) => void;
}) {
  const t = useT(dossierMessages);
  const labels = memoLabels(language);
  const meta = [
    courtWithCanton(row.court, row.canton, labels),
    formatMemoDate(row.decision_date, labels),
  ]
    .filter(Boolean)
    .join(" · ");
  const holding = holdingLine(row.holding, 240);
  const outcome = holdingLine(row.outcome);
  return (
    <li className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-start sm:gap-4 sm:px-5">
      <div
        className={cn(
          "min-w-0 flex-1 space-y-1",
          choice === "exclude" && "opacity-60",
        )}
        lang={language}
      >
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-foreground">
            {row.citation}
          </h3>
          {row.status === "cited" && (
            <Badge variant="success">{t("badgeCited")}</Badge>
          )}
          {row.status === "read" && (
            <Badge variant="secondary">{t("badgeRead")}</Badge>
          )}
        </div>
        {meta && <p className="text-xs text-muted-foreground">{meta}</p>}
        {row.title && (
          <p className="line-clamp-2 text-sm text-foreground/85">{row.title}</p>
        )}
        {outcome && (
          <p className="text-sm">
            <span className="font-medium text-foreground">
              {labels.outcome}
              {labels.colon}
            </span>
            {outcome}
          </p>
        )}
        {holding && (
          <p className="text-sm leading-relaxed text-foreground/85">
            {holding}
          </p>
        )}
      </div>
      <div className="flex shrink-0 flex-wrap gap-1 self-start print:hidden sm:flex-col sm:items-stretch">
        <Button asChild variant="ghost" size="sm">
          <Link
            to={decisionPath(row.source, row.record_key)}
            state={DECISION_LINK_STATE}
            aria-label={t("openDecisionNamed", { title: row.citation })}
          >
            <FileText aria-hidden /> {t("openDecision")}
          </Link>
        </Button>
        <Button
          variant={choice === "read" ? "secondary" : "ghost"}
          size="sm"
          aria-pressed={choice === "read"}
          title={t("markReadHint")}
          onClick={() => onChoice("read")}
        >
          <BookOpenCheck aria-hidden /> {t("markRead")}
        </Button>
        <Button
          variant={choice === "exclude" ? "secondary" : "ghost"}
          size="sm"
          aria-pressed={choice === "exclude"}
          title={t("markExcludeHint")}
          onClick={() => onChoice("exclude")}
        >
          <Ban aria-hidden /> {t("markExclude")}
        </Button>
      </div>
    </li>
  );
}
