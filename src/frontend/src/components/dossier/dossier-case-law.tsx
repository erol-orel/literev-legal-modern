import { FileText, Map as MapIcon, Scale, Search, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";

import { isOverviewRedirect } from "@/api/project-overview";
import {
  DECISION_LINK_STATE,
  decisionPath,
  isResearchActive,
  useStartAnalysis,
  type CourtLevel,
  type Research,
  type ResearchMemo,
} from "@/api/research";
import {
  ProjectOverviewPanel,
  ProjectOverviewSkeleton,
} from "@/components/project/project-overview-panel";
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
import { ApiError } from "@/lib/api-client";
import { errorMessage } from "@/lib/errors";
import {
  caseLawRows,
  countBy,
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
 * « Jurisprudence »: the corpus analysis of the research's decisions (start
 * it, its progress, then its cluster map, clusters and refinements), and
 * every decision the searches found, filterable by level, what the memo did
 * with it, issue and words.
 */
export function DossierCaseLaw({ research }: { research: Research }) {
  const t = useT(dossierMessages);
  const memo = research.result;
  if (!memo) {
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
  return (
    <div className="space-y-8">
      <AnalysisSection research={research} memo={memo} />
      <DecisionList memo={memo} />
    </div>
  );
}

function AnalysisSection({
  research,
  memo,
}: {
  research: Research;
  memo: ResearchMemo;
}) {
  const analysis = research.analysis;
  if (analysis) {
    return <AnalysisOverview projectId={String(analysis.project_id)} />;
  }
  return <AnalysisStart research={research} memo={memo} />;
}

/** The analysis's progress, then its map, clusters and refinements. */
function AnalysisOverview({ projectId }: { projectId: string }) {
  const overview = useProjectOverview(projectId);
  const data =
    overview.data && !isOverviewRedirect(overview.data) ? overview.data : null;
  if (!data) return <ProjectOverviewSkeleton />;
  return <ProjectOverviewPanel projectId={projectId} overview={data} />;
}

/** What the analysis does, and the button that starts it. */
function AnalysisStart({
  research,
  memo,
}: {
  research: Research;
  memo: ResearchMemo;
}) {
  const t = useT(dossierMessages);
  const start = useStartAnalysis(research.id);
  const count = caseLawRows(memo).length;
  const ready = research.status === "completed";
  const tooFew = count < 2;
  const conflict =
    start.error instanceof ApiError && start.error.status === 409;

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
            {!ready
              ? t("analysisNotReady")
              : tooFew
                ? t("analysisTooFew")
                : t("analysisBody", { count })}
          </p>
          {start.error != null && (
            <p className="text-sm font-medium text-destructive-text">
              {conflict
                ? t("analysisTooFew")
                : errorMessage(start.error, t("analysisStartFailed"))}
            </p>
          )}
        </div>
        {ready && !tooFew && (
          <Button
            className="shrink-0 self-start sm:self-center"
            disabled={start.isPending}
            onClick={() => start.mutate()}
          >
            {start.isPending ? (
              <Spinner className="size-4 text-primary-foreground" />
            ) : (
              <MapIcon aria-hidden />
            )}
            {t("analysisStart")}
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

function DecisionList({ memo }: { memo: ResearchMemo }) {
  const t = useT(dossierMessages);
  const rows = useMemo(() => caseLawRows(memo), [memo]);
  const [filters, setFilters] = useState<CaseLawFilters>(NO_FILTERS);
  const [shown, setShown] = useState(PAGE);
  const update = (patch: Partial<CaseLawFilters>) => {
    setFilters((current) => ({ ...current, ...patch }));
    setShown(PAGE);
  };
  const kept = useMemo(() => filterCaseLaw(rows, filters), [rows, filters]);
  const levels = useMemo(() => countBy(rows, (row) => row.level), [rows]);
  const statuses = useMemo(
    () => ({
      cited: rows.filter((row) => row.status === "cited").length,
      read: rows.filter((row) => row.status !== "found").length,
      found: rows.filter((row) => row.status === "found").length,
    }),
    [rows],
  );
  const issues = memo.issues.filter((issue) =>
    rows.some((row) => row.issues.includes(issue.id)),
  );
  const filtered =
    filters.text !== "" ||
    filters.level !== "all" ||
    filters.status !== "all" ||
    filters.issue !== "all";
  const olderMemo =
    rows.length > 0 && rows.every((row) => !row.court && !row.title);

  if (rows.length === 0) {
    return <EmptyState icon={Scale} title={t("caseLawEmpty")} className="py-10" />;
  }

  return (
    <section aria-labelledby="case-law-heading" className="space-y-4">
      <div className="space-y-1">
        <h2
          id="case-law-heading"
          className="text-lg font-semibold text-foreground"
        >
          {t("tabCaseLaw")}
        </h2>
        <p className="text-sm text-muted-foreground">{t("caseLawLead")}</p>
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
          <SelectTrigger className="w-auto min-w-44" aria-label={t("statusLabel")}>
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
              {LEVEL_ORDER.filter((level) => levels.has(level)).map(
                (level) => (
                  <SelectItem key={level} value={level}>
                    {t(LEVEL_KEYS[level])} ({levels.get(level)})
                  </SelectItem>
                ),
              )}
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
        <Select
          value={filters.sort}
          onValueChange={(value) =>
            update({ sort: value as CaseLawFilters["sort"] })
          }
        >
          <SelectTrigger className="w-auto min-w-36" aria-label={t("sortLabel")}>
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
            onClick={() => update({ ...NO_FILTERS, sort: filters.sort })}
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
            <DecisionRow key={row.key} row={row} language={memo.language} />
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
    </section>
  );
}

function DecisionRow({ row, language }: { row: CaseLawRow; language: string }) {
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
      <div className="min-w-0 flex-1 space-y-1" lang={language}>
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
      <Button
        asChild
        variant="ghost"
        size="sm"
        className="shrink-0 self-start print:hidden"
      >
        <Link
          to={decisionPath(row.source, row.record_key)}
          state={DECISION_LINK_STATE}
          aria-label={t("openDecisionNamed", { title: row.citation })}
        >
          <FileText aria-hidden /> {t("openDecision")}
        </Link>
      </Button>
    </li>
  );
}
