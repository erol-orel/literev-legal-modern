import {
  type UseQueryResult,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  Ban,
  BookOpenCheck,
  ExternalLink,
  FileText,
  Files,
  Layers,
  MessagesSquare,
  Target,
  X,
} from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { ProgressDisplay } from "@/components/common/progress-display";
import { Stat } from "@/components/common/stat";
import { ClusterCard } from "@/components/project/cluster-card";
import { ThemeMap } from "@/components/project/theme-map";
import { RefinementBuilder } from "@/components/project/refinement-builder";
import { RefinementList } from "@/components/project/refinement-list";
import { Disclosure } from "@/components/research/memo-section";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { useToast } from "@/hooks/use-toast";
import {
  ALL_DOCUMENTS_NAME,
  askTopDocuments,
  createProjectRefinement,
  fetchNeighbours,
  fetchOutsideNeighbours,
  type MapPoint,
  type Neighbour,
  type OutsideNeighbour,
  type ProjectOverview,
} from "@/api/project-overview";
import { DECISION_LINK_STATE, decisionPath } from "@/api/research";
import type {
  DecisionChoice,
  DecisionChoices,
} from "@/hooks/use-decision-choices";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { errorMessage } from "@/lib/errors";
import type { AskScope } from "@/lib/ask-scope";
import { routes } from "@/lib/routes";
import { themeColours } from "@/lib/theme-colours";
import { cn, formatDate, formatNumber } from "@/lib/utils";

/**
 * The corpus analysis of a project: its progress while it runs, its figures,
 * the theme map, the themes and the refinements. A dot clicked on the map
 * shows its decision and its neighbours in meaning. `onAsk` opens «
 * Interroger » on a theme or on a decision and its neighbours. With
 * `choices` (a research's dossier), the decision picked and its neighbours,
 * in the dossier or close to it outside, can be marked « À lire » or «
 * Écarter » for « Mettre à jour avec ma sélection ».
 */
