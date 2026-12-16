import { useQuery } from "@tanstack/react-query";

import {
  fetchProjectOverview,
  isOverviewRedirect,
} from "@/api/project-overview";
import { useAppContext } from "@/hooks/use-app-context";

/**
 * A project's overview, polled every 8 s until its pipeline ends. One query
 * per project, shared by the tabs of its dossier.
 */
export function useProjectOverview(projectId: string | number) {
  const { api: apiUrls } = useAppContext();
  return useQuery({
    queryKey: ["overview", String(projectId)],
    queryFn: () => fetchProjectOverview(apiUrls, projectId),
    refetchInterval: (query) => {
      const data = query.state.data;
      if (data && !isOverviewRedirect(data) && data.project.is_finish) {
        return false;
      }
      return 8_000;
    },
  });
}
