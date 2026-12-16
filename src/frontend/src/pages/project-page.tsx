import { useMutation, useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  FileText,
  Files,
  Layers,
  MessagesSquare,
  Target,
} from "lucide-react";
import { useEffect } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { BokehPlot } from "@/components/common/bokeh-plot";
import { PageHeader } from "@/components/common/page-header";
import { ProgressDisplay } from "@/components/common/progress-display";
import { ClusterCard } from "@/components/project/cluster-card";
import { RefinementBuilder } from "@/components/project/refinement-builder";
import { RefinementList } from "@/components/project/refinement-list";
import { Stat } from "@/components/common/stat";
import { Badge } from "@/components/ui/badge";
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
import { useDocumentTitle } from "@/hooks/use-document-title";
import { useToast } from "@/hooks/use-toast";
import {
  ALL_DOCUMENTS_NAME,
  askTopDocuments,
  createProjectRefinement,
  fetchProjectOverview,
  isOverviewRedirect,
  type ProjectOverview,
} from "@/api/project-overview";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { routes } from "@/lib/routes";
import { formatDate, formatNumber } from "@/lib/utils";

/** A project: its progress, cluster map and clusters, and refinements. */
export function ProjectPage() {
  const t = useT(corpusMessages);
  const { projectId = "" } = useParams();
  const { api: apiUrls } = useAppContext();
  const navigate = useNavigate();

  const overview = useQuery({
    queryKey: ["overview", projectId],
    queryFn: () => fetchProjectOverview(apiUrls, projectId),
    refetchInterval: (query) => {
      const data = query.state.data;
      if (data && !isOverviewRedirect(data) && data.project.is_finish) {
        return false;
      }
      return 8_000;
    },
  });

  const redirect =
    overview.data && isOverviewRedirect(overview.data) ? overview.data : null;

  useEffect(() => {
    if (redirect) navigate(routes.dossiers);
  }, [redirect, navigate]);

  const loaded =
    overview.data && !isOverviewRedirect(overview.data) ? overview.data : null;
  useDocumentTitle(loaded?.project.name ?? t("project"));

  if (overview.isLoading) {
    return <ProjectSkeleton />;
  }

  if (overview.isError || !loaded) {
    return (
      <>
        <PageHeader title={t("project")} />
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {t(redirect ? "stillCollecting" : "projectLoadFailed")}
          </CardContent>
        </Card>
      </>
    );
  }

  const data = loaded;
  const { project } = data;

  return (
    <>
      <PageHeader
        breadcrumb={
          <Button asChild variant="ghost" size="sm" className="-ml-2 h-7">
            <Link to={routes.dossiers}>
              <ArrowLeft className="size-4" /> {t("backToDossiers")}
            </Link>
          </Button>
        }
        title={project.name}
        description={project.natural_language_query || project.query}
        actions={
          <div className="flex items-center gap-2">
            <Badge variant={project.is_finish ? "success" : "secondary"}>
              {project.step_label}
            </Badge>
            {project.is_finish && (
              <SeeAllDocumentsButton projectId={projectId} overview={data} />
            )}
            {project.can_ask_top_docs && (
              <AskTopDocsButton projectId={projectId} />
            )}
          </div>
        }
      />

      {!project.is_finish && (
        <Card className="mb-6">
          <CardContent className="py-4">
            <ProgressDisplay progress={project.progress} />
          </CardContent>
        </Card>
      )}

      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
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
          value={data.no_clusters ? "—" : formatNumber(data.cluster_summaries.length)}
          icon={Layers}
        />
        <Stat
          label={t("dateRange")}
          value={formatDate(project.range_begin_date)}
          hint={t("dateTo", { date: formatDate(project.range_end_date) })}
        />
      </div>

      {data.plot && (
        <Card className="mb-6">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <Layers className="size-4 text-primary-text" /> {t("clusterMap")}
            </CardTitle>
            <CardDescription>{t("clusterMapDescription")}</CardDescription>
          </CardHeader>
          <CardContent>
            <BokehPlot plot={data.plot} />
          </CardContent>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <section className="space-y-4">
          <h2 className="text-lg font-semibold text-foreground">
            {t("clusters")}
          </h2>
          {data.no_clusters || data.cluster_summaries.length === 0 ? (
            <Card>
              <CardContent className="py-8 text-center text-sm text-muted-foreground">
                {t("noClusters")}
              </CardContent>
            </Card>
          ) : (
            data.cluster_summaries.map((cluster) => (
              <ClusterCard
                key={cluster.cluster_id}
                projectId={projectId}
                cluster={cluster}
              />
            ))
          )}
        </section>

        <aside className="space-y-6">
          <RefinementBuilder
            projectId={projectId}
            filterTypes={data.filters.types}
            limit={data.filters.refinement_limit}
            count={data.filters.refinement_count}
          />
          <RefinementList
            projectId={projectId}
            refinements={data.refinements}
          />
        </aside>
      </div>
    </>
  );
}

/** Open the refinement without filters (the whole corpus), creating it once. */
function SeeAllDocumentsButton({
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
      {open.isPending ? <Spinner className="size-4" /> : <Files className="size-4" />}
      {t("seeAllDocuments")}
    </Button>
  );
}

/** Select the project's best-ranked decisions and open the questions page. */
function AskTopDocsButton({ projectId }: { projectId: string }) {
  const t = useT(corpusMessages);
  const { api: apiUrls } = useAppContext();
  const { toast } = useToast();
  const navigate = useNavigate();
  const ask = useMutation({
    mutationFn: () => askTopDocuments(apiUrls, projectId),
    onSuccess: (result) => {
      toast({ variant: "success", title: t("topDocumentsPrepared") });
      navigate(result.urls.rag);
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

function ProjectSkeleton() {
  return (
    <>
      <Skeleton className="mb-6 h-9 w-72" />
      <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-20 w-full" />
        ))}
      </div>
      <Skeleton className="mb-6 h-80 w-full" />
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <Skeleton className="h-64 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    </>
  );
}
