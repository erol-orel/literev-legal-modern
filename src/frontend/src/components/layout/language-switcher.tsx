import { Languages } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { isLocale, LOCALE_NAMES, LOCALES, setLocale } from "@/i18n/locale";
import { useLocale, useT } from "@/i18n/use-t";

/**
 * The interface language menu (top bar, signed-out pages): the current
 * language's code beside a globe-like icon, then each language named in its
 * own words, so that a reader of any of them finds theirs.
 */
export function LanguageSwitcher() {
  const t = useT();
  const locale = useLocale();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          className="h-9 gap-1.5 px-2 text-muted-foreground hover:text-foreground"
          aria-label={t("labelled", {
            label: t("interfaceLanguage"),
            text: LOCALE_NAMES[locale],
          })}
        >
          <Languages className="size-[1.1rem]" aria-hidden />
          <span
            aria-hidden="true"
            className="text-xs font-semibold uppercase"
          >{locale}</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-44">
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
          {t("interfaceLanguage")}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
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
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
