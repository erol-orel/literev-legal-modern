import { BookOpen, Gavel, Landmark } from "lucide-react";
import type { ReactNode } from "react";

import { useSourceStatusQuery, type SourceStatus } from "@/api/search";
import { useStatuteCoverage, type StatuteCoverage } from "@/api/statutes";
import { PageHeader } from "@/components/common/page-header";
import { Stat } from "@/components/common/stat";
import { PageTransition } from "@/components/layout/page-transition";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAppContext } from "@/hooks/use-app-context";
import { useDocumentTitle } from "@/hooks/use-document-title";
import type { Source } from "@/lib/context";
import { groupSources } from "@/lib/sources";
import { formatDate, formatNumber } from "@/lib/utils";

const STRINGS = {
  title: "Source coverage",
  description:
    "The courts and authorities the search reads, with the number of decisions indexed and the dates of the oldest and the newest, and the federal statutes. A decision newer than its source's newest date cannot be in the results yet.",
  decisions: "Decisions",
  sources: "Courts and authorities",
  articles: "Statute articles",
  sourceColumn: "Court or authority",
  documentsColumn: "Decisions",
  oldestColumn: "Oldest",
  newestColumn: "Newest",
  notImported: "Not imported",
  pending: "…",
  statusFailed: "The number of decisions per source could not be loaded.",
  unknown: "—",
  countsMissing: (count: number) =>
    `The search cluster did not give the number of decisions of ${count} ${count === 1 ? "source" : "sources"} in time: ${count === 1 ? "it shows" : "they show"} « — », and the totals count only the others.`,
  retry: "Retry",
  refreshed:
    "Counts and dates are refreshed every hour. Dates are the decision dates the courts publish.",
  statutesTitle: "Federal statutes (Fedlex)",
  statutesDescription:
    "The federal acts in force (RS/SR), article by article, in French, German and Italian.",
  acts: "Acts",
  statuteArticles: "Articles",
  builtOn: "Index built on",
  latestVersion: "Newest version indexed",
  catalogue: "Acts in force on",
  statutesMissing: "The statute index is not available in this deployment.",
  statutesFailed: "The statute index could not be read.",
};

/** The groups of the source picker, in its order. */
const GROUPS = {
  federal: { title: "Federal courts", note: "" },
  cantonal: { title: "Cantonal courts", note: "" },
  international: { title: "International courts", note: "" },
  administrative: {
    title: "Administrative practice",
    note: "Governments and administrative authorities: practice, not case law.",
  },
  arbitration: {
    title: "Arbitral tribunals",
    note: "Private arbitral tribunals: awards, not state-court case law.",
  },
} as const;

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

function SourceRow({
  source,
  status,
  loading,
}: {
  source: Source;
  status: SourceStatus | undefined;
  loading: boolean;
}) {
  const known = source.available && status;
  const cell = (value: string) =>
    known ? value : loading && source.available ? STRINGS.pending : STRINGS.unknown;
  return (
    <tr className="border-t" data-source={source.value}>
      <th scope="row" className="py-2 pr-3 text-left font-normal">
        {source.label}
      </th>
      <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
        {source.available ? (
          cell(
            status?.documents == null
              ? STRINGS.unknown
              : formatNumber(status.documents),
          )
        ) : (
          <span className="text-muted-foreground">{STRINGS.notImported}</span>
        )}
      </td>
      <td className="whitespace-nowrap px-3 py-2 tabular-nums">
        {cell(formatDate(status?.earliest_decision_date))}
      </td>
      <td className="whitespace-nowrap py-2 pl-3 tabular-nums">
        {cell(formatDate(status?.latest_decision_date))}
      </td>
    </tr>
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
  const { title, note } = GROUPS[group];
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
              {formatNumber(total)} {total === 1 ? "decision" : "decisions"}
            </span>
          )}
        </div>
        {note && <p className="text-xs text-muted-foreground">{note}</p>}
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">{title}</caption>
            <thead>
              <tr className="text-xs text-muted-foreground">
                <th scope="col" className="pb-1.5 pr-3 text-left font-medium">
                  {STRINGS.sourceColumn}
                </th>
                <th scope="col" className="px-3 pb-1.5 text-right font-medium">
                  {STRINGS.documentsColumn}
                </th>
                <th scope="col" className="px-3 pb-1.5 text-left font-medium">
                  {STRINGS.oldestColumn}
                </th>
                <th scope="col" className="pb-1.5 pl-3 text-left font-medium">
                  {STRINGS.newestColumn}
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
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
      <Fact label={STRINGS.acts} value={formatNumber(coverage.acts)} />
      <Fact
        label={STRINGS.statuteArticles}
        value={formatNumber(coverage.articles)}
      />
      <Fact label={STRINGS.builtOn} value={formatDate(coverage.built_on)} />
      <Fact
        label={STRINGS.latestVersion}
        value={formatDate(coverage.latest_version_date)}
      />
      {coverage.catalogue_in_force_on && (
        <Fact
          label={STRINGS.catalogue}
          value={formatDate(coverage.catalogue_in_force_on)}
        />
      )}
    </dl>
  );
}

