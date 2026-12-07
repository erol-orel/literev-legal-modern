import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileText, Sparkles } from "lucide-react";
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
import { ApiError } from "@/lib/api-client";
import { routes } from "@/lib/routes";
import { formatNumber } from "@/lib/utils";

/** UI copy of the cluster card, in one place for translation. */
const TEXT = {
  fallbackTitle: "Cluster",
  documents: "documents",
  keywords: "Keywords",
  generateSummary: "Generate summary",
  summaryGenerated: "Summary generated",
  summaryUnavailable: "Summary unavailable",
  error: "Error.",
  representativeDocument: "Representative document",
  openRepresentativeDocument: "Open representative document",
};

/**
 * One cluster of the project overview: its label (or, for clusters described
 * before labels existed, its keywords), the keywords as secondary text, the
 * summary or a button to generate it, and the most central decision.
 */
export function ClusterCard({
  projectId,
  cluster,
}: {
  projectId: string;
  cluster: ClusterSummaryItem;
}) {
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
      toast({ variant: "success", title: TEXT.summaryGenerated });
    },
    onError: (error) =>
      toast({
        variant: "destructive",
        title: TEXT.summaryUnavailable,
        description:
          error instanceof ApiError ? error.messages.join(" ") : TEXT.error,
      }),
  });

  const rep = cluster.representative_document;
  // The keywords are secondary text only when a label leads the card;
  // otherwise they are the title already.
  const showKeywords = Boolean(cluster.label && cluster.keywords);

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-start gap-3">
          <span
            className="mt-1 size-3 shrink-0 rounded-full"
            style={{ backgroundColor: cluster.topic_color || "hsl(var(--muted-foreground))" }}
            aria-hidden="true"
          />
          <div className="min-w-0 flex-1">
            <CardTitle className="text-sm font-semibold leading-snug">
              {cluster.topic_label || TEXT.fallbackTitle}
            </CardTitle>
            {showKeywords && (
              <p className="mt-1 text-xs leading-snug text-muted-foreground">
                <span className="font-medium">{TEXT.keywords}:</span>{" "}
                {cluster.keywords}
              </p>
            )}
            <CardDescription className="mt-1">
              {formatNumber(cluster.total_documents)} {TEXT.documents}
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
            {TEXT.generateSummary}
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
                  {[rep.decision_type, rep.result].filter(Boolean).join(" · ") ||
                    (rep.procedure_type ? "" : TEXT.representativeDocument)}
                </span>
              </Link>
            </TooltipTrigger>
            <TooltipContent>{TEXT.openRepresentativeDocument}</TooltipContent>
          </Tooltip>
        )}
      </CardContent>
    </Card>
  );
}
