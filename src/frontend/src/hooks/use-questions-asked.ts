import { useQuery } from "@tanstack/react-query";

import { fetchRagContext } from "@/api/rag";
import { useAppContext } from "@/hooks/use-app-context";

/**
 * How many questions a project's decisions were asked (« Interroger »), from
 * the context the question panel reads too; null until known, or while
 * `projectId` is null.
 */
export function useQuestionsAsked(projectId: string | null): number | null {
  const { api: apiUrls } = useAppContext();
  const context = useQuery({
    queryKey: ["rag-context", projectId, null],
    queryFn: () => fetchRagContext(apiUrls, projectId ?? ""),
    enabled: projectId != null,
  });
  const history = context.data?.history;
  return Array.isArray(history) ? history.length : null;
}
