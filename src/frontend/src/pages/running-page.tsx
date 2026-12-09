import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderOpen, Inbox, RotateCcw, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { PageHeader } from "@/components/common/page-header";
import { ProgressDisplay } from "@/components/common/progress-display";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useAppContext } from "@/hooks/use-app-context";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { useToast } from "@/hooks/use-toast";
import {
  deleteProject,
  fetchRunningProjects,
  restartRunningProject,
  type ProjectListItem,
} from "@/api/projects";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { routes } from "@/lib/routes";

/** The projects still collecting, clustering or answering. */
export function RunningPage() {
  const t = useT(corpusMessages);
  useDocumentTitle(t("runningTitle"));
  const { api: apiUrls } = useAppContext();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [pendingDelete, setPendingDelete] = useState<ProjectListItem | null>(
    null,
  );

  const running = useQuery({
    queryKey: ["running"],
    queryFn: () => fetchRunningProjects(apiUrls),
    refetchInterval: 10_000,
  });

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ["running"] });

  const notifyError = (error: unknown) =>
    toast({
      variant: "destructive",
      title: t("actionFailed"),
      description:
        error instanceof ApiError
          ? error.messages.join(" ")
          : t("unexpectedError"),
    });

  const restart = useMutation({
    mutationFn: (id: number) => restartRunningProject(apiUrls, id),
    onSuccess: () => {
      toast({ variant: "success", title: t("restartRequested") });
      invalidate();
    },
    onError: notifyError,
  });

  const remove = useMutation({
    mutationFn: (id: number) => deleteProject(apiUrls, id),
    onSuccess: () => {
      toast({ variant: "success", title: t("projectDeleted") });
      setPendingDelete(null);
      invalidate();
    },
    onError: notifyError,
  });

  const projects = running.data?.projects ?? [];

  return (
    <>
      <PageHeader
        title={t("runningTitle")}
        description={t("runningDescription")}
      />

      {running.isLoading ? (
        <div className="space-y-4">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-28 w-full" />
          ))}
        </div>
      ) : running.isError && !running.data ? (
        <Alert variant="destructive">
          <AlertTitle>{t("runningFailed")}</AlertTitle>
          <AlertDescription>
            {running.error instanceof ApiError
              ? running.error.messages.join(" ")
              : t("pleaseRetry")}
          </AlertDescription>
        </Alert>
      ) : projects.length === 0 ? (
        <EmptyState
          icon={Inbox}
          title={t("nothingRunning")}
          description={t("nothingRunningBody")}
          action={
            <Button asChild>
              <Link to={routes.newProject}>{t("newProject")}</Link>
            </Button>
          }
        />
      ) : (
        <div className="space-y-4">
          {projects.map((project) => (
            <Card key={project.id}>
              <CardContent className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center">
                <div className="min-w-0 flex-1 space-y-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="truncate text-base font-semibold text-foreground">
                      {project.name}
                    </h2>
                    <Badge variant="secondary">{project.step_label}</Badge>
                    {project.is_shared && (
                      <Badge variant="muted">{t("shared")}</Badge>
                    )}
                  </div>
                  <div className="max-w-xl">
                    <ProgressDisplay progress={project.progress} />
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {t("processedOf", {
                      processed: project.processed_documents,
                      total: project.total_documents,
                    })}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  {project.can_open_project && (
                    <Button asChild variant="outline" size="sm">
                      <Link to={project.project_url}>
                        <FolderOpen className="size-4" /> {t("open")}
                      </Link>
                    </Button>
                  )}
                  {project.can_restart && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => restart.mutate(project.id)}
                      disabled={restart.isPending}
                    >
                      <RotateCcw className="size-4" /> {t("restart")}
                    </Button>
                  )}
                  {project.can_delete && (
                    <Button
                      variant="ghost"
                      size="icon"
                      className="text-destructive-text hover:bg-destructive/10 hover:text-destructive-text"
                      onClick={() => setPendingDelete(project)}
                      aria-label={t("deleteNamed", { name: project.name })}
                    >
                      <Trash2 className="size-4" />
                    </Button>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <ConfirmDialog
        open={pendingDelete !== null}
        title={t("deleteProjectTitle")}
        description={
          pendingDelete
            ? t("deleteProjectBody", { name: pendingDelete.name })
            : ""
        }
        confirmLabel={t("delete")}
        destructive
        loading={remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => pendingDelete && remove.mutate(pendingDelete.id)}
      />
    </>
  );
}
