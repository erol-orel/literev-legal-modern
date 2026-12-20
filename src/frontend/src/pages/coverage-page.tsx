import { BookOpen, Gavel, Landmark } from "lucide-react";
import type { ReactNode } from "react";

import { useSourceStatusQuery, type SourceStatus } from "@/api/search";
import {
  useCommentaryCoverage,
  useStatuteCoverage,
  type CommentaryCoverage,
  type StatuteCoverage,
} from "@/api/statutes";
import { PageHeader } from "@/components/common/page-header";
import { Stat } from "@/components/common/stat";
import { PageTransition } from "@/components/layout/page-transition";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAppContext } from "@/hooks/use-app-context";
import { useDocumentTitle } from "@/hooks/use-document-title";
import type { TextKey } from "@/i18n/catalog";
import { coverageMessages } from "@/i18n/messages/coverage";
import { useT } from "@/i18n/use-t";
import type { Source } from "@/lib/context";
import { cantonName, groupSources } from "@/lib/sources";
import { formatDate, formatNumber } from "@/lib/utils";

/** Shown while a count loads, and when it is unknown. */
const PENDING = "…";
const UNKNOWN = "—";

type CoverageKey = TextKey<typeof coverageMessages>;

/** The groups of the source picker, in its order. */
const GROUPS: Record<
  "federal" | "cantonal" | "international" | "administrative" | "arbitration",
  { title: CoverageKey; note: CoverageKey | null }
> = {
  federal: { title: "federalCourts", note: null },
  cantonal: { title: "cantonalCourts", note: null },
  international: { title: "internationalCourts", note: null },
  administrative: {
    title: "administrativePractice",
    note: "administrativeNote",
  },
  arbitration: { title: "arbitralTribunals", note: "arbitrationNote" },
};

type GroupKey = keyof typeof GROUPS;

/**
 * The decisions of the imported `sources` whose count is known, how many
 * have none (the search cluster was slow or down) and how many have one.
 */
function countDecisions(
  sources: Source[],
  statuses: Map<string, SourceStatus> | undefined,
): { total: number; unknown: number; counted: number } {
  let total = 0;
  let unknown = 0;
  let counted = 0;
  for (const source of sources) {
    if (!source.available) continue;
    const documents = statuses?.get(source.value)?.documents;
    if (documents == null) {
      unknown += 1;
    } else {
      total += documents;
      counted += 1;
    }
  }
  return { total, unknown, counted };
}

interface Rows {
  /** A canton's name, over its courts. */
  heading?: string;
  sources: Source[];
}

/** A source's three figures, as its table row and its card show them. */
function useSourceFigures(
  source: Source,
  status: SourceStatus | undefined,
  loading: boolean,
): { documents: ReactNode; oldest: string; newest: string } {
  const t = useT(coverageMessages);
  const known = source.available && status;
  const cell = (value: string) =>
    known ? value : loading && source.available ? PENDING : UNKNOWN;
  return {
    documents: source.available ? (
      cell(
        status?.documents == null ? UNKNOWN : formatNumber(status.documents),
      )
    ) : (
      <span className="text-muted-foreground">{t("notImported")}</span>
    ),
    oldest: cell(formatDate(status?.earliest_decision_date)),
    newest: cell(formatDate(status?.latest_decision_date)),
  };
}

interface SourceFiguresProps {
  source: Source;
  status: SourceStatus | undefined;
  loading: boolean;
}

function SourceRow({ source, status, loading }: SourceFiguresProps) {
  const figures = useSourceFigures(source, status, loading);
  return (
    <tr className="border-t" data-source={source.value}>
      <th scope="row" className="py-2 pr-3 text-left font-normal">
        {source.label}
      </th>
      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
        {figures.documents}
      </td>
      <td className="whitespace-nowrap px-3 py-2 tabular-nums">
        {figures.oldest}
      </td>
      <td className="whitespace-nowrap py-2 pl-3 tabular-nums">
        {figures.newest}
      </td>
    </tr>
  );
}

