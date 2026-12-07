import { Moon, Sun } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useTheme } from "@/hooks/use-theme";

/** Light / dark switch; the icon turns as the theme changes. */
export function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  const nextLabel =
    theme === "dark" ? "Switch to light theme" : "Switch to dark theme";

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
