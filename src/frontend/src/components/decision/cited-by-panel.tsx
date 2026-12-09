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
import { OutcomeBadge } from "@/components/decision/outcome-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import type { TextKey } from "@/i18n/catalog";
import { formatList } from "@/i18n/format";
import { decisionMessages } from "@/i18n/messages/decision";
import { useT, type Translator } from "@/i18n/use-t";
import {
  citedText,
  codePointToUtf16,
  textPieces,
} from "@/lib/decision-text";
import { errorMessage } from "@/lib/errors";
import { scrollToElement } from "@/lib/scroll";
import { cn, formatDate } from "@/lib/utils";

/** Pages stop after this many citing decisions (the server's window). */
const MAX_LISTED = 1000;

type DecisionKey = TextKey<typeof decisionMessages>;

/**
 * The badge of each treatment and, for the inferred ones, the explanation
 * shown under it (and tied to it with `aria-describedby`). "Cited" is a
 * plain mention: no explanation, nothing inferred.
 */
const TREATMENTS: Record<
  CitationTreatment,
  {
    label: DecisionKey;
    variant: BadgeProps["variant"];
    explanation: DecisionKey | null;
  }
> = {
  cited: { label: "treatmentCited", variant: "muted", explanation: null },
  distinguished: {
    label: "treatmentDistinguished",
    variant: "secondary",
    explanation: "treatmentDistinguishedHint",
  },
  criticized: {
    label: "treatmentCriticized",
    variant: "warning",
    explanation: "treatmentCriticizedHint",
  },
  overruled: {
    label: "treatmentOverruled",
    variant: "destructive",
    explanation: "treatmentOverruledHint",
  },
};

/** A citing decision that rules on an appeal against the cited one. */
const APPEALS: Record<
  AppealOutcome,
  { label: DecisionKey; variant: BadgeProps["variant"] }
> = {
  set_aside: { label: "appealAllowed", variant: "destructive" },
  partly_set_aside: { label: "appealPartlyAllowed", variant: "warning" },
  dismissed: { label: "appealDismissed", variant: "secondary" },
};

/** `« a » ou « b »`: the phrases searched for, quoted. */
function quotedPhrases(
  phrases: string[],
  t: Translator<typeof decisionMessages>,
): string {
  return formatList(
    phrases.map((text) => t("quoted", { text })),
    undefined,
    "disjunction",
  );
}

function TreatmentBadge({
  treatment,
  describedBy,
}: {
  treatment: CitationTreatment;
  describedBy?: string;
}) {
  const t = useT(decisionMessages);
  const { label, variant } = TREATMENTS[treatment];
  return (
    <Badge
      variant={variant}
      data-treatment={treatment}
      aria-describedby={describedBy}
    >
      {t(label)}
    </Badge>
  );
}

/** A passage with the citation marked (offsets in code points). */
export function Passage({
  passage,
  language,
}: {
  passage: Pick<CitingPassage, "text" | "highlights">;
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

function CitingItem({ item }: { item: CitingDecision }) {
  const t = useT(decisionMessages);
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
        {appeal ? (
          <Badge variant={appeal.variant} data-appeal={item.appeal?.outcome}>
            {t(appeal.label)}
          </Badge>
        ) : (
          <OutcomeBadge outcome={item.outcome} language={item.language} />
        )}
      </div>
      {explanation && (
        <p id={explanationId} className="text-xs text-muted-foreground">
          {t(explanation)}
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
          <span className="text-muted-foreground">{t("appealRuling")}</span>{" "}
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
  const t = useT(decisionMessages);
  if (!signals.length) return null;
  return (
    <Alert variant="warning">
      <AlertTriangle aria-hidden />
      <AlertTitle>{t("signalsTitle")}</AlertTitle>
      <AlertDescription className="space-y-3">
        <p>{t("signalsBody")}</p>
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
  const t = useT(decisionMessages);
  if (!published) return null;
  return (
    <Alert variant="info">
      <BookMarked aria-hidden />
      <AlertTitle>
        {t("publishedTitle", { citation: published.citation })}
      </AlertTitle>
      <AlertDescription>
        {t("publishedBody")}{" "}
        <Link
          to={`${decisionPath(published.source, published.record_key)}?view=cited-by`}
          state={DECISION_LINK_STATE}
          className="font-medium text-primary-text hover:underline"
        >
          {t("publishedLink", { citation: published.citation })}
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
  const t = useT(decisionMessages);
  const top = useRef<HTMLDivElement>(null);
  const goTo = (page: number) => {
    onPageChange(page);
    scrollToElement(top.current);
  };

  if (query.isLoading) {
    return (
      <div
        className="space-y-3"
        aria-busy="true"
        aria-label={t("citedByLoading")}
      >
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
        <AlertTitle>{t("citedByFailedTitle")}</AlertTitle>
        <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
          <span>{errorMessage(query.error, t("citedByFailed"))}</span>
          <Button variant="outline" size="sm" onClick={() => query.refetch()}>
            {t("retry")}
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
          title={t("citedByEmptyTitle")}
          description={
            data.phrases.length
              ? t("noCitingDecision", { cited: quotedPhrases(data.phrases, t) })
              : t("noPhrase")
          }
        />
      ) : (
        <>
          <div className="space-y-1">
            <p className="text-sm">
              {t("citedBySummary", {
                count: data.total,
                cited: quotedPhrases(data.phrases, t),
              })}
            </p>
            <p className="text-xs text-muted-foreground">
              {t("citedByMethod")}
              {data.total > MAX_LISTED &&
                ` ${t("citedByWindow", { max: MAX_LISTED })}`}
            </p>
          </div>
          <ol className="space-y-3" aria-label={t("citedByTab")}>
            {data.results.map((item) => (
              <CitingItem
                key={`${item.source}/${item.record_key}`}
                item={item}
              />
            ))}
          </ol>
          {(data.page > 1 || data.has_more) && (
            <nav
              aria-label={t("citedByPages")}
              className="flex flex-wrap items-center justify-between gap-2"
            >
              <Button
                variant="outline"
                size="sm"
                disabled={data.page <= 1 || query.isFetching}
                onClick={() => goTo(data.page - 1)}
              >
                {t("previous")}
              </Button>
              <span className="text-xs tabular-nums text-muted-foreground">
                {t("citedByRange", {
                  from: first,
                  to: last,
                  total: Math.min(data.total, MAX_LISTED),
                })}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={!data.has_more || query.isFetching}
                onClick={() => goTo(data.page + 1)}
              >
                {t("next")}
              </Button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}
