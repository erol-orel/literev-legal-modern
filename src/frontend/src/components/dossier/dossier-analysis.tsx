import { MessagesSquare } from "lucide-react";

import { isOverviewRedirect } from "@/api/project-overview";
import type { Research } from "@/api/research";
import { LoadError } from "@/components/common/load-error";
import { AnalysisWorkspace } from "@/components/dossier/analysis-workspace";
import { useProjectOverview } from "@/hooks/use-project-overview";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";
import { projectFailed } from "@/lib/project-steps";
import { routes } from "@/lib/routes";

/**
 * « Interroger » of a research dossier: one question asked to each selected
 * decision of its corpus analysis; before there is one, where to start it
 * (« Thèmes »).
 */
export function DossierAnalysis({
  research,
  onOpenThemes,
}: {
  research: Research;
  onOpenThemes: () => void;
}) {
  const t = useT(dossierMessages);
  const analysis = research.analysis;
  if (!analysis) {
    return (
      <EmptyState
        icon={MessagesSquare}
        title={t("analysisNone")}
        description={t("analysisNoneBody")}
        action={
          <Button variant="outline" onClick={onOpenThemes}>
            {t("goToThemes")}
          </Button>
        }
        className="py-10"
      />
    );
  }
  return (
    <ResearchAnalysisWorkspace
      researchId={research.id}
      projectId={String(analysis.project_id)}
      onOpenThemes={onOpenThemes}
    />
  );
}

function ResearchAnalysisWorkspace({
  researchId,
  projectId,
  onOpenThemes,
}: {
  researchId: number;
  projectId: string;
  onOpenThemes: () => void;
}) {
  const t = useT(dossierMessages);
  const overview = useProjectOverview(projectId);
  const data =
    overview.data && !isOverviewRedirect(overview.data) ? overview.data : null;
  if (!data && overview.isError) {
    return (
      <LoadError
        title={t("themesLoadFailed")}
        error={overview.error}
        retrying={overview.isFetching}
        onRetry={() => void overview.refetch()}
      />
    );
  }
  if (!data) return <Skeleton className="h-64 w-full" />;
  if (projectFailed(data.project)) {
    return (
      <EmptyState
        icon={MessagesSquare}
        title={t("themesFailedTitle")}
        action={
          <Button variant="outline" onClick={onOpenThemes}>
            {t("goToThemes")}
          </Button>
        }
        className="py-10"
      />
    );
  }
  return (
    <AnalysisWorkspace
      projectId={projectId}
      overview={data}
      ragHref={(id) => routes.dossierAsk(researchId, id)}
    />
  );
}
