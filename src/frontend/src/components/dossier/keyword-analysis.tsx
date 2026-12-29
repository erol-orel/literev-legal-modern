import { useMutation } from "@tanstack/react-query";
import {
  CalendarDays,
  Database,
  FileSearch,
  Map as MapIcon,
  Sparkles,
  TriangleAlert,
} from "lucide-react";
import { useState } from "react";

import { useStartAnalysis, type Research } from "@/api/research";
import {
  convertToBooleanQuery,
  previewSearch,
  type SearchPayload,
  type SearchPreview,
} from "@/api/search";
import { SourcePicker } from "@/components/search/source-picker";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useAppContext } from "@/hooks/use-app-context";
import { formatList, languageName } from "@/i18n/format";
import { dossierMessages } from "@/i18n/messages/dossier";
import { searchMessages } from "@/i18n/messages/search";
import { useT } from "@/i18n/use-t";
import { errorMessage } from "@/lib/errors";
import { caseLawRows } from "@/lib/found-decisions";
import { selectionLanguages } from "@/lib/sources";
import { formatNumber } from "@/lib/utils";

/** Above this many decisions an analysis takes long to collect and map. */
export const LARGE_SELECTION = 5000;

const FIRST_DATE = "2000-01-01";

function today(): string {
  const now = new Date();
  const two = (value: number) => String(value).padStart(2, "0");
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}

/** The sources the research searched (its options), else those it found. */
function initialSources(research: Research, known: Set<string>): string[] {
  const chosen = research.options.sources.filter((value) => known.has(value));
  if (chosen.length > 0) return chosen;
  const found = research.result
    ? caseLawRows(research.result).map((row) => row.source)
    : [];
  return [...new Set(found)].filter((value) => known.has(value));
}

/**
 * Analyse a keyword query of the lawyer's own instead of the decisions the
 * research found: a Boolean query (drafted from the question on request),
 * the sources and the period, a count of the matching decisions, then the
 * analysis (what the expert keyword search did before it moved here).
 */
