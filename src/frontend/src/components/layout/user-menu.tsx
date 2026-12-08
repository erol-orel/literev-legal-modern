import { LogOut, ShieldCheck, User } from "lucide-react";
import { useRef } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAppContext } from "@/hooks/use-app-context";
import { getCsrfToken } from "@/lib/api-client";

/** UI copy of the account menu. */
const COPY = {
  trigger: "Account menu",
  fallbackName: "Account",
  signedIn: "Signed in as",
  security: "Account security",
  securityHint: "Two-factor authentication",
  signOut: "Sign out",
};

function initials(email: string): string {
  const name = email.split("@")[0] ?? "";
  const parts = name.split(/[._-]+/).filter(Boolean);
  const letters = parts.slice(0, 2).map((p) => p[0]?.toUpperCase() ?? "");
  return letters.join("") || email.slice(0, 2).toUpperCase() || "U";
}

/**
 * The account menu: who is signed in, account security (two-factor
 * authentication, a server-rendered page) and sign out. Signing out POSTs
 * to Django's logout URL with the CSRF token, as a real form, so the server
 * ends the session and redirects without an intermediate confirmation page.
 */
export function UserMenu() {
  const { user, urls } = useAppContext();
  const signOutForm = useRef<HTMLFormElement>(null);

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            className="h-9 gap-2 rounded-full pl-1 pr-1 sm:pr-3"
            aria-label={COPY.trigger}
          >
            <span className="flex size-7 items-center justify-center rounded-full bg-linear-to-br from-primary/30 to-primary/10 text-[0.7rem] font-semibold text-primary-text ring-1 ring-inset ring-primary/30">
              {user.email ? initials(user.email) : <User className="size-4" />}
            </span>
            <span className="hidden max-w-44 truncate text-sm font-normal text-muted-foreground sm:block">
              {user.email || COPY.fallbackName}
            </span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-64">
          <DropdownMenuLabel className="space-y-0.5 font-normal">
            <span className="block text-xs text-muted-foreground">
              {COPY.signedIn}
            </span>
            <span className="block truncate text-sm font-medium text-foreground">
              {user.email || COPY.fallbackName}
            </span>
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild>
            <a href={urls.accountSecurity} className="cursor-pointer">
              <ShieldCheck className="size-4 text-muted-foreground" aria-hidden />
              <span className="flex flex-col">
                <span>{COPY.security}</span>
                <span className="text-xs text-muted-foreground">
                  {COPY.securityHint}
                </span>
              </span>
            </a>
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            className="cursor-pointer text-destructive-text focus:bg-destructive/10 focus:text-destructive-text"
            onSelect={() => signOutForm.current?.requestSubmit()}
          >
            <LogOut className="size-4" aria-hidden />
            {COPY.signOut}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {/* Outside the menu, which unmounts its items once closed. */}
      <form
        ref={signOutForm}
        method="post"
        action={urls.logout}
        hidden
        aria-hidden
        data-testid="sign-out-form"
      >
        <input
          type="hidden"
          name="csrfmiddlewaretoken"
          defaultValue={getCsrfToken()}
        />
      </form>
    </>
  );
}