/** A source on a phone: its name, then its figures as a definition list. */
function SourceCard({ source, status, loading }: SourceFiguresProps) {
  const t = useT(coverageMessages);
  const figures = useSourceFigures(source, status, loading);
  const facts: [CoverageKey, ReactNode][] = [
    ["decisions", figures.documents],
    ["oldestColumn", figures.oldest],
    ["newestColumn", figures.newest],
  ];
  return (
    <li className="border-t py-2.5" data-source-card={source.value}>
      <p className="text-sm text-foreground">{source.label}</p>
      <dl className="mt-1.5 grid grid-cols-3 gap-2">
        {facts.map(([label, value]) => (
          <div key={label} className="min-w-0 space-y-0.5">
            <dt className="text-xs text-muted-foreground">{t(label)}</dt>
            <dd className="text-sm tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </li>
  );
}

function SourceTable({
  group,
  rows,
  statuses,
  loading,
}: {
  group: GroupKey;
  rows: Rows[];
  statuses: Map<string, SourceStatus> | undefined;
  loading: boolean;
}) {
  const t = useT(coverageMessages);
  const { title: titleKey, note } = GROUPS[group];
  const title = t(titleKey);
  const sources = rows.flatMap((row) => row.sources);
  const { total, unknown, counted } = countDecisions(sources, statuses);
  return (
    <Card>
      <CardContent className="space-y-3 p-4 sm:p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-base font-semibold text-foreground">{title}</h2>
          {statuses && counted > 0 && (
            <span className="text-xs tabular-nums text-muted-foreground">
              {unknown > 0 && "≥ "}
              {t("decisionCount", { count: total })}
            </span>
          )}
        </div>
        {note && <p className="text-xs text-muted-foreground">{t(note)}</p>}
        {/* Below `sm`, one card per source instead of a table to scroll. */}
        <div className="space-y-1 sm:hidden">
          {rows.map((row) => (
            <div
              key={row.heading ?? group}
              role={row.heading ? "group" : undefined}
              aria-label={row.heading || undefined}
            >
              {row.heading && (
                <h3 className="pb-1 pt-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  {row.heading}
                </h3>
              )}
              <ul>
                {row.sources.map((source) => (
                  <SourceCard
                    key={source.value}
                    source={source}
                    status={statuses?.get(source.value)}
                    loading={loading}
                  />
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div className="hidden overflow-x-auto sm:block">
          <table className="w-full text-sm">
            <caption className="sr-only">{title}</caption>
            <thead>
              <tr className="text-xs text-muted-foreground">
                <th scope="col" className="pb-1.5 pr-3 text-left font-medium">
                  {t("sourceColumn")}
                </th>
                <th scope="col" className="px-3 pb-1.5 text-right font-medium">
                  {t("decisions")}
                </th>
                <th scope="col" className="px-3 pb-1.5 text-left font-medium">
                  {t("oldestColumn")}
                </th>
                <th scope="col" className="pb-1.5 pl-3 text-left font-medium">
                  {t("newestColumn")}
                </th>
              </tr>
            </thead>
            {rows.map((row) => (
              <tbody key={row.heading ?? group}>
                {row.heading && (
                  <tr className="border-t">
                    <th
                      scope="rowgroup"
                      colSpan={4}
                      className="pb-1 pt-3 text-left text-xs font-semibold uppercase tracking-wide text-muted-foreground"
                    >
                      {row.heading}
                    </th>
                  </tr>
                )}
                {row.sources.map((source) => (
                  <SourceRow
                    key={source.value}
                    source={source}
                    status={statuses?.get(source.value)}
                    loading={loading}
                  />
                ))}
              </tbody>
            ))}
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

function Fact({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="space-y-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="font-medium tabular-nums text-foreground">{value}</dd>
    </div>
  );
}

function StatuteFacts({ coverage }: { coverage: StatuteCoverage }) {
  const t = useT(coverageMessages);
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
      <Fact label={t("acts")} value={formatNumber(coverage.acts)} />
      <Fact
        label={t("statuteArticles")}
        value={formatNumber(coverage.articles)}
      />
      <Fact label={t("builtOn")} value={formatDate(coverage.built_on)} />
      <Fact
        label={t("latestVersion")}
        value={formatDate(coverage.latest_version_date)}
      />
      {coverage.catalogue_in_force_on && (
        <Fact
          label={t("catalogue")}
          value={formatDate(coverage.catalogue_in_force_on)}
        />
      )}
    </dl>
  );
}

function StatuteSection() {
  const t = useT(coverageMessages);
  const coverage = useStatuteCoverage();
  const federal = coverage.data?.federal;
  return (
    <Card>
      <CardContent className="space-y-3 p-4 sm:p-5">
        <div className="space-y-1">
          <h2 className="text-base font-semibold text-foreground">
            {t("statutesTitle")}
          </h2>
          <p className="text-xs text-muted-foreground">
            {t("statutesDescription")}
          </p>
        </div>
        {coverage.isLoading ? (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-busy>
            {Array.from({ length: 4 }, (_, index) => (
              <Skeleton key={index} className="h-9" />
            ))}
          </div>
        ) : federal ? (
          <StatuteFacts coverage={federal} />
        ) : (
          <p className="text-sm text-muted-foreground" role="status">
            {coverage.isError ? t("statutesFailed") : t("statutesMissing")}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

/** The Geneva statute index, shown once it is imported. */
function GenevaStatuteSection() {
  const t = useT(coverageMessages);
  const geneva = useStatuteCoverage().data?.geneva;
  if (!geneva) return null;
  return (
    <Card>
      <CardContent className="space-y-3 p-4 sm:p-5">
        <div className="space-y-1">
          <h2 className="text-base font-semibold text-foreground">
            {t("genevaStatutesTitle")}
          </h2>
          <p className="text-xs text-muted-foreground">
            {t("genevaStatutesDescription")}
          </p>
        </div>
        <StatuteFacts coverage={geneva} />
      </CardContent>
    </Card>
  );
}

/**
 * The acts of the other cantons (LexWork), one row per canton, shown once
 * one is imported.
 */
function CantonalStatuteSection() {
  const t = useT(coverageMessages);
  const cantons = useStatuteCoverage().data?.cantons ?? [];
  if (!cantons.length) return null;
  const title = t("cantonalStatutesTitle");
  return (
    <Card>
      <CardContent className="space-y-3 p-4 sm:p-5">
        <div className="space-y-1">
          <h2 className="text-base font-semibold text-foreground">{title}</h2>
          <p className="text-xs text-muted-foreground">
            {t("cantonalStatutesDescription")}
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">{title}</caption>
            <thead>
              <tr className="text-xs text-muted-foreground">
                <th scope="col" className="pb-1.5 pr-3 text-left font-medium">
                  {t("cantonColumn")}
                </th>
                <th scope="col" className="px-3 pb-1.5 text-right font-medium">
                  {t("acts")}
                </th>
                <th scope="col" className="px-3 pb-1.5 text-right font-medium">
                  {t("statuteArticles")}
                </th>
                <th scope="col" className="pb-1.5 pl-3 text-left font-medium">
                  {t("latestVersion")}
                </th>
              </tr>
            </thead>
            <tbody>
              {cantons.map((canton) => (
                <tr key={canton.canton} className="border-t">
                  <th scope="row" className="py-1.5 pr-3 text-left font-normal">
                    {cantonName(canton.canton)}
                  </th>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {formatNumber(canton.acts)}
                  </td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {formatNumber(canton.articles)}
                  </td>
                  <td className="py-1.5 pl-3 tabular-nums">
                    {formatDate(canton.latest_version_date)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

function CommentaryFacts({ coverage }: { coverage: CommentaryCoverage }) {
  const t = useT(coverageMessages);
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
      <Fact
        label={t("commentaries")}
        value={formatNumber(coverage.commentaries)}
      />
      <Fact label={t("commentedActs")} value={formatNumber(coverage.acts)} />
      <Fact
        label={t("marginParagraphs")}
        value={formatNumber(coverage.paragraphs)}
      />
      <Fact
        label={t("latestCommentary")}
        value={formatDate(coverage.latest_date)}
      />
      <Fact label={t("builtOn")} value={formatDate(coverage.built_on)} />
    </dl>
  );
}

function CommentarySection() {
  const t = useT(coverageMessages);
  const coverage = useCommentaryCoverage();
  return (
    <Card>
      <CardContent className="space-y-3 p-4 sm:p-5">
        <div className="space-y-1">
          <h2 className="text-base font-semibold text-foreground">
            {t("commentariesTitle")}
          </h2>
          <p className="text-xs text-muted-foreground">
            {t("commentariesDescription")}
          </p>
        </div>
        {coverage.isLoading ? (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-busy>
            {Array.from({ length: 4 }, (_, index) => (
              <Skeleton key={index} className="h-9" />
            ))}
          </div>
        ) : coverage.data ? (
          <CommentaryFacts coverage={coverage.data} />
        ) : (
          <p className="text-sm text-muted-foreground" role="status">
            {coverage.isError
              ? t("commentariesFailed")
              : t("commentariesMissing")}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

/**
 * `/coverage/` — what the search covers: per court or authority (grouped
 * like the source picker) the number of decisions indexed and the dates of
 * the oldest and newest, and the size of the statute and doctrine indexes.
 * Lawyers check
 * here whether a recent decision can be in the results yet.
 */
export function CoveragePage() {
  const t = useT(coverageMessages);
  const { search } = useAppContext();
  const status = useSourceStatusQuery();
  const statutes = useStatuteCoverage();
  useDocumentTitle(t("title"));
  // The articles of every statute index: federal, Geneva, other cantons.
  const indexes = [
    statutes.data?.federal,
    statutes.data?.geneva,
    ...(statutes.data?.cantons ?? []),
  ].filter((coverage) => coverage != null);
  const articles =
    indexes.length > 0
      ? indexes.reduce((total, coverage) => total + coverage.articles, 0)
      : null;

  const groups = groupSources(search.sources);
  const tables: [GroupKey, Rows[]][] = (
    [
      ["federal", [{ sources: groups.federal }]],
      [
        "cantonal",
        groups.cantons.map((canton) => ({
          heading: `${canton.name} (${canton.canton})`,
          sources: canton.sources,
        })),
      ],
      ["international", [{ sources: groups.international }]],
      ["administrative", [{ sources: groups.administrative }]],
      ["arbitration", [{ sources: groups.arbitration }]],
    ] as [GroupKey, Rows[]][]
  ).filter(([, rows]) => rows.some((row) => row.sources.length > 0));

  const available = search.sources.filter((source) => source.available);
  const counts = status.data
    ? countDecisions(search.sources, status.data)
    : null;
  const decisions =
    counts === null
      ? status.isLoading
        ? PENDING
        : UNKNOWN
      : counts.counted === 0 && counts.unknown > 0
        ? UNKNOWN
        : `${counts.unknown > 0 ? "≥ " : ""}${formatNumber(counts.total)}`;

  return (
    <PageTransition>
      <div className="mx-auto max-w-4xl space-y-6 pb-8">
        <PageHeader
          title={t("title")}
          description={t("description")}
          className="mb-0"
        />
        <div className="grid gap-3 sm:grid-cols-3">
          <Stat label={t("decisions")} value={decisions} icon={Gavel} />
          <Stat
            label={t("sources")}
            value={formatNumber(available.length)}
            icon={Landmark}
          />
          <Stat
            label={t("articles")}
            value={
              articles !== null
                ? formatNumber(articles)
                : statutes.isLoading
                  ? PENDING
                  : UNKNOWN
            }
            icon={BookOpen}
          />
        </div>
        {status.isError && (
          <Alert variant="destructive">
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>{t("statusFailed")}</span>
              <Button
                variant="outline"
                size="sm"
                onClick={() => status.refetch()}
              >
                {t("retry")}
              </Button>
            </AlertDescription>
          </Alert>
        )}
        {counts !== null && counts.unknown > 0 && (
          <Alert>
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>{t("countsMissing", { count: counts.unknown })}</span>
              <Button
                variant="outline"
                size="sm"
                disabled={status.isFetching}
                onClick={() => status.refetch()}
              >
                {t("retry")}
              </Button>
            </AlertDescription>
          </Alert>
        )}
        {tables.map(([group, rows]) => (
          <SourceTable
            key={group}
            group={group}
            rows={rows}
            statuses={status.data}
            loading={status.isLoading}
          />
        ))}
        <StatuteSection />
        <GenevaStatuteSection />
        <CantonalStatuteSection />
        <CommentarySection />
        <p className="text-xs text-muted-foreground">{t("refreshed")}</p>
      </div>
    </PageTransition>
  );
}
