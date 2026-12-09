import { PanelLeftClose, PanelLeftOpen, X } from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { useEffect, useId } from "react";
import { Link, useLocation } from "react-router";

import { Logo } from "@/components/layout/logo";
import {
  CORPUS_GROUP_LABEL,
  CORPUS_NAV,
  COVERAGE_NAV,
  isNavActive,
  RESEARCH_NAV,
  type NavItem,
} from "@/components/layout/nav-items";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useAppContext } from "@/hooks/use-app-context";
import { shellMessages } from "@/i18n/messages/shell";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";
import { cn } from "@/lib/utils";

function NavEntry({
  item,
  active,
  collapsed,
  featured = false,
  onNavigate,
}: {
  item: NavItem;
  active: boolean;
  collapsed: boolean;
  featured?: boolean;
  onNavigate?: () => void;
}) {
  const t = useT(shellMessages);
  const Icon = item.icon;
  const link = (
    <Link
      to={item.to}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      className={cn(
        "group relative flex items-center gap-3 rounded-lg text-sm font-medium transition-colors focus-visible:ring-offset-sidebar",
        collapsed ? "mx-auto size-10 justify-center" : "px-2.5",
        !collapsed && (featured ? "py-2" : "h-9"),
        active
          ? "bg-sidebar-accent text-sidebar-accent-foreground shadow-soft ring-1 ring-sidebar-border"
          : "text-sidebar-foreground hover:bg-sidebar-accent/70 hover:text-sidebar-accent-foreground",
      )}
    >
      {active && (
        <span
          aria-hidden
          className={cn(
            "absolute top-1/2 h-5 w-0.75 -translate-y-1/2 rounded-full bg-primary",
            collapsed ? "-left-3.5" : "-left-3",
          )}
        />
      )}
      <span
        aria-hidden
        className={cn(
          "flex shrink-0 items-center justify-center transition-colors",
          featured
            ? "size-7 rounded-md bg-primary/15 text-primary-text ring-1 ring-inset ring-primary/25"
            : cn(
                "size-5",
                active
                  ? "text-primary-text"
                  : "text-sidebar-muted group-hover:text-sidebar-accent-foreground",
              ),
        )}
      >
        <Icon className="size-[1.05rem]" />
      </span>
      <span className={collapsed ? "sr-only" : "min-w-0 flex-1"}>
        <span className="block truncate">{t(item.label)}</span>
        {featured && !collapsed && (
          <span className="block truncate text-xs font-normal text-sidebar-muted">
            {t(item.description)}
          </span>
        )}
      </span>
    </Link>
  );

  if (!collapsed) return link;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{link}</TooltipTrigger>
      <TooltipContent side="right" sideOffset={10}>
        {t(item.label)}
      </TooltipContent>
    </Tooltip>
  );
}

/**
 * The main navigation: Research first and prominent, then the corpus-review
 * workflow as a group. Shared by the desktop rail and the mobile drawer.
 */
function SidebarNav({
  collapsed,
  onNavigate,
}: {
  collapsed: boolean;
  onNavigate?: () => void;
}) {
  const t = useT(shellMessages);
  const { pathname } = useLocation();
  const groupId = useId();
  return (
    <nav
      aria-label={t("mainNavigation")}
      className={cn(
        "flex-1 overflow-y-auto py-3",
        collapsed ? "px-2" : "px-3",
      )}
    >
      <NavEntry
        item={RESEARCH_NAV}
        active={isNavActive(RESEARCH_NAV, pathname)}
        collapsed={collapsed}
        featured
        onNavigate={onNavigate}
      />
      <div className="mt-6">
        <p
          id={groupId}
          className={
            collapsed
              ? "sr-only"
              : "px-2.5 pb-1.5 text-[0.68rem] font-semibold uppercase tracking-[0.12em] text-sidebar-muted"
          }
        >
          {t(CORPUS_GROUP_LABEL)}
        </p>
        {collapsed && (
          <div aria-hidden className="mx-3 mb-2 h-px bg-sidebar-border" />
        )}
        <ul aria-labelledby={groupId} className="space-y-0.5">
          {CORPUS_NAV.map((item) => (
            <li key={item.to}>
              <NavEntry
                item={item}
                active={isNavActive(item, pathname)}
                collapsed={collapsed}
                onNavigate={onNavigate}
              />
            </li>
          ))}
        </ul>
      </div>
      <div className="mt-6">
        {collapsed && (
          <div aria-hidden className="mx-3 mb-2 h-px bg-sidebar-border" />
        )}
        <NavEntry
          item={COVERAGE_NAV}
          active={isNavActive(COVERAGE_NAV, pathname)}
          collapsed={collapsed}
          onNavigate={onNavigate}
        />
      </div>
    </nav>
  );
}

