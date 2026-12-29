import { CircleAlert, Loader2 } from "lucide-react";

import { Progress } from "@/components/ui/progress";
import type { ProjectProgress } from "@/api/projects";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { projectFailed, projectStepKey } from "@/lib/project-steps";
import { clampPercent } from "@/lib/utils";

/**
 * A running project's progress: a bar with the decisions collected so far,
 * or an indeterminate pill naming its step.
 */
export function ProgressDisplay({
  project,
}: {
  project: { step: string; is_finish: boolean; progress: ProjectProgress };
}) {
  const t = useT(corpusMessages);
  const { progress } = project;
  const message = t(projectStepKey(project));
  if (projectFailed(project)) {
    return (
      <p className="flex items-center gap-2 text-xs font-medium text-destructive-text">
        <CircleAlert className="size-3.5" aria-hidden />
        {message}
      </p>
    );
  }
  if (progress.kind === "progress") {
    const pct = clampPercent(progress.percentage);
    return (
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>{message}</span>
          <span className="font-medium tabular-nums text-foreground">
            {progress.current}/{progress.max}
          </span>
        </div>
        <Progress value={pct} aria-label={message} />
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2 text-xs text-muted-foreground">
      <Loader2 className="size-3.5 animate-spin text-primary-text" />
      <span>{message}</span>
    </div>
  );
}
