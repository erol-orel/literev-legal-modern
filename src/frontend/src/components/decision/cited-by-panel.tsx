import type { UseQueryResult } from "@tanstack/react-query";
import { AlertTriangle, BookMarked, Quote } from "lucide-react";
import { useMemo, useRef } from "react";
import { Link } from "react-router-dom";

import type {
  CitationTreatment,
  CitedBy,
  CitingDecision,
  CitingPassage,
} from "@/api/decisions";
import { DECISION_LINK_STATE, decisionPath } from "@/api/research";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { codePointToUtf16, textPieces } from "@/lib/decision-text";
import { errorMessage } from "@/lib/errors";
import { scrollToElement } from "@/lib/scroll";
import { cn, formatDate, formatNumber } from "@/lib/utils";

/** Pages stop after this many citing decisions (the server's window). */
const MAX_LISTED = 1000;

const TREATMENTS: Record<
  CitationTreatment,
  { label: string; variant: BadgeProps["variant"]; title: string }
> = {
  followed: {
    label: "Followed",
    variant: "success",
    title: "The passage applies or confirms this decision.",
  },
  cited: {
    label: "Cited",
    variant: "muted",
    title: "A mention without a clear treatment.",
  },
  distinguished: {
    label: "Distinguished?",
    variant: "secondary",
    title: "The wording suggests the case was distinguished. Read the passage.",
  },
  criticized: {
    label: "Criticized?",
    variant: "warning",
    title: "The wording suggests criticism. Read the passage.",
  },
  overruled: {
    label: "Overruled?",
    variant: "destructive",
    title:
      "The wording suggests a change of case law. Read the passage before relying on this decision.",
  },
};

const STRINGS = {
  heading: "Cited by",
  loading: "Loading the decisions that cite this one",
  failedTitle: "Could not search the citing decisions",
  failed: "The citing decisions could not be loaded.",
  retry: "Retry",
  emptyTitle: "No citing decision found",
  empty: (phrases: string[]) =>
    `No decision in this deployment's case law cites ${quoted(phrases)}.`,
  noPhrase:
    "This decision's number is too generic to search for in other decisions.",
  summary: (total: number, phrases: string[]) =>
    `${formatNumber(total)} ${total === 1 ? "decision cites" : "decisions cite"} ${quoted(phrases)}, the most recent first.`,
  method:
    "Labels are read from the wording around the citation; when it is unclear the decision stays “Cited”. They are hints, not verdicts.",
  window: `Only the ${formatNumber(MAX_LISTED)} most recent are listed.`,
  publishedTitle: (citation: string) => `Published as ${citation}`,
  published:
    "Most decisions cite the published version: see the decisions that cite it.",
  publishedLink: (citation: string) => `Decisions citing ${citation}`,
  signalsTitle: "To check: wording that may question this decision",
  signals:
    "These passages cite this decision near words of criticism or of a change of case law. It is a signal from the text, not a verdict: read them.",
  range: (from: number, to: number, total: number) =>
    `${formatNumber(from)}–${formatNumber(to)} of ${formatNumber(Math.min(total, MAX_LISTED))}`,
  previous: "Previous",
  next: "Next",
  pages: "Pages of citing decisions",
};

function quoted(phrases: string[]): string {
  return phrases.map((phrase) => `“${phrase}”`).join(" or ");
}

function TreatmentBadge({ treatment }: { treatment: CitationTreatment }) {
  const { label, variant, title } = TREATMENTS[treatment];
  return (
    <Badge variant={variant} title={title} data-treatment={treatment}>
      {label}
    </Badge>
  );
}

/** A passage with the citation marked (offsets in code points). */
function Passage({
  passage,
  language,
}: {
  passage: CitingPassage;
  language: string;
}) {
  const nodes = useMemo(() => {
    const toUtf16 = codePointToUtf16(passage.text);
    const highlights = passage.highlights
      .map(([start, end]) => ({ start: toUtf16(start), end: toUtf16(end) }))
      .filter(
        (span, index, all) => index === 0 || span.start >= all[index - 1].end,
      );
    return textPieces(passage.text, highlights, []).map((piece) =>
      piece.match === null ? (
        piece.value
      ) : (
        <mark key={piece.start} className="rounded-sm px-0.5">
          {piece.value}
        </mark>
      ),
    );
  }, [passage]);
  return (
    <blockquote
      lang={language || undefined}
      className="border-l-2 border-muted-foreground/30 pl-3 font-serif text-sm leading-relaxed text-foreground/90"
    >
      …{nodes}…
    </blockquote>
  );
}

/** The text of the citation in a passage, to find it once the decision opens. */
function citedText(item: CitingDecision): string {
  const passage = item.passages[0];
  const span = passage?.highlights[0];
  if (!passage || !span) return "";
  const toUtf16 = codePointToUtf16(passage.text);
  return passage.text.slice(toUtf16(span[0]), toUtf16(span[1]));
}