export function ProjectOverviewPanel({
  projectId,
  overview,
  onAsk,
  choices,
  onShowDecisions,
}: {
  projectId: string;
  overview: ProjectOverview;
  onAsk?: (scope: AskScope) => void;
  choices?: DecisionChoices;
  /** Lists a theme's decisions in « Décisions » (a research dossier). */
  onShowDecisions?: (clusterId: number) => void;
}) {
  const t = useT(corpusMessages);
  const { api: apiUrls } = useAppContext();
  const { project } = overview;
  const [activeTheme, setActiveTheme] = useState<number | null>(null);
  const [picked, setPicked] = useState<MapPoint | null>(null);
  const neighbours = useQuery({
    queryKey: ["neighbours", projectId, picked?.document_id ?? null],
    queryFn: () => fetchNeighbours(apiUrls, projectId, picked!.document_id),
    enabled: picked !== null,
    staleTime: Infinity,
  });
  const outside = useQuery({
    queryKey: ["outside-neighbours", projectId, picked?.document_id ?? null],
    queryFn: () =>
      fetchOutsideNeighbours(apiUrls, projectId, picked!.document_id),
    enabled: picked !== null && choices !== undefined,
    staleTime: Infinity,
  });
  // A research's dossier: the figures and the refinements are advanced
  // tools, the keywords left out of the theme cards.
  const plain = choices !== undefined;
  const colours = themeColours(overview.cluster_summaries);
  const stats = (
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat
          label={t("documents")}
          value={formatNumber(project.total_documents)}
          icon={FileText}
        />
        <Stat
          label={t("processed")}
          value={formatNumber(project.processed_documents)}
          icon={Target}
        />
        <Stat
          label={t("clusters")}
          value={
            overview.no_clusters
              ? "—"
              : formatNumber(overview.cluster_summaries.length)
          }
          icon={Layers}
        />
        {project.research_id == null && (
          <Stat
            label={t("dateRange")}
            value={formatDate(project.range_begin_date)}
            hint={t("dateTo", { date: formatDate(project.range_end_date) })}
          />
        )}
      </div>
  );
  const refinements = (
    <aside className="space-y-6">
          <RefinementBuilder
            projectId={projectId}
            filterTypes={overview.filters.types}
            limit={overview.filters.refinement_limit}
            count={overview.filters.refinement_count}
          />
          <RefinementList
            projectId={projectId}
            refinements={overview.refinements}
          />
</aside>
  );
  const pickedIds = picked
    ? [
        picked.document_id,
        ...(neighbours.data?.neighbours.map((n) => n.document_id) ?? []),
      ]
    : [];

  return (
    <div className="space-y-6">
      {!project.is_finish && (
        <Card>
          <CardContent className="py-4">
            <ProgressDisplay project={project} />
          </CardContent>
        </Card>
      )}

      {!plain && stats}

      {overview.map.length > 0 && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <Layers className="size-4 text-primary-text" /> {t("clusterMap")}
            </CardTitle>
            <CardDescription>
              {t("clusterMapDescription")} {t("mapPickHint")}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <ThemeMap
              points={overview.map}
              themes={overview.cluster_summaries}
              activeTheme={activeTheme}
              onActiveTheme={setActiveTheme}
              onPick={setPicked}
              picked={pickedIds}
            />
            {picked && (
              <PickedDecision
                point={picked}
                theme={
                  overview.cluster_summaries.find(
                    (c) => c.cluster_id === picked.cluster_id,
                  )?.topic_label ?? ""
                }
                neighbours={neighbours}
                outside={choices ? outside : undefined}
                choices={choices}
                onClose={() => setPicked(null)}
                onAsk={
                  onAsk
                    ? () =>
                        onAsk({ kind: "near", documentId: picked.document_id })
                    : undefined
                }
              />
            )}
          </CardContent>
        </Card>
      )}

      <div className={cn("grid gap-6", !plain && "lg:grid-cols-[1fr_22rem]")}>
        <section className="space-y-4">
          <h2 className="text-lg font-semibold text-foreground">
            {t("clusters")}
          </h2>
          {overview.no_clusters || overview.cluster_summaries.length === 0 ? (
            <Card>
              <CardContent className="py-8 text-center text-sm text-muted-foreground">
                {t("noClusters")}
              </CardContent>
            </Card>
          ) : (
            overview.cluster_summaries.map((cluster) => (
              <div
                key={cluster.cluster_id}
                onMouseEnter={() => setActiveTheme(cluster.cluster_id)}
                onMouseLeave={() => setActiveTheme(null)}
              >
                <ClusterCard
                  projectId={projectId}
                  cluster={cluster}
                  colour={colours.get(cluster.cluster_id)}
                  plain={plain}
                  onShowDecisions={
                    onShowDecisions
                      ? () => onShowDecisions(cluster.cluster_id)
                      : undefined
                  }
                  onAsk={
                    onAsk
                      ? () =>
                          onAsk({
                            kind: "theme",
                            clusterId: cluster.cluster_id,
                          })
                      : undefined
                  }
                />
              </div>
            ))
          )}
        </section>

        {!plain && refinements}
      </div>

      {plain && (
        <Disclosure
          label={t("advancedTools")}
          className="border-t pt-4"
          printHidden
        >
          <div className="mt-4 space-y-6">
            {stats}
            <div className="grid gap-6 lg:grid-cols-2">{refinements}</div>
          </div>
        </Disclosure>
      )}
    </div>
  );
}

