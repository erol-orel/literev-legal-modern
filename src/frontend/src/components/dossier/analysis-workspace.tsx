import { useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router";

import { type ProjectOverview } from "@/api/project-overview";
import {
  AskTopDocsButton,
  SeeAllDocumentsButton,
} from "@/components/project/project-overview-panel";
import { AskPanel } from "@/components/rag/ask-panel";
import { Card, CardContent } from "@/components/ui/card";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";

/**
 * « Interroger »: one question asked to each selected decision of a project
 * (the corpus analysis of a dossier). The question shown is in `?rag=`, so
 * a reload or a shared link opens it. `ragHref` is the link to one.
 */
export function AnalysisWorkspace({
  projectId,
  overview,
  ragHref,
}: {
  projectId: string;
  overview: ProjectOverview;
  ragHref: (id: number) => string;
}) {
  const t = useT(dossierMessages);
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const ragId = searchParams.get("rag") ?? undefined;
  const openRag = (id: number | undefined) => {
    const next = new URLSearchParams(searchParams);
    if (id === undefined) next.delete("rag");
    else next.set("rag", String(id));
    setSearchParams(next);
  };

  if (!overview.project.is_finish) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-sm text-muted-foreground">
          {t("analysisPreparing")}
        </CardContent>
      </Card>
    );
  }

  return (
    <AskPanel
      projectId={projectId}
      ragId={ragId}
      ragHref={ragHref}
      onOpenRag={openRag}
      noSelection={
        <Card className="border-primary/30 bg-primary/5">
          <CardContent className="space-y-3 py-4">
            <div>
              <p className="text-sm font-medium text-foreground">
                {t("analysisChooseTitle")}
              </p>
              <p className="text-sm text-muted-foreground">
                {t("analysisChooseBody")}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <AskTopDocsButton
                projectId={projectId}
                onReady={() =>
                  void queryClient.invalidateQueries({
                    queryKey: ["rag-context", projectId],
                  })
                }
              />
              <SeeAllDocumentsButton
                projectId={projectId}
                overview={overview}
              />
            </div>
          </CardContent>
        </Card>
      }
    />
  );
}
