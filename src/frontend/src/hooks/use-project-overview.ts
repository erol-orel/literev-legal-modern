import { useQuery } from "@tanstack/react-query";

import {
  fetchProjectOverview,
  isOverviewRedirect,
} from "@/api/project-overview";
import { useAppContext } from "@/hooks/use-app-context";

/**
 * A project's overview, polled every 8 s until its pipeline ends or a request
 * fails (deleted project, session ended: polling on would only fail). One query
 * per project, shared by the steps of its dossier. Nothing is fetched while
 * `projectId` is null (a dossier without themes yet).
 */
export function useProjectOverview(projectId: string | number | null) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["overview", String(projectId)],
    queryFn: () => fetchProjectOverview(apiUrls, projectId ?? ""),
    enabled: projectId != null,
    refetchInterval: (query) => {
      if (query.state.status === "error") return false;
      const data = query.state.data;
      if (data && !isOverviewRedirect(data) && data.project.is_finish) {
        return false;
      }
      return 8_000;
    },
  });
}
