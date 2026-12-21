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
  DossierStepper,
  NextStepHint,
  type DossierStepItem,
} from "@/components/dossier/dossier-stepper";
import {
  AskTopDocsButton,
  ProjectOverviewPanel,
  ProjectOverviewSkeleton,
  SeeAllDocumentsButton,
} from "@/components/project/project-overview-panel";
import { useOpenAsk } from "@/hooks/use-open-ask";
import { useProjectOverview } from "@/hooks/use-project-overview";
import { useQuestionsAsked } from "@/hooks/use-questions-asked";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { corpusMessages } from "@/i18n/messages/corpus";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";
import { corpusStep, routes, type CorpusStep } from "@/lib/routes";
import { projectStepKey } from "@/lib/project-steps";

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
 * search, with the steps « Thèmes » (its figures, theme map, themes and
 * refinements) and « Interroger » (a question to each selected decision).
 * The step is in `?tab=` (`ask`; `analysis` of before opens it too). A
 * project analysing a research's decisions opens that research's dossier
 * instead.
 */
export function CorpusDossierPage() {
  const t = useT(corpusMessages);
  const td = useT(dossierMessages);
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const openAsk = useOpenAsk();
  const step = corpusStep(searchParams.get("tab"));
  const overview = useProjectOverview(projectId);
  // A link of before the steps (`?tab=caselaw`, `analysis`) is written again.
  const oldTab = searchParams.get("tab");
  useEffect(() => {
    if (oldTab !== "caselaw" && oldTab !== "analysis") return;
    const next = new URLSearchParams(searchParams);
    if (oldTab === "analysis") next.set("tab", "ask");
    else next.delete("tab");
    setSearchParams(next, { replace: true });
  }, [oldTab, searchParams, setSearchParams]);

  const redirect =
    overview.data && isOverviewRedirect(overview.data) ? overview.data : null;
  useEffect(() => {
    if (redirect) navigate(routes.dossiers);
  }, [redirect, navigate]);

  const loaded =
    overview.data && !isOverviewRedirect(overview.data) ? overview.data : null;
  useDocumentTitle(loaded?.project.name ?? t("project"));
  const finished = loaded?.project.is_finish ?? false;
  const questions = useQuestionsAsked(finished ? projectId : null);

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
        to={
          step === "ask"
            ? routes.dossierAsk(
                project.research_id,
                searchParams.get("rag") ?? undefined,
              )
            : routes.dossier(project.research_id, step)
        }
        replace
      />
    );
  }

  const select = (value: CorpusStep) => {
    const next = new URLSearchParams();
    if (value !== "themes") next.set("tab", value);
    setSearchParams(next, { replace: true });
  };
  const themeCount = loaded.no_clusters ? 0 : loaded.cluster_summaries.length;
  const steps: DossierStepItem<CorpusStep>[] = [
    {
      id: "themes",
      label: td("stepThemes"),
      ...(finished
        ? { state: "done", note: td("stateThemes", { count: themeCount }) }
        : { state: "running", note: td("statePreparing") }),
    },
    {
      id: "ask",
      label: td("stepAsk"),
      ...(!finished
        ? {
            state: "unavailable",
            note: td("stateNotYet"),
            reason: td("reasonThemesPreparing"),
          }
        : questions
        ? {
            state: "done",
            note: td("stateQuestions", { count: questions }),
          }
        : { state: "ready", note: td("stateAvailable") }),
    },
  ];

  return (
    <>
      <PageHeader
        breadcrumb={<BackLink />}
        title={project.name}
        description={project.natural_language_query || project.query}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={project.is_finish ? "success" : "secondary"}>
              {t(projectStepKey(project))}
            </Badge>
            {project.is_finish && (
              <SeeAllDocumentsButton projectId={projectId} overview={loaded} />
            )}
            {project.can_ask_top_docs && project.is_finish && (
              <AskTopDocsButton
                projectId={projectId}
                onReady={() => select("ask")}
              />
            )}
          </div>
        }
      />
      <DossierStepper
        label={td("dossierSteps")}
        steps={steps}
        current={step}
        onSelect={select}
      />
      {step === "themes" ? (
        <>
          <ProjectOverviewPanel
            projectId={projectId}
            overview={loaded}
            onAsk={finished ? openAsk : undefined}
          />
          {finished && (
            <NextStepHint
              label={td("nextAsk")}
              onClick={() => {
                select("ask");
                window.scrollTo({ top: 0, left: 0 });
              }}
            />
          )}
        </>
      ) : (
        <AnalysisWorkspace
          projectId={projectId}
          overview={loaded}
          ragHref={(id) => routes.corpusDossier(projectId, "ask", id)}
        />
      )}
    </>
  );
}