function CitingItem({ item }: { item: CitingDecision }) {
  return (
    <li className="space-y-2 rounded-lg border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Link
          to={decisionPath(item.source, item.record_key, citedText(item))}
          state={DECISION_LINK_STATE}
          className="font-medium text-primary hover:underline"
        >
          {item.citation}
        </Link>
        <TreatmentBadge treatment={item.treatment} />
      </div>
      <p className="text-xs text-muted-foreground">
        {[
          item.court,
          item.decision_date ? formatDate(item.decision_date) : "",
          item.language.toUpperCase(),
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {item.passages.map((passage, index) => (
        <Passage key={index} passage={passage} language={item.language} />
      ))}
    </li>
  );
}

function Signals({ signals }: { signals: CitingDecision[] }) {
  if (!signals.length) return null;
  return (
    <Alert variant="warning">
      <AlertTriangle aria-hidden />
      <AlertTitle>{STRINGS.signalsTitle}</AlertTitle>
      <AlertDescription className="space-y-3">
        <p>{STRINGS.signals}</p>
        <ul className="space-y-3">
          {signals.map((item) => (
            <CitingItem key={`${item.source}/${item.record_key}`} item={item} />
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  );
}

function Published({ published }: { published: CitedBy["published_as"] }) {
  if (!published) return null;
  return (
    <Alert variant="info">
      <BookMarked aria-hidden />
      <AlertTitle>{STRINGS.publishedTitle(published.citation)}</AlertTitle>
      <AlertDescription>
        {STRINGS.published}{" "}
        <Link
          to={`${decisionPath(published.source, published.record_key)}?view=cited-by`}
          state={DECISION_LINK_STATE}
          className="font-medium text-primary hover:underline"
        >
          {STRINGS.publishedLink(published.citation)}
        </Link>
      </AlertDescription>
    </Alert>
  );
}

/**
 * « Cité par »: the decisions of the index that cite this one, the most
 * recent first, each with the passages around the citation and how they
 * treat it. Treatments other than "followed" and "cited" are presented as
 * things to check, never as verdicts.
 */
export function CitedByPanel({
  query,
  onPageChange,
}: {
  query: UseQueryResult<CitedBy>;
  onPageChange: (page: number) => void;
}) {
  const top = useRef<HTMLDivElement>(null);
  const goTo = (page: number) => {
    onPageChange(page);
    scrollToElement(top.current);
  };

  if (query.isLoading) {
    return (
      <div className="space-y-3" aria-busy="true" aria-label={STRINGS.loading}>
        {Array.from({ length: 3 }, (_, row) => (
          <div key={row} className="space-y-2 rounded-lg border p-4">
            <Skeleton className="h-5 w-1/3" />
            <Skeleton className="h-3 w-1/4" />
            <Skeleton className="h-12 w-full" />
          </div>
        ))}
      </div>
    );
  }

  if (!query.data) {
    return (
      <Alert variant="destructive">
        <AlertTitle>{STRINGS.failedTitle}</AlertTitle>
        <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
          <span>{errorMessage(query.error, STRINGS.failed)}</span>
          <Button variant="outline" size="sm" onClick={() => query.refetch()}>
            {STRINGS.retry}
          </Button>
        </AlertDescription>
      </Alert>
    );
  }

  const data = query.data;
  const first = (data.page - 1) * data.page_size + 1;
  const last = first + data.results.length - 1;

  return (
    <div
      ref={top}
      className={cn(
        "scroll-mt-24 space-y-4",
        query.isPlaceholderData && "opacity-60",
      )}
      aria-busy={query.isFetching || undefined}
    >
      <Published published={data.published_as} />
      <Signals signals={data.signals} />
      {data.total === 0 ? (
        <EmptyState
          icon={Quote}
          title={STRINGS.emptyTitle}
          description={
            data.phrases.length ? STRINGS.empty(data.phrases) : STRINGS.noPhrase
          }
        />
      ) : (
        <>
          <div className="space-y-1">
            <p className="text-sm">
              {STRINGS.summary(data.total, data.phrases)}
            </p>
            <p className="text-xs text-muted-foreground">
              {STRINGS.method}
              {data.total > MAX_LISTED && ` ${STRINGS.window}`}
            </p>
          </div>
          <ol className="space-y-3" aria-label={STRINGS.heading}>
            {data.results.map((item) => (
              <CitingItem
                key={`${item.source}/${item.record_key}`}
                item={item}
              />
            ))}
          </ol>
          {(data.page > 1 || data.has_more) && (
            <nav
              aria-label={STRINGS.pages}
              className="flex flex-wrap items-center justify-between gap-2"
            >
              <Button
                variant="outline"
                size="sm"
                disabled={data.page <= 1 || query.isFetching}
                onClick={() => goTo(data.page - 1)}
              >
                {STRINGS.previous}
              </Button>
              <span className="text-xs tabular-nums text-muted-foreground">
                {STRINGS.range(first, last, data.total)}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={!data.has_more || query.isFetching}
                onClick={() => goTo(data.page + 1)}
              >
                {STRINGS.next}
              </Button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}