function StatuteSection() {
  const coverage = useStatuteCoverage();
  return (
    <Card>
      <CardContent className="space-y-3 p-4 sm:p-5">
        <div className="space-y-1">
          <h2 className="text-base font-semibold text-foreground">
            {STRINGS.statutesTitle}
          </h2>
          <p className="text-xs text-muted-foreground">
            {STRINGS.statutesDescription}
          </p>
        </div>
        {coverage.isLoading ? (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-busy>
            {Array.from({ length: 4 }, (_, index) => (
              <Skeleton key={index} className="h-9" />
            ))}
          </div>
        ) : coverage.data ? (
          <StatuteFacts coverage={coverage.data} />
        ) : (
          <p className="text-sm text-muted-foreground" role="status">
            {coverage.isError ? STRINGS.statutesFailed : STRINGS.statutesMissing}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

/**
 * `/coverage/` — what the search covers: per court or authority (grouped
 * like the source picker) the number of decisions indexed and the dates of
 * the oldest and newest, and the size of the statute index. Lawyers check
 * here whether a recent decision can be in the results yet.
 */
export function CoveragePage() {
  const { search } = useAppContext();
  const status = useSourceStatusQuery();
  const statutes = useStatuteCoverage();
  useDocumentTitle(STRINGS.title);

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
        ? STRINGS.pending
        : STRINGS.unknown
      : counts.counted === 0 && counts.unknown > 0
      ? STRINGS.unknown
      : `${counts.unknown > 0 ? "≥ " : ""}${formatNumber(counts.total)}`;

  return (
    <PageTransition>
      <div className="mx-auto max-w-4xl space-y-6 pb-8">
        <PageHeader
          title={STRINGS.title}
          description={STRINGS.description}
          className="mb-0"
        />
        <div className="grid gap-3 sm:grid-cols-3">
          <Stat
            label={STRINGS.decisions}
            value={decisions}
            icon={Gavel}
          />
          <Stat
            label={STRINGS.sources}
            value={formatNumber(available.length)}
            icon={Landmark}
          />
          <Stat
            label={STRINGS.articles}
            value={
              statutes.data
                ? formatNumber(statutes.data.articles)
                : statutes.isLoading
                ? STRINGS.pending
                : STRINGS.unknown
            }
            icon={BookOpen}
          />
        </div>
        {status.isError && (
          <Alert variant="destructive">
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>{STRINGS.statusFailed}</span>
              <Button
                variant="outline"
                size="sm"
                onClick={() => status.refetch()}
              >
                {STRINGS.retry}
              </Button>
            </AlertDescription>
          </Alert>
        )}
        {counts !== null && counts.unknown > 0 && (
          <Alert>
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>{STRINGS.countsMissing(counts.unknown)}</span>
              <Button
                variant="outline"
                size="sm"
                disabled={status.isFetching}
                onClick={() => status.refetch()}
              >
                {STRINGS.retry}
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
        <p className="text-xs text-muted-foreground">{STRINGS.refreshed}</p>
      </div>
    </PageTransition>
  );
}
