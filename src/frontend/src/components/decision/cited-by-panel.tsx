import type { UseQueryResult } from "@tanstack/react-query";
import { AlertTriangle, BookMarked, Quote } from "lucide-react";
import { useId, useMemo, useRef } from "react";
import { Link } from "react-router";

import type {
  AppealOutcome,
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

/**
 * The badge of each treatment and, for the inferred ones, the explanation
 * shown under it (and tied to it with `aria-describedby`). "Cited" is a
 * plain mention: no explanation, nothing inferred.
 */
const TREATMENTS: Record<
  CitationTreatment,
  { label: string; variant: BadgeProps["variant"]; explanation: string }
> = {
  cited: { label: "Cited", variant: "muted", explanation: "" },
  distinguished: {
    label: "Distinguished?",
    variant: "secondary",
    explanation:
      "The wording suggests this case was distinguished from the cited one. Read the passage.",
  },
  criticized: {
    label: "Criticized?",
    variant: "warning",
    explanation:
      "The wording suggests criticism of the cited decision. Read the passage.",
  },
  overruled: {
    label: "Overruled?",
    variant: "destructive",
    explanation:
      "The wording suggests a change of case law. Read the passage before relying on the cited decision.",
  },
};

/** A citing decision that rules on an appeal against the cited one. */
const APPEALS: Record<
  AppealOutcome,
  { label: string; variant: BadgeProps["variant"] }
> = {
  set_aside: { label: "Appeal allowed", variant: "destructive" },
  partly_set_aside: { label: "Appeal partly allowed", variant: "warning" },
  dismissed: { label: "Appeal dismissed", variant: "secondary" },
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
    "“Distinguished?”, “Criticized?” and “Overruled?” are read from the wording around the citation, with rules checked by hand on this case law; anything else stays “Cited”. They are hints, not verdicts.",
  appeal: "Ruling on an appeal against this decision:",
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

function TreatmentBadge({
  treatment,
  describedBy,
}: {
  treatment: CitationTreatment;
  describedBy?: string;
}) {
  const { label, variant } = TREATMENTS[treatment];
  return (
    <Badge
      variant={variant}
      data-treatment={treatment}
      aria-describedby={describedBy}
    >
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
  const explanationId = useId();
  const { explanation } = TREATMENTS[item.treatment];
  const appeal = item.appeal ? APPEALS[item.appeal.outcome] : null;
  return (
    <li className="space-y-2 rounded-lg border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Link
          to={decisionPath(item.source, item.record_key, citedText(item))}
          state={DECISION_LINK_STATE}
          className="font-medium text-primary-text hover:underline"
        >
          {item.citation}
        </Link>
        <TreatmentBadge
          treatment={item.treatment}
          describedBy={explanation ? explanationId : undefined}
        />
        {appeal && (
          <Badge variant={appeal.variant} data-appeal={item.appeal?.outcome}>
            {appeal.label}
          </Badge>
        )}
      </div>
      {explanation && (
        <p id={explanationId} className="text-xs text-muted-foreground">
          {explanation}
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        {[
          item.court,
          item.decision_date ? formatDate(item.decision_date) : "",
          item.language.toUpperCase(),
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {item.appeal?.passage && (
        <p className="text-sm">
          <span className="text-muted-foreground">{STRINGS.appeal}</span>{" "}
          <q lang={item.language || undefined} className="font-serif">
            {item.appeal.passage}
          </q>
        </p>
      )}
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
          className="font-medium text-primary-text hover:underline"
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
 * treat it. Treatments other than "cited" are presented as things to
 * check, never as verdicts; a ruling on an appeal against this decision
 * says so, with its operative words.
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
