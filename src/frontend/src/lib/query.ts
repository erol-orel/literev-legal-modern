import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";

import { redirectIfSignedOut } from "@/lib/session";

/**
 * A TanStack Query client with the app's defaults. Retries are disabled
 * because these endpoints are user-scoped and mutate real projects — a failed
 * request should surface, not silently repeat — and window-focus refetches are
 * off so long-lived pages (project overview, RAG) don't reload on every tab
 * switch. Pages that need freshness opt in with their own `refetchInterval`.
 * Any query or mutation refused for lack of a session (401/403) sends the
 * user to log in again once allauth confirms the session ended.
 */
export function createQueryClient(): QueryClient {
  const onError = (error: unknown) => void redirectIfSignedOut(error);
  return new QueryClient({
    queryCache: new QueryCache({ onError }),
    mutationCache: new MutationCache({ onError }),
    defaultOptions: {
      queries: {
        retry: false,
        refetchOnWindowFocus: false,
        staleTime: 30_000,
      },
      // Offline, a request fails at once and says so; by default it would
      // wait in silence and be sent when the connection comes back.
      mutations: { networkMode: "always" },
    },
  });
}

/** The app's shared client. */
export const queryClient = createQueryClient();
