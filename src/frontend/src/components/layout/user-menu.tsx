import { CreditCard, LogOut, Moon, ShieldCheck, Sun, User } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { useTheme } from "@/hooks/use-theme";
import { toast } from "@/hooks/use-toast";
import { isLocale, LOCALE_NAMES, LOCALES, setLocale } from "@/i18n/locale";
import { shellMessages } from "@/i18n/messages/shell";
import { useLocale, useT } from "@/i18n/use-t";
import { assignLocation } from "@/lib/navigation";
import { routes } from "@/lib/routes";

function initials(email: string): string {
  const name = email.split("@")[0] ?? "";
  const parts = name.split(/[._-]+/).filter(Boolean);
  const letters = parts.slice(0, 2).map((p) => p[0]?.toUpperCase() ?? "");
  return letters.join("") || email.slice(0, 2).toUpperCase() || "U";
}

/**
 * The account menu: who is signed in, the account page (e-mail addresses,
 * password, two-factor authentication), the interface language, the light
 * or dark theme, and sign out. Signing out ends the
 * session through allauth's API, then reloads the public home page.
 */
export function UserMenu() {
  const { user, billing } = useAppContext();
  const t = useT(shellMessages);
  const tc = useT();
  const locale = useLocale();
  const { theme, toggleTheme } = useTheme();
  const [signingOut, setSigningOut] = useState(false);

  const onSignOut = async () => {
    setSigningOut(true);
    try {
      // The account API is loaded on demand, outside the main bundle.
      const { signOut } = await import("@/api/auth");
      await signOut();
      assignLocation(routes.home);
    } catch {
      setSigningOut(false);
      toast({ variant: "destructive", description: t("signOutFailed") });
    }
  };

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          className="size-9 rounded-full p-1"
          aria-label={t("accountMenu")}
        >
          <span
            aria-hidden="true"
            className="flex size-7 items-center justify-center rounded-full bg-linear-to-br from-primary/30 to-primary/10 text-[0.7rem] font-semibold text-primary-text ring-1 ring-inset ring-primary/30"
          >
            {user.email ? initials(user.email) : <User className="size-4" />}
          </span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuLabel className="space-y-0.5 font-normal">
          <span className="block text-xs text-muted-foreground">
            {t("signedInAs")}
          </span>
          <span className="block truncate text-sm font-medium text-foreground">
            {user.email || t("navAccount")}
          </span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link to={routes.account} className="cursor-pointer">
            <ShieldCheck className="size-4 text-muted-foreground" aria-hidden />
            <span className="flex flex-col">
              <span>{t("navAccount")}</span>
              <span className="text-xs text-muted-foreground">
                {t("accountHint")}
              </span>
            </span>
          </Link>
        </DropdownMenuItem>
        {billing.billed && (
          <DropdownMenuItem asChild>
            <Link to={routes.billing} className="cursor-pointer">
              <CreditCard
                className="size-4 text-muted-foreground"
                aria-hidden
              />
              <span className="flex flex-col">
                <span>{t("navBilling")}</span>
                <span className="text-xs text-muted-foreground">
                  {t("billingHint")}
                </span>
              </span>
            </Link>
          </DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
          {tc("interfaceLanguage")}
        </DropdownMenuLabel>
        <DropdownMenuRadioGroup
          value={locale}
          onValueChange={(value) => {
            if (isLocale(value)) setLocale(value);
          }}
        >
          {LOCALES.map((code) => (
            <DropdownMenuRadioItem
              key={code}
              value={code}
              lang={code}
              className="cursor-pointer"
            >
              {LOCALE_NAMES[code]}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          className="cursor-pointer"
          onSelect={(event) => {
            event.preventDefault();
            toggleTheme();
          }}
        >
          {theme === "dark" ? (
            <Sun className="size-4 text-muted-foreground" aria-hidden />
          ) : (
            <Moon className="size-4 text-muted-foreground" aria-hidden />
          )}
          {t(theme === "dark" ? "switchToLight" : "switchToDark")}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          className="cursor-pointer text-destructive-text focus:bg-destructive/10 focus:text-destructive-text"
          disabled={signingOut}
          onSelect={() => void onSignOut()}
        >
          {signingOut ? (
            <Spinner className="size-4" />
          ) : (
            <LogOut className="size-4" aria-hidden />
          )}
          {t("signOut")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
