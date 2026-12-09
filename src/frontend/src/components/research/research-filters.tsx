import { useId } from "react";

import { SourcePicker } from "@/components/search/source-picker";
import type { Source } from "@/lib/context";
import { languageName } from "@/i18n/format";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { QUERY_LANGUAGES } from "@/lib/research-labels";

/**
 * Optional research filters: the query languages and the case-law sources
 * (the same grouped, searchable picker as the search page). Everything is
 * selected by default, which the API receives as "no restriction".
 */
export function ResearchFilters({
  sources,
  selectedSources,
  onSourcesChange,
  selectedLanguages,
  onLanguagesChange,
}: {
  sources: Source[];
  selectedSources: string[];
  onSourcesChange: (next: string[]) => void;
  selectedLanguages: string[];
  onLanguagesChange: (next: string[]) => void;
}) {
  const t = useT(researchMessages);
  const baseId = useId();

  return (
    <div className="space-y-5">
      <fieldset className="space-y-2">
        <legend className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {t("searchIn")}
        </legend>
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {QUERY_LANGUAGES.map((language) => {
            const id = `${baseId}-lang-${language}`;
            const checked = selectedLanguages.includes(language);
            return (
              <div key={language} className="flex items-center gap-2">
                <input
                  id={id}
                  type="checkbox"
                  checked={checked}
                  onChange={() =>
                    onLanguagesChange(
                      checked
                        ? selectedLanguages.filter((l) => l !== language)
                        : [...selectedLanguages, language],
                    )
                  }
                  className="size-4 shrink-0 cursor-pointer rounded border-input accent-primary"
                />
                <label htmlFor={id} className="cursor-pointer text-sm">
                  {languageName(language, { capitalized: true })}
                </label>
              </div>
            );
          })}
        </div>
      </fieldset>

      {sources.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            {t("courts")}
          </p>
          <SourcePicker
            sources={sources}
            value={selectedSources}
            onChange={onSourcesChange}
          />
        </div>
      )}
    </div>
  );
}