/** The decision clicked on the map, its theme and its neighbours. */
function PickedDecision({
  point,
  theme,
  neighbours,
  outside,
  choices,
  onClose,
  onAsk,
}: {
  point: MapPoint;
  theme: string;
  neighbours: UseQueryResult<{ document_id: number; neighbours: Neighbour[] }>;
  outside?: UseQueryResult<{
    document_id: number;
    neighbours: OutsideNeighbour[];
  }>;
  choices?: DecisionChoices;
  onClose: () => void;
  onAsk?: () => void;
}) {
  const t = useT(corpusMessages);
  const label = (citation: string, recordKey: string, year: number | null) =>
    `${citation || recordKey}${year ? ` · ${year}` : ""}`;
  return (
    <div
      className="rounded-lg border bg-muted/30 p-4"
      role="region"
      aria-label={label(point.citation, point.record_key, point.year)}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium text-foreground">
            {label(point.citation, point.record_key, point.year)}
          </p>
          {theme && <p className="text-sm text-muted-foreground">{theme}</p>}
        </div>
        <Button
          variant="ghost"
          size="icon"
          className="size-7 shrink-0"
          onClick={onClose}
          aria-label={t("closePicked")}
        >
          <X className="size-4" />
        </Button>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button asChild variant="outline" size="sm">
          <Link to={routes.document(point.document_id)}>
            <ExternalLink className="size-4" /> {t("openDecision")}
          </Link>
        </Button>
        {onAsk && (
          <Button size="sm" onClick={onAsk}>
            <MessagesSquare className="size-4" /> {t("askWithNeighbours")}
          </Button>
        )}
        {choices && (
          <>
            <ChoiceButton
              choices={choices}
              decision={point}
              choice="read"
              label={t("pickRead")}
            />
            <ChoiceButton
              choices={choices}
              decision={point}
              choice="exclude"
              label={t("pickExclude")}
            />
          </>
        )}
      </div>
      <div className="mt-4">
        <p className="text-sm font-medium text-foreground">
          {t("neighboursTitle")}
        </p>
        <p className="text-xs text-muted-foreground">{t("neighboursHint")}</p>
        {neighbours.isLoading ? (
          <div className="mt-2 space-y-1.5">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-5 w-48" />
            ))}
          </div>
        ) : neighbours.isError ? (
          <p className="mt-2 text-sm text-muted-foreground">
            {t("neighboursFailed")}
          </p>
        ) : (
          <ol className="mt-2 space-y-1 text-sm">
            {(neighbours.data?.neighbours ?? []).map((n) => (
              <li key={n.document_id} className="flex items-center gap-2">
                <Link
                  to={routes.document(n.document_id)}
                  className="text-primary-text underline-offset-2 hover:underline"
                >
                  {label(n.citation, n.record_key, n.year)}
                </Link>
                {choices && (
                  <ChoiceButton
                    choices={choices}
                    decision={n}
                    choice="read"
                    label={t("pickReadNamed", {
                      title: n.citation || n.record_key,
                    })}
                    compact
                  />
                )}
              </li>
            ))}
          </ol>
        )}
      </div>
      {outside && choices && (
        <OutsideList outside={outside} choices={choices} />
      )}
    </div>
  );
}

/** Open the refinement without filters (the whole corpus), creating it once. */
export function SeeAllDocumentsButton({
  projectId,
  overview,
}: {
  projectId: string;
  overview: ProjectOverview;
}) {
  const t = useT(corpusMessages);
  const { api: apiUrls } = useAppContext();
  const { toast } = useToast();
  const navigate = useNavigate();
  // Reuse an existing one so repeated clicks don't spend the refinement budget.
  const existing = overview.refinements.find(
    (r) => r.filters && Object.keys(r.filters).length === 0,
  );
  const atLimit =
    overview.filters.refinement_count >= overview.filters.refinement_limit;

  const open = useMutation({
    mutationFn: () =>
      createProjectRefinement(apiUrls, projectId, ALL_DOCUMENTS_NAME, {}),
    onSuccess: (result) => navigate(result.url),
    onError: (error) =>
      toast({
        variant: "destructive",
        title: t("openDocumentsFailed"),
        description: errorMessage(error, t("unexpectedError")),
      }),
  });

  if (existing) {
    return (
      <Button asChild variant="outline">
        <Link to={existing.open_url}>
          <Files className="size-4" /> {t("seeAllDocuments")}
        </Link>
      </Button>
    );
  }

  return (
    <Button
      variant="outline"
      onClick={() => open.mutate()}
      disabled={open.isPending || atLimit}
      title={atLimit ? t("refinementLimitReached") : undefined}
    >
      {open.isPending ? (
        <Spinner className="size-4" />
      ) : (
        <Files className="size-4" />
      )}
      {t("seeAllDocuments")}
    </Button>
  );
}

/**
 * Select the project's best-ranked decisions for the questions. `onReady`
 * runs once they are selected; without it the questions page opens.
 */
