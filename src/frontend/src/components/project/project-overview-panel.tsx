import { useMutation } from "@tanstack/react-query";
import { FileText, Files, Layers, MessagesSquare, Target } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { ProgressDisplay } from "@/components/common/progress-display";
import { Stat } from "@/components/common/stat";
import { ClusterCard } from "@/components/project/cluster-card";
import { ThemeMap } from "@/components/project/theme-map";
import { RefinementBuilder } from "@/components/project/refinement-builder";
import { RefinementList } from "@/components/project/refinement-list";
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
  type ProjectOverview,
} from "@/api/project-overview";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { routes } from "@/lib/routes";
import { formatDate, formatNumber } from "@/lib/utils";

/**
 * The corpus analysis of a project: its progress while it runs, its figures,
 * the cluster map, the clusters and the refinements.
 */
export function ProjectOverviewPanel({
  projectId,
  overview,
}: {
  projectId: string;
  overview: ProjectOverview;
}) {
  const t = useT(corpusMessages);
  const navigate = useNavigate();
  const { project } = overview;
  const [activeTheme, setActiveTheme] = useState<number | null>(null);

  return (
    <div className="space-y-6">
      {!project.is_finish && (
        <Card>
          <CardContent className="py-4">
            <ProgressDisplay progress={project.progress} />
          </CardContent>
        </Card>
      )}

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

      {overview.map.length > 0 && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <Layers className="size-4 text-primary-text" /> {t("clusterMap")}
            </CardTitle>
            <CardDescription>{t("clusterMapDescription")}</CardDescription>
          </CardHeader>
          <CardContent>
            <ThemeMap
              points={overview.map}
              themes={overview.cluster_summaries}
              activeTheme={activeTheme}
              onActiveTheme={setActiveTheme}
              onOpenDecision={(point) =>
                navigate(routes.document(point.document_id))
              }
            />
          </CardContent>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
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
                <ClusterCard projectId={projectId} cluster={cluster} />
              </div>
            ))
          )}
        </section>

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
      </div>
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
        description:
          error instanceof ApiError
            ? error.messages.join(" ")
            : t("unexpectedError"),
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
  const ask = useMutation({
    mutationFn: () => askTopDocuments(apiUrls, projectId),
    onSuccess: (result) => {
      toast({ variant: "success", title: t("topDocumentsPrepared") });
      if (onReady) onReady();
      else navigate(result.urls.rag);
    },
    onError: (error) =>
      toast({
        variant: "destructive",
        title: t("prepareDocumentsFailed"),
        description:
          error instanceof ApiError
            ? error.messages.join(" ")
            : t("unexpectedError"),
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
