import type { ReactNode } from "react";

import { useAppContext } from "@/hooks/use-app-context";
import { assignLocation, currentPath } from "@/lib/navigation";
import { routes } from "@/lib/routes";

/**
 * Client-side mirror of Django's `LoginRequiredMixin`. Django remains the
 * source of truth for access control; this only avoids flashing an
 * authenticated shell before the server redirect completes.
 */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { user } = useAppContext();

  if (!user.isAuthenticated) {
    assignLocation(routes.login(currentPath()));
    return null;
  }

  return <>{children}</>;
}
