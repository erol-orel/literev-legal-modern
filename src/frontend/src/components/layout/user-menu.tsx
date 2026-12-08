import { LogOut, ShieldCheck, User } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { signOut } from "@/api/auth";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { toast } from "@/hooks/use-toast";
import { assignLocation } from "@/lib/navigation";
import { routes } from "@/lib/routes";

/** UI copy of the account menu. */
const COPY = {
  trigger: "Account menu",
  fallbackName: "Account",
  signedIn: "Signed in as",
  account: "Account",
  accountHint: "E-mail, password, two-factor",
  signOut: "Sign out",
  signOutFailed: "Could not sign out. Try again.",
};

function initials(email: string): string {
  const name = email.split("@")[0] ?? "";
  const parts = name.split(/[._-]+/).filter(Boolean);
  const letters = parts.slice(0, 2).map((p) => p[0]?.toUpperCase() ?? "");
  return letters.join("") || email.slice(0, 2).toUpperCase() || "U";
}

/**
 * The account menu: who is signed in, the account page (e-mail addresses,
 * password, two-factor authentication) and sign out. Signing out ends the
 * session through allauth's API, then reloads the public home page.
 */
export function UserMenu() {
  const { user } = useAppContext();
  const [signingOut, setSigningOut] = useState(false);

  const onSignOut = async () => {
    setSigningOut(true);
    try {
      await signOut();
      assignLocation(routes.home);
    } catch {
      setSigningOut(false);
      toast({ variant: "destructive", description: COPY.signOutFailed });
    }
  };

  return (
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
          <Link to={routes.account} className="cursor-pointer">
            <ShieldCheck className="size-4 text-muted-foreground" aria-hidden />
            <span className="flex flex-col">
              <span>{COPY.account}</span>
              <span className="text-xs text-muted-foreground">
                {COPY.accountHint}
              </span>
            </span>
          </Link>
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
          {COPY.signOut}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
