import { ChevronRight, Menu, Search } from "lucide-react";
import { Fragment } from "react";
import { Link, useLocation } from "react-router";

import { LogoMark } from "@/components/layout/logo";
import { locationTrail } from "@/components/layout/nav-items";
import { ThemeToggle } from "@/components/layout/theme-toggle";
import { UserMenu } from "@/components/layout/user-menu";
import { Button } from "@/components/ui/button";
import { LanguageSwitcher } from "@/components/layout/language-switcher";
import { useAppContext } from "@/hooks/use-app-context";
import { shellMessages } from "@/i18n/messages/shell";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

/** The palette shortcut as this platform writes it. */
const SHORTCUT =
  typeof navigator !== "undefined" &&
  /Mac|iPhone|iPad|iPod/.test(navigator.userAgent)
    ? "⌘K"
    : "Ctrl K";

/** Where the current page sits: "Corpus review › Projects". */
function LocationTrail() {
  const t = useT(shellMessages);
  const { pathname } = useLocation();
  const trail = locationTrail(pathname);
  if (trail.length === 0) return null;
  return (
    <p className="hidden min-w-0 items-center gap-1.5 text-sm sm:flex">
      {trail.map((part, index) => (
        <Fragment key={part}>
          {index > 0 && (
            <ChevronRight
              className="size-3.5 shrink-0 text-muted-foreground/70"
              aria-hidden
            />
          )}
          <span
            className={
              index === trail.length - 1
                ? "truncate font-medium text-foreground"
                : "truncate text-muted-foreground"
            }
          >
            {t(part)}
          </span>
        </Fragment>
      ))}
    </p>
  );
}

/**
 * The sticky, translucent top bar: the menu button and mark on small
 * screens, where the page sits, the command palette button, the theme
 * switch and the account menu.
 */
export function Topbar({
  onOpenNav,
  onOpenCommand,
}: {
  onOpenNav: () => void;
  onOpenCommand: () => void;
}) {
  const { user } = useAppContext();
  const t = useT(shellMessages);

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-border/70 bg-background/80 px-3 backdrop-blur-xl backdrop-saturate-150 sm:px-4 lg:px-6 print:hidden">
      <Button
        variant="ghost"
        size="icon"
        className="lg:hidden"
        onClick={onOpenNav}
        aria-label={t("openNavigation")}
      >
        <Menu className="size-5" />
      </Button>
      <Link
        to={routes.research}
        className="rounded-lg lg:hidden"
        aria-label={t("homeLink")}
      >
        <LogoMark className="size-7" />
      </Link>

      <LocationTrail />

      <div className="ml-auto flex items-center gap-1 sm:gap-1.5">
        <button
          type="button"
          onClick={onOpenCommand}
          aria-label={t("openPalette")}
          aria-keyshortcuts="Control+K Meta+K"
          className="flex size-9 items-center justify-center gap-2 rounded-lg text-sm text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground md:h-9 md:w-60 md:justify-start md:border md:bg-card/70 md:px-3 md:shadow-xs md:hover:border-foreground/20 md:hover:bg-card"
        >
          <Search className="size-4 shrink-0" aria-hidden />
          <span className="hidden flex-1 text-left md:inline">
            {t("searchOrJump")}
          </span>
          <kbd className="hidden rounded border bg-muted px-1.5 py-0.5 font-sans text-[0.68rem] font-medium md:inline">
            {SHORTCUT}
          </kbd>
        </button>
        <LanguageSwitcher />
        <ThemeToggle />
        {user.isAuthenticated && <UserMenu />}
      </div>
    </header>
  );
}