function VersionNote() {
  const { appVersion } = useAppContext();
  return (
    <p className="truncate text-xs text-sidebar-muted">
      LiteRev Legal{appVersion ? ` · v${appVersion}` : ""}
    </p>
  );
}

/**
 * The desktop rail: expanded with labels, or collapsed to icons (4.25rem;
 * the shell pads its content by the same width).
 */
export function Sidebar({
  collapsed,
  onToggleCollapsed,
}: {
  collapsed: boolean;
  onToggleCollapsed: () => void;
}) {
  const t = useT(shellMessages);
  const toggleLabel = t(collapsed ? "expandNavigation" : "collapseNavigation");
  const ToggleIcon = collapsed ? PanelLeftOpen : PanelLeftClose;
  return (
    <aside
      id="app-sidebar"
      className={cn(
        "fixed inset-y-0 left-0 z-40 hidden flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200 ease-out lg:flex print:hidden",
        collapsed ? "w-17" : "w-64",
      )}
    >
      <div
        className={cn(
          "flex h-14 shrink-0 items-center",
          collapsed ? "justify-center" : "px-4",
        )}
      >
        <Link
          to={routes.research}
          className="rounded-lg focus-visible:ring-offset-sidebar"
        >
          <Logo compact={collapsed} />
        </Link>
      </div>

      <SidebarNav collapsed={collapsed} />

      <div
        className={cn(
          "flex shrink-0 items-center gap-2 border-t border-sidebar-border py-3",
          collapsed ? "justify-center px-2" : "justify-between px-4",
        )}
      >
        {!collapsed && <VersionNote />}
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              onClick={onToggleCollapsed}
              aria-label={toggleLabel}
              aria-expanded={!collapsed}
              aria-controls="app-sidebar"
              className="flex size-8 shrink-0 items-center justify-center rounded-md text-sidebar-muted transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-offset-sidebar"
            >
              <ToggleIcon className="size-4" aria-hidden />
            </button>
          </TooltipTrigger>
          <TooltipContent side="right" sideOffset={10}>
            {toggleLabel}
          </TooltipContent>
        </Tooltip>
      </div>
    </aside>
  );
}

/**
 * The navigation on small screens: a modal drawer (focus kept inside,
 * Escape and the scrim close it) that closes on navigation, and when the
 * window grows wide enough for the rail.
 */
export function MobileNav({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const t = useT(shellMessages);
  useEffect(() => {
    if (!open || typeof window.matchMedia !== "function") return;
    const wide = window.matchMedia("(min-width: 1024px)");
    const onChange = (event: MediaQueryListEvent) => {
      if (event.matches) onClose();
    };
    wide.addEventListener?.("change", onChange);
    return () => wide.removeEventListener?.("change", onChange);
  }, [open, onClose]);

  return (
    <DialogPrimitive.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/40 backdrop-blur-sm data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 lg:hidden" />
        <DialogPrimitive.Content
          aria-describedby={undefined}
          className="fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col border-r border-sidebar-border bg-sidebar shadow-elevated duration-200 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left lg:hidden"
        >
          <DialogPrimitive.Title className="sr-only">
            {t("navigation")}
          </DialogPrimitive.Title>
          <div className="flex h-14 shrink-0 items-center justify-between px-4">
            <Link
              to={routes.research}
              onClick={onClose}
              className="rounded-lg focus-visible:ring-offset-sidebar"
            >
              <Logo />
            </Link>
            <DialogPrimitive.Close
              aria-label={t("closeNavigation")}
              className="flex size-9 items-center justify-center rounded-md text-sidebar-muted hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-offset-sidebar"
            >
              <X className="size-5" aria-hidden />
            </DialogPrimitive.Close>
          </div>
          <SidebarNav collapsed={false} onNavigate={onClose} />
          <div className="border-t border-sidebar-border px-4 py-3">
            <VersionNote />
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
