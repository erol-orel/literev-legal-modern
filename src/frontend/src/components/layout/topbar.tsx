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

const IS_MAC =
  typeof navigator !== "undefined" &&
  /Mac|iPhone|iPad|iPod/.test(navigator.userAgent);

/** Where the current page sits: "Matters › Corpus review". */
function LocationTrail() {
  const t = useT(shellMessages);
  const { pathname } = useLocation();
  const trail = locationTrail(pathname);
  if (trail.length === 0) return null;
  return (
    <p className="hidden min-w-0 shrink items-center gap-1.5 text-sm xl:flex">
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
 * screens, where the page sits (wide screens), the search field that opens
 * the command palette, and the account menu (language and theme in it).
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
        to={routes.dossiers}
        className="rounded-lg lg:hidden"
        aria-label={t("homeLink")}
      >
        <LogoMark className="size-7" />
      </Link>

      <LocationTrail />

      {/* The app's entry point: a wide search field in the middle. */}
      <button
        type="button"
        onClick={onOpenCommand}
        aria-keyshortcuts="Control+K Meta+K"
        className="group ml-auto flex size-9 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring sm:mx-auto sm:h-10 sm:w-auto sm:min-w-0 sm:max-w-md sm:flex-1 sm:shrink sm:justify-start sm:gap-2.5 sm:rounded-xl sm:border sm:bg-card/80 sm:px-3.5 sm:text-sm sm:shadow-xs sm:hover:border-foreground/25 sm:hover:bg-card lg:max-w-xl"
      >
        <Search className="size-4 shrink-0" aria-hidden />
        {/* The button's name is its text, on a narrow screen too. */}
        <span className="sr-only sm:hidden">{t("searchPlaceholder")}</span>
        <span className="hidden min-w-0 flex-1 truncate text-left sm:block">
          {t("searchPlaceholder")}
        </span>
        <kbd
          aria-hidden="true"
          className="hidden shrink-0 rounded-md border bg-muted px-1.5 py-0.5 font-sans text-[0.7rem] font-medium text-muted-foreground lg:inline"
        >
          {IS_MAC ? "⌘K" : t("shortcutCtrlK")}
        </kbd>
      </button>

      <div className="flex shrink-0 items-center gap-1 sm:ml-0">
        {user.isAuthenticated ? (
          <UserMenu />
        ) : (
          <>
            <LanguageSwitcher />
            <ThemeToggle />
          </>
        )}
      </div>
    </header>
  );
}