export function KeywordAnalysis({
  research,
  replace,
  onCancel,
  onStarted,
}: {
  research: Research;
  replace: boolean;
  onCancel: () => void;
  onStarted: () => void;
}) {
  const t = useT(dossierMessages);
  const ts = useT(searchMessages);
  const { api: apiUrls, search } = useAppContext();
  const sources = search.sources;
  const start = useStartAnalysis(research.id);

  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string[]>(() =>
    initialSources(research, new Set(sources.map((source) => source.value))),
  );
  const [begin, setBegin] = useState(FIRST_DATE);
  const [end, setEnd] = useState(today);
  // The last count, with the search it counted: it says nothing of another.
  const [counted, setCounted] = useState<{
    search: string;
    preview: SearchPreview;
  } | null>(null);
  // Languages of the drafted query, to flag sources in another language.
  const [queryLanguages, setQueryLanguages] = useState<string[] | null>(null);

  const payload = (): SearchPayload => ({
    project_name: research.title || research.question,
    selected_indices: selected,
    natural_language_query: research.question,
    query,
    range_begin_date: begin,
    range_end_date: end,
  });
  const preview =
    counted?.search === JSON.stringify(payload()) ? counted.preview : null;

  const draft = useMutation({
    mutationFn: () => convertToBooleanQuery(apiUrls, research.question, selected),
    onSuccess: (data) => {
      setQuery(data.query);
      setQueryLanguages(data.languages);
    },
  });
  const count = useMutation({
    mutationFn: (search: SearchPayload) => previewSearch(apiUrls, search),
    onSuccess: (found, search) =>
      setCounted({ search: JSON.stringify(search), preview: found }),
  });

  const missingLanguages = queryLanguages
    ? selectionLanguages(selected, sources).filter(
        (language) => !queryLanguages.includes(language),
      )
    : [];
  const ready = query.trim() !== "" && selected.length > 0;
  const error = draft.error ?? count.error ?? start.error;
  /** An action's failure is shown until the next one, whichever it is. */
  const clearErrors = () => {
    if (draft.isError) draft.reset();
    if (count.isError) count.reset();
    if (start.isError) start.reset();
  };

  return (
    <section
      aria-labelledby="keyword-analysis-title"
      className="space-y-5 rounded-xl border bg-card p-5 shadow-soft"
    >
      <h2
        id="keyword-analysis-title"
        className="flex items-center gap-2 text-base font-semibold text-foreground"
      >
        <FileSearch className="size-4 text-primary-text" aria-hidden />
        {t("keywordTitle")}
      </h2>

      <div className="space-y-2">
        <Label className="flex items-center gap-2">
          <Database className="size-3.5 text-muted-foreground" aria-hidden />
          {ts("sources")}
        </Label>
        <SourcePicker
          sources={sources}
          value={selected}
          onChange={setSelected}
        />
      </div>

      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Label htmlFor="keyword-query">{ts("booleanQuery")}</Label>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              clearErrors();
              draft.mutate();
            }}
            disabled={draft.isPending || selected.length === 0}
          >
            {draft.isPending ? (
              <Spinner className="size-4" />
            ) : (
              <Sparkles className="size-4 text-primary-text" aria-hidden />
            )}
            {t("keywordFromQuestion")}
          </Button>
        </div>
        <Textarea
          id="keyword-query"
          rows={3}
          className="font-mono text-[0.8rem]"
          placeholder={'"contrat" AND "résiliation" NOT "litige"'}
          value={query}
          // The draft replaces the text: nothing typed meanwhile is lost.
          readOnly={draft.isPending}
          onChange={(event) => {
            setQuery(event.target.value);
            // The note describes the drafted query, not an edit.
            setQueryLanguages(null);
          }}
        />
        <div role="status">
          {selected.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              {ts("chooseSourcesFirst")}
            </p>
          ) : queryLanguages && query.trim() ? (
            missingLanguages.length > 0 ? (
              <p className="flex items-start gap-1.5 text-xs text-foreground">
                <TriangleAlert className="mt-px size-3.5 shrink-0 text-warning" />
                {ts("languagesMissing", {
                  languages: formatList(missingLanguages.map((code) => languageName(code))),
                })}
              </p>
            ) : (
              <p className="text-xs text-muted-foreground">
                {ts("languagesCovered", {
                  languages: formatList(queryLanguages.map((code) => languageName(code))),
                })}
              </p>
            )
          ) : null}
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="keyword-begin" className="flex items-center gap-2">
            <CalendarDays className="size-3.5 text-muted-foreground" aria-hidden />
            {ts("dateFrom")}
          </Label>
          <Input
            id="keyword-begin"
            type="date"
            value={begin}
            onChange={(event) => setBegin(event.target.value)}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="keyword-end" className="flex items-center gap-2">
            <CalendarDays className="size-3.5 text-muted-foreground" aria-hidden />
            {ts("dateTo")}
          </Label>
          <Input
            id="keyword-end"
            type="date"
            value={end}
            onChange={(event) => setEnd(event.target.value)}
          />
        </div>
      </div>

      <div aria-live="polite">
        {preview && <PreviewNote preview={preview} />}
      </div>
      {error != null && (
        <p className="text-sm font-medium text-destructive-text">
          {errorMessage(error, ts("errorGeneric"))}
        </p>
      )}
      {replace && (
        <p className="text-sm text-muted-foreground">
          {t("analysisReplaceWarning")}
        </p>
      )}

      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="ghost" onClick={onCancel}>
          {t("cancel")}
        </Button>
        {preview?.can_continue ? (
          <Button
            disabled={start.isPending}
            onClick={() => {
              clearErrors();
              start.mutate({
                replace,
                keywords: {
                  query,
                  natural_language_query: research.question,
                  selected_indices: selected,
                  range_begin_date: begin,
                  range_end_date: end,
                },
              }, { onSuccess: onStarted });
            }}
          >
            {start.isPending ? (
              <Spinner className="size-4 text-primary-foreground" />
            ) : (
              <MapIcon aria-hidden />
            )}
            {t("keywordStart")}
          </Button>
        ) : (
          <Button
            variant="outline"
            disabled={!ready || count.isPending}
            onClick={() => {
              clearErrors();
              count.mutate(payload());
            }}
          >
            {count.isPending ? (
              <Spinner className="size-4" />
            ) : (
              <FileSearch aria-hidden />
            )}
            {t("keywordCount")}
          </Button>
        )}
      </div>
    </section>
  );
}

/** How many decisions match, and what that means for the analysis. */
function PreviewNote({ preview }: { preview: SearchPreview }) {
  const t = useT(dossierMessages);
  const ts = useT(searchMessages);
  const total = preview.total_documents;
  return (
    <div className="space-y-2 rounded-lg border bg-muted/40 p-3 text-sm">
      <p className="font-medium text-foreground">
        {total === 0
          ? ts("noDocuments")
          : t("keywordMatches", { count: formatNumber(total) })}
      </p>
      {total > 0 && !preview.can_cluster && (
        <Badge variant="warning">
          {ts("belowClusteringMinimum", {
            count: preview.clustering_min_documents,
          })}
        </Badge>
      )}
      {total > preview.max_documents ? (
        <p className="flex items-start gap-1.5 font-medium text-destructive-text">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" />
          {ts("tooManyDocuments", {
            count: formatNumber(total),
            max: formatNumber(preview.max_documents),
          })}
        </p>
      ) : (
        total > LARGE_SELECTION && (
          <p className="flex items-start gap-1.5 text-foreground">
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warning" />
            {ts("largeSelectionBody", { count: total })}
          </p>
        )
      )}
      {preview.unsupported_language_documents > 0 && (
        <p className="text-muted-foreground">
          {ts("englishLeftOut", {
            count: preview.unsupported_language_documents,
          })}
        </p>
      )}
    </div>
  );
}
