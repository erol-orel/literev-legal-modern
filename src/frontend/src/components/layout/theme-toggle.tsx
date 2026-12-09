import { Moon, Sun } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useTheme } from "@/hooks/use-theme";
import { shellMessages } from "@/i18n/messages/shell";
import { useT } from "@/i18n/use-t";

/** Light / dark switch; the icon turns as the theme changes. */
export function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  const t = useT(shellMessages);
  const nextLabel = t(theme === "dark" ? "switchToLight" : "switchToDark");

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          onClick={toggleTheme}
          aria-label={nextLabel}
          className="text-muted-foreground hover:text-foreground"
        >
          {theme === "dark" ? (
            <Sun
              key="sun"
              className="size-[1.1rem] motion-safe:animate-in motion-safe:spin-in-45 motion-safe:fade-in-0"
            />
          ) : (
            <Moon
              key="moon"
              className="size-[1.1rem] motion-safe:animate-in motion-safe:spin-in-45 motion-safe:fade-in-0"
            />
          )}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{nextLabel}</TooltipContent>
    </Tooltip>
  );
}
