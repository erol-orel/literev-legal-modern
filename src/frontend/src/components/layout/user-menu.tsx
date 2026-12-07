import { LogOut, ShieldCheck, User } from "lucide-react";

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

/** UI copy of the account menu. */
const COPY = {
  trigger: "Account menu",
  fallbackName: "Account",
  signedIn: "Signed in",
  security: "Two-factor authentication",
  signOut: "Sign out",
};

function initials(email: string): string {
  const name = email.split("@")[0] ?? "";
  const parts = name.split(/[._-]+/).filter(Boolean);
  const letters = parts.slice(0, 2).map((p) => p[0]?.toUpperCase() ?? "");
  return letters.join("") || email.slice(0, 2).toUpperCase() || "U";
}

export function UserMenu() {
  const { user, urls } = useAppContext();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          className="h-9 gap-2 px-2"
          aria-label={COPY.trigger}
        >
          <span className="flex size-7 items-center justify-center rounded-full bg-primary/10 text-xs font-semibold text-primary-text">
            {user.email ? initials(user.email) : <User className="size-4" />}
          </span>
          <span className="hidden max-w-48 truncate text-sm text-muted-foreground sm:block">
            {user.email || COPY.fallbackName}
          </span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel className="truncate font-normal text-muted-foreground">
          {user.email || COPY.signedIn}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <a href={urls.accountSecurity} className="cursor-pointer">
            <ShieldCheck className="size-4" />
            {COPY.security}
          </a>
        </DropdownMenuItem>
        <DropdownMenuItem asChild>
          <a href={urls.logout} className="cursor-pointer text-destructive">
            <LogOut className="size-4" />
            {COPY.signOut}
          </a>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