export function AskTopDocsButton({
  projectId,
  onReady,
}: {
  projectId: string;
  onReady?: () => void;
}) {
  const t = useT(corpusMessages);
  const { api: apiUrls } = useAppContext();
  const { toast } = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const ask = useMutation({
    mutationFn: () => askTopDocuments(apiUrls, projectId),
    onSuccess: async (result) => {
      // Asked before the page moves on: it must show the new selection.
      await queryClient.invalidateQueries({
        queryKey: ["rag-context", String(projectId)],
      });
      toast({ variant: "success", title: t("topDocumentsPrepared") });
      if (onReady) onReady();
      else navigate(result.urls.rag);
    },
    onError: (error) =>
      toast({
        variant: "destructive",
        title: t("prepareDocumentsFailed"),
        description: errorMessage(error, t("unexpectedError")),
      }),
  });

  return (
    <Button onClick={() => ask.mutate()} disabled={ask.isPending}>
      {ask.isPending ? (
        <Spinner className="size-4" />
      ) : (
        <MessagesSquare className="size-4" />
      )}
      {t("askTopDocuments")}
    </Button>
  );
}

export function ProjectOverviewSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-20 w-full" />
        ))}
      </div>
      <Skeleton className="h-80 w-full" />
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <Skeleton className="h-64 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    </div>
  );
}

/**
 * « À lire » or « Écarter » for one decision; pressed when it is the
 * decision's choice, pressed again to clear it. `compact` shows the icon
 * only (the label is its accessible name).
 */
function ChoiceButton({
  choices,
  decision,
  choice,
  label,
  compact = false,
}: {
  choices: DecisionChoices;
  decision: { source: string; record_key: string; citation: string };
  choice: DecisionChoice;
  label: string;
  compact?: boolean;
}) {
  const pressed =
    choices.choiceOf(decision.source, decision.record_key) === choice;
  const Icon = choice === "read" ? BookOpenCheck : Ban;
  const toggle = () =>
    choices.toggle(
      {
        source: decision.source,
        record_key: decision.record_key,
        citation: decision.citation,
      },
      choice,
    );
  return compact ? (
    <Button
      variant={pressed ? "secondary" : "ghost"}
      size="icon"
      className={cn("size-7", !pressed && "text-muted-foreground")}
      aria-pressed={pressed}
      aria-label={label}
      title={label}
      onClick={toggle}
    >
      <Icon className="size-4" />
    </Button>
  ) : (
    <Button
      variant={pressed ? "secondary" : "outline"}
      size="sm"
      aria-pressed={pressed}
      onClick={toggle}
    >
      <Icon className="size-4" /> {label}
    </Button>
  );
}

/** The decisions outside the dossier closest to the one picked. */
function OutsideList({
  outside,
  choices,
}: {
  outside: UseQueryResult<{
    document_id: number;
    neighbours: OutsideNeighbour[];
  }>;
  choices: DecisionChoices;
}) {
  const t = useT(corpusMessages);
  const found = outside.data?.neighbours ?? [];
  return (
    <div className="mt-4">
      <p className="text-sm font-medium text-foreground">{t("outsideTitle")}</p>
      <p className="text-xs text-muted-foreground">{t("outsideHint")}</p>
      {outside.isLoading ? (
        <div className="mt-2 space-y-1.5" role="status">
          <p className="flex items-center gap-2 text-xs text-muted-foreground">
            <Spinner className="size-3.5" /> {t("outsideLoading")}
          </p>
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-5 w-56" />
          ))}
        </div>
      ) : outside.isError ? (
        <p className="mt-2 text-sm text-muted-foreground">
          {t("outsideFailed")}
        </p>
      ) : found.length === 0 ? (
        <p className="mt-2 text-sm text-muted-foreground">{t("outsideNone")}</p>
      ) : (
        <ol className="mt-2 space-y-1 text-sm">
          {found.map((n) => (
            <li
              key={`${n.source}|${n.record_key}`}
              className="flex items-center gap-2"
            >
              <span className="min-w-0">
                <Link
                  to={decisionPath(n.source, n.record_key)}
                  state={DECISION_LINK_STATE}
                  className="text-primary-text underline-offset-2 hover:underline"
                >
                  {n.citation || n.record_key}
                </Link>
                <span className="text-muted-foreground">
                  {" "}
                  · {[n.court, n.year].filter(Boolean).join(" · ")}
                </span>
              </span>
              <ChoiceButton
                choices={choices}
                decision={n}
                choice="read"
                label={t("pickReadNamed", {
                  title: n.citation || n.record_key,
                })}
                compact
              />
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
