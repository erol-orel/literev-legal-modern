import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileText, ListFilter, MessagesSquare, Sparkles } from "lucide-react";
import { Link } from "react-router";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Spinner } from "@/components/ui/spinner";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useAppContext } from "@/hooks/use-app-context";
import { useToast } from "@/hooks/use-toast";
import {
  generateProjectClusterSummary,
  type ClusterSummaryItem,
  type ProjectOverview,
} from "@/api/project-overview";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { routes } from "@/lib/routes";

/**
 * One cluster of the project overview: its label (or, for clusters described
 * before labels existed, its keywords), the keywords as secondary text, the
 * summary or a button to generate it, and the most central decision.
 * `colour` is the theme's colour on the map; `plain` (a research dossier)
 * leaves the keywords out, the title and summary saying what it is about.
 */
export function ClusterCard({
  projectId,
  cluster,
  onAsk,
  onShowDecisions,
  colour,
  plain = false,
}: {
  projectId: string;
  cluster: ClusterSummaryItem;
  /** Opens « Interroger » on this theme's decisions; none: no button. */
  onAsk?: () => void;
  /** Lists this theme's decisions in « Décisions »; none: no button. */
  onShowDecisions?: () => void;
  colour?: string;
  plain?: boolean;
}) {
  const t = useT(corpusMessages);
  const { api: apiUrls } = useAppContext();
  const { toast } = useToast();
  const queryClient = useQueryClient();

  const summarize = useMutation({
    mutationFn: () =>
      generateProjectClusterSummary(apiUrls, projectId, cluster.cluster_id),
    onSuccess: (result) => {
      queryClient.setQueryData<ProjectOverview>(
        ["overview", projectId],
        (prev) =>
          prev
            ? {
                ...prev,
                cluster_summaries: prev.cluster_summaries.map((c) =>
                  c.cluster_id === cluster.cluster_id ? result.cluster : c,
                ),
              }
            : prev,
      );
      toast({ variant: "success", title: t("summaryGenerated") });
    },
    onError: (error) =>
      toast({
        variant: "destructive",
        title: t("summaryUnavailable"),
        description:
          error instanceof ApiError
            ? error.messages.join(" ")
            : t("unexpectedError"),
      }),
  });

  const rep = cluster.representative_document;
  // The keywords are secondary text only when a label leads the card;
  // otherwise they are the title already.
  const showKeywords = !plain && Boolean(cluster.label && cluster.keywords);

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-start gap-3">
          {colour && (
            <span
              aria-hidden
              className="mt-1 size-3 shrink-0 rounded-full"
              style={{ background: colour }}
            />
          )}
          <div className="min-w-0 flex-1">
            <CardTitle className="text-sm font-semibold leading-snug">
              {cluster.topic_label || t("cluster")}
            </CardTitle>
            {showKeywords && (
              <p className="mt-1 text-xs leading-snug text-muted-foreground">
                <span className="font-medium">{t("keywordsLabel")}</span>{" "}
                {cluster.keywords}
              </p>
            )}
            <CardDescription className="mt-1">
              {t("documentCount", { count: cluster.total_documents })}
            </CardDescription>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {cluster.summary_text ? (
          <p className="text-sm leading-relaxed text-foreground/90">
            {cluster.summary_text}
          </p>
        ) : (
          <Button
            variant="outline"
            size="sm"
            onClick={() => summarize.mutate()}
            disabled={summarize.isPending}
          >
            {summarize.isPending ? (
              <Spinner className="size-4" />
            ) : (
              <Sparkles className="size-4 text-primary-text" />
            )}
            {t("generateSummary")}
          </Button>
        )}

        {rep && (
          <Tooltip>
            <TooltipTrigger asChild>
              <Link
                to={routes.document(rep.id)}
                className="flex items-center gap-2 rounded-md border bg-muted/40 p-2 text-xs text-muted-foreground transition-colors hover:bg-accent"
              >
                <FileText className="size-3.5 shrink-0" />
                {rep.procedure_type && (
                  <Badge variant="outline" className="shrink-0 font-normal">
                    {rep.procedure_type}
                  </Badge>
                )}
                <span className="truncate">
                  {[rep.decision_type, rep.result]
                    .filter(Boolean)
                    .join(" · ") ||
                    (rep.procedure_type ? "" : t("representativeDocument"))}
                </span>
              </Link>
            </TooltipTrigger>
            <TooltipContent>{t("openRepresentativeDocument")}</TooltipContent>
          </Tooltip>
        )}

        {(onAsk || onShowDecisions) && (
          <div className="flex flex-wrap gap-2">
            {onShowDecisions && (
              <Button variant="outline" size="sm" onClick={onShowDecisions}>
                <ListFilter className="size-4 text-primary-text" />
                {t("showThemeDecisions")}
              </Button>
            )}
            {onAsk && (
              <Button variant="outline" size="sm" onClick={onAsk}>
                <MessagesSquare className="size-4 text-primary-text" />
                {t("askTheme")}
              </Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
