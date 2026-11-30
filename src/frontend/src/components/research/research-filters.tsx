import { useId, type ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import type { Source } from "@/lib/context";
import {
  groupSourcesByLevel,
  LANGUAGE_NAMES,
  QUERY_LANGUAGES,
} from "@/lib/research-labels";

function CheckboxRow({
  id,
  checked,
  onChange,
  children,
}: {
  id: string;
  checked: boolean;
  onChange: () => void;
  children: ReactNode;
}) {
  return (
    <div className="flex items-start gap-2">
      <input
        id={id}
        type="checkbox"
        checked={checked}
        onChange={onChange}
        className="mt-0.5 size-4 shrink-0 cursor-pointer rounded border-input accent-primary"
      />
      <label
        htmlFor={id}
        className="cursor-pointer text-sm leading-tight text-foreground"
      >
        {children}
      </label>
    </div>
  );
}

function toggle(set: Set<string>, value: string): Set<string> {
  const next = new Set(set);
  if (next.has(value)) next.delete(value);
  else next.add(value);
  return next;
}

/**
 * Optional research filters: the query languages and the case-law sources,
 * grouped by court level. Everything is selected by default, which the API
 * receives as "no restriction".
 */
export function ResearchFilters({
  sources,
  selectedSources,
  onSourcesChange,
  selectedLanguages,
  onLanguagesChange,
}: {
  sources: Source[];
  selectedSources: Set<string>;
  onSourcesChange: (next: Set<string>) => void;
  selectedLanguages: Set<string>;
  onLanguagesChange: (next: Set<string>) => void;
}) {
  const baseId = useId();
  const groups = groupSourcesByLevel(sources);

  return (
    <div className="space-y-5">
      <fieldset className="space-y-2">
        <legend className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Search in
        </legend>
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {QUERY_LANGUAGES.map((language) => (
            <CheckboxRow
              key={language}
              id={`${baseId}-lang-${language}`}
              checked={selectedLanguages.has(language)}
              onChange={() =>
                onLanguagesChange(toggle(selectedLanguages, language))
              }
            >
              {LANGUAGE_NAMES[language]}
            </CheckboxRow>
          ))}
        </div>
      </fieldset>

      {groups.length > 0 && (
        <div className="space-y-4">
          {groups.map((group) => {
            const values = group.sources.map((source) => source.value);
            const selectedCount = values.filter((value) =>
              selectedSources.has(value),
            ).length;
            const allSelected = selectedCount === values.length;
            return (
              <div
                key={group.level}
                role="group"
                aria-labelledby={`${baseId}-group-${group.level}`}
                className="space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <p
                    id={`${baseId}-group-${group.level}`}
                    className="text-xs font-semibold uppercase tracking-wide text-muted-foreground"
                  >
                    {group.label}{" "}
                    <span className="font-normal normal-case tabular-nums">
                      ({selectedCount}/{values.length})
                    </span>
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      const next = new Set(selectedSources);
                      for (const value of values) {
                        if (allSelected) next.delete(value);
                        else next.add(value);
                      }
                      onSourcesChange(next);
                    }}
                    className="rounded text-xs font-medium text-primary hover:underline"
                    aria-label={`${
                      allSelected ? "Clear" : "Select all"
                    } ${group.label.toLowerCase()}`}
                  >
                    {allSelected ? "Clear" : "Select all"}
                  </button>
                </div>
                <div className="grid gap-x-5 gap-y-2 sm:grid-cols-2">
                  {group.sources.map((source) => (
                    <CheckboxRow
                      key={source.value}
                      id={`${baseId}-src-${source.value}`}
                      checked={selectedSources.has(source.value)}
                      onChange={() =>
                        onSourcesChange(toggle(selectedSources, source.value))
                      }
                    >
                      <span className="inline-flex flex-wrap items-center gap-1.5">
                        {source.label}
                        {source.canton && source.canton !== "CH" && (
                          <Badge
                            variant="outline"
                            className="px-1.5 py-0 font-mono text-[0.65rem]"
                          >
                            {source.canton}
                          </Badge>
                        )}
                      </span>
                    </CheckboxRow>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
