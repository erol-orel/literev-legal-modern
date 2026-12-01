import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ComponentProps, ReactNode } from "react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";

/** Shows the current location so tests can assert on navigation. */
export function LocationProbe() {
  const location = useLocation();
  return (
    <div data-testid="location">
      {location.pathname}
      {location.search}
    </div>
  );
}

/**
 * Providers used by the research tests: a fresh query client (no retries),
 * tooltips, toasts and a memory router. `path` registers the element under a
 * route pattern so `useParams` works; `initialEntries` gives the router a
 * history (the last entry is the current page).
 */
export function TestProviders({
  children,
  initialEntry = "/",
  initialEntries,
  path,
  client,
}: {
  children: ReactNode;
  initialEntry?: string;
  initialEntries?: ComponentProps<typeof MemoryRouter>["initialEntries"];
  path?: string;
  client?: QueryClient;
}) {
  const queryClient =
    client ??
    new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const entries = initialEntries ?? [initialEntry];
  const index = Math.max(entries.length - 1, 0);
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={0}>
        <MemoryRouter initialEntries={entries} initialIndex={index}>
          {path ? (
            <Routes>
              <Route path={path} element={children} />
              <Route path="*" element={null} />
            </Routes>
          ) : (
            children
          )}
          <LocationProbe />
        </MemoryRouter>
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>
  );
}
