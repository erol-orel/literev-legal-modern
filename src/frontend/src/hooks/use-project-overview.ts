import { useQuery } from "@tanstack/react-query";

import {
  fetchProjectOverview,
  isOverviewRedirect,
} from "@/api/project-overview";
import { useAppContext } from "@/hooks/use-app-context";
import { retryDelay, retryTransient } from "@/lib/errors";
import { projectFailed } from "@/lib/project-steps";

/**
 * A project's overview, polled every 8 s until its pipeline ends or fails, or
 * a request fails for good (deleted project, session ended, or a server error
 * that outlasted the retries: the page then offers to try again). One query
 * per project, shared by the steps of its dossier. Nothing is fetched while
 * `projectId` is null (a dossier without themes yet).
 */
export function useProjectOverview(projectId: string | number | null) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["overview", String(projectId)],
    queryFn: () => fetchProjectOverview(apiUrls, projectId ?? ""),
    enabled: projectId != null,
    retry: retryTransient,
    retryDelay,
    refetchInterval: (query) => {
      if (query.state.status === "error") return false;
      const data = query.state.data;
      if (
        data &&
        !isOverviewRedirect(data) &&
        (data.project.is_finish || projectFailed(data.project))
      ) {
        return false;
      }
      return 8_000;
    },
  });
}
