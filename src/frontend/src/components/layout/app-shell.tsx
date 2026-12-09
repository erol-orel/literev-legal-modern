import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router";

import { RequireAuth } from "@/components/auth/require-auth";
import { ErrorBoundary } from "@/components/common/error-boundary";
import { MobileNav, Sidebar } from "@/components/layout/sidebar";
import { Topbar } from "@/components/layout/topbar";
import { useSidebarCollapsed } from "@/hooks/use-sidebar-collapsed";
import { shellMessages } from "@/i18n/messages/shell";
import { useT } from "@/i18n/use-t";
import { cn } from "@/lib/utils";

// Loaded the first time it opens: most visits never use it.
const CommandPalette = lazy(() =>
  import("@/components/command/command-palette").then((module) => ({
    default: module.CommandPalette,
  })),
);

/** ⌘K on macOS, Ctrl+K elsewhere. */
function isPaletteShortcut(event: KeyboardEvent): boolean {
  return (
    (event.metaKey || event.ctrlKey) &&
    !event.altKey &&
    !event.shiftKey &&
    event.key.toLowerCase() === "k"
  );
}

function ShellLayout() {
  const t = useT(shellMessages);
  const [navOpen, setNavOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  // Mounted from its first opening on, so that it can animate closed.
  const [paletteMounted, setPaletteMounted] = useState(false);
  const [collapsed, toggleCollapsed] = useSidebarCollapsed();
  const { pathname } = useLocation();
  const closeNav = useCallback(() => setNavOpen(false), []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!isPaletteShortcut(event)) return;
      event.preventDefault();
      setPaletteMounted(true);
      setPaletteOpen((open) => !open);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  return (
    <div className="min-h-screen bg-background">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-60 focus:rounded-lg focus:bg-card focus:px-3 focus:py-2 focus:text-sm focus:font-medium focus:shadow-elevated"
      >
        {t("skipToContent")}
      </a>
      <Sidebar collapsed={collapsed} onToggleCollapsed={toggleCollapsed} />
      <MobileNav open={navOpen} onClose={closeNav} />
      <div
        className={cn(
          "flex min-h-screen flex-col transition-[padding] duration-200 ease-out print:pl-0!",
          collapsed ? "lg:pl-17" : "lg:pl-64",
        )}
      >
        <Topbar
          onOpenNav={() => setNavOpen(true)}
          onOpenCommand={() => {
            setPaletteMounted(true);
            setPaletteOpen(true);
          }}
        />
        <main
          id="main"
          tabIndex={-1}
          className="flex-1 px-4 py-6 outline-hidden sm:px-6 lg:px-8 lg:py-8 print:p-0"
        >
          <div className="mx-auto w-full max-w-6xl">
            {/* A crashing page keeps the navigation usable. */}
            <ErrorBoundary resetKey={pathname}>
              <Outlet />
            </ErrorBoundary>
          </div>
        </main>
      </div>
      {paletteMounted && (
        <Suspense fallback={null}>
          <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
        </Suspense>
      )}
    </div>
  );
}

/**
 * Authenticated application shell: the navigation rail (collapsible on
 * desktop, a drawer on small screens), the sticky top bar, the routed page
 * and the command palette (⌘K / Ctrl+K).
 */
export function AppShell() {
  return (
    <RequireAuth>
      <ShellLayout />
    </RequireAuth>
  );
}
