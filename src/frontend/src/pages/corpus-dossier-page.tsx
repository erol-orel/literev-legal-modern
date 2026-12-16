import { ArrowLeft } from "lucide-react";
import { useEffect } from "react";
import {
  Link,
  Navigate,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router";

import { isOverviewRedirect } from "@/api/project-overview";
import { PageHeader } from "@/components/common/page-header";
import { AnalysisWorkspace } from "@/components/dossier/analysis-workspace";
import {
  AskTopDocsButton,
  ProjectOverviewPanel,
  ProjectOverviewSkeleton,
  SeeAllDocumentsButton,
} from "@/components/project/project-overview-panel";
import { useProjectOverview } from "@/hooks/use-project-overview";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { corpusMessages } from "@/i18n/messages/corpus";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";
import { corpusTab, routes, type CorpusTab } from "@/lib/routes";

function BackLink() {
  const t = useT(corpusMessages);
  return (
    <Button asChild variant="ghost" size="sm" className="-ml-2 h-7">
      <Link to={routes.dossiers}>
        <ArrowLeft className="size-4" /> {t("backToDossiers")}
      </Link>
    </Button>
  );
}

/**
 * `/dossiers/corpus/:projectId` — a corpus dossier: a project of the keyword
 * search, with the tabs « Jurisprudence » (its figures, cluster map,
 * clusters and refinements) and « Analyse » (a question to each selected
 * decision). The tab is in `?tab=`. A project analysing a research's
 * decisions opens that research's dossier instead.
 */
export function CorpusDossierPage() {
  const t = useT(corpusMessages);
  const td = useT(dossierMessages);
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = corpusTab(searchParams.get("tab"));
  const overview = useProjectOverview(projectId);

  const redirect =
    overview.data && isOverviewRedirect(overview.data) ? overview.data : null;
  useEffect(() => {
    if (redirect) navigate(routes.dossiers);
  }, [redirect, navigate]);

  const loaded =
    overview.data && !isOverviewRedirect(overview.data) ? overview.data : null;
  useDocumentTitle(loaded?.project.name ?? t("project"));

  if (overview.isLoading) {
    return (
      <>
        <Skeleton className="mb-6 h-9 w-72" />
        <ProjectOverviewSkeleton />
      </>
    );
  }

  if (overview.isError || !loaded) {
    return (
      <>
        <PageHeader breadcrumb={<BackLink />} title={t("project")} />
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {t(redirect ? "stillCollecting" : "projectLoadFailed")}
          </CardContent>
        </Card>
      </>
    );
  }

  const { project } = loaded;
  if (project.research_id != null) {
    return (
      <Navigate
        to={routes.dossier(
          project.research_id,
          tab,
          searchParams.get("rag") ?? undefined,
        )}
        replace
      />
    );
  }

  const setTab = (value: string) => {
    const next = new URLSearchParams();
    if (value !== "caselaw") next.set("tab", value as CorpusTab);
    setSearchParams(next, { replace: true });
  };

  return (
    <>
      <PageHeader
        breadcrumb={<BackLink />}
        title={project.name}
        description={project.natural_language_query || project.query}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={project.is_finish ? "success" : "secondary"}>
              {project.step_label}
            </Badge>
            {project.is_finish && (
              <SeeAllDocumentsButton projectId={projectId} overview={loaded} />
            )}
            {project.can_ask_top_docs && project.is_finish && (
              <AskTopDocsButton
                projectId={projectId}
                onReady={() => setTab("analysis")}
              />
            )}
          </div>
        }
      />
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList aria-label={td("dossierTabs")} className="mb-4">
          <TabsTrigger value="caselaw">{td("tabCaseLaw")}</TabsTrigger>
          <TabsTrigger value="analysis">{td("tabAnalysis")}</TabsTrigger>
        </TabsList>
        <TabsContent value="caselaw">
          <ProjectOverviewPanel projectId={projectId} overview={loaded} />
        </TabsContent>
        <TabsContent value="analysis">
          <AnalysisWorkspace
            projectId={projectId}
            overview={loaded}
            ragHref={(id) => routes.corpusDossier(projectId, "analysis", id)}
          />
        </TabsContent>
      </Tabs>
    </>
  );
}
