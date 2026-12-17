import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router";

import { fetchNeighbours, type ProjectOverview } from "@/api/project-overview";
import {
  AskTopDocsButton,
  SeeAllDocumentsButton,
} from "@/components/project/project-overview-panel";
import { type AskScopeOption, AskPanel } from "@/components/rag/ask-panel";
import { Card, CardContent } from "@/components/ui/card";
import { useAppContext } from "@/hooks/use-app-context";
import { corpusMessages } from "@/i18n/messages/corpus";
import { dossierMessages } from "@/i18n/messages/dossier";
import { type Translator, useT } from "@/i18n/use-t";
import { parseScope, scopeParam } from "@/lib/ask-scope";

/**
 * The sets a question can be asked to besides the selection: a decision and
 * its neighbours (when `near` is given), then each theme.
 */
function askScopes(
  overview: ProjectOverview,
  near: { documentId: number; ids: number[] } | null,
  tc: Translator<typeof corpusMessages>,
): AskScopeOption[] {
  const options: AskScopeOption[] = [];
  if (near) {
    const point = overview.map.find((p) => p.document_id === near.documentId);
    const ids = [near.documentId, ...near.ids];
    options.push({
      key: scopeParam({ kind: "near", documentId: near.documentId }),
      label: tc("scopeNear", {
        citation:
          point?.citation || point?.record_key || String(near.documentId),
        count: ids.length,
      }),
      documentIds: ids,
    });
  }
  for (const theme of overview.cluster_summaries) {
    const ids = overview.map
      .filter((p) => p.cluster_id === theme.cluster_id)
      .map((p) => p.document_id);
    if (ids.length === 0) continue;
    options.push({
      key: scopeParam({ kind: "theme", clusterId: theme.cluster_id }),
      label: tc("scopeTheme", { title: theme.topic_label, count: ids.length }),
      documentIds: ids,
    });
  }
  return options;
}

/**
 * « Interroger »: one question asked to each decision of a set: the
 * selection, a theme, or a decision and its neighbours in meaning (kept in
 * `?scope=`, see `lib/ask-scope.ts`). The question shown is in `?rag=`, so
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
  const tc = useT(corpusMessages);
  const { api: apiUrls } = useAppContext();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const ragId = searchParams.get("rag") ?? undefined;
  const scope = parseScope(searchParams.get("scope"));
  const near = scope?.kind === "near" ? scope.documentId : null;
  const neighbours = useQuery({
    queryKey: ["neighbours", projectId, near],
    queryFn: () => fetchNeighbours(apiUrls, projectId, near!),
    enabled: near !== null,
    staleTime: Infinity,
  });
  const scopes = askScopes(
    overview,
    near !== null && neighbours.data
      ? {
          documentId: near,
          ids: neighbours.data.neighbours.map((n) => n.document_id),
        }
      : null,
    tc,
  );
  const setScope = (key: string | null) => {
    const next = new URLSearchParams(searchParams);
    if (key === null) next.delete("scope");
    else next.set("scope", key);
    setSearchParams(next, { replace: true });
  };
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
      scopes={scopes}
      scope={scope ? scopeParam(scope) : null}
      onScope={setScope}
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
