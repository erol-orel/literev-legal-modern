import { ChevronDown } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";

import type { CitingDecision } from "@/api/decisions";
import { DECISION_LINK_STATE, decisionPath } from "@/api/research";
import {
  STATUTE_CITED_BY_MAX_PAGE,
  statuteLanguage,
  useStatuteCitedBy,
  useStatuteCitedByCount,
} from "@/api/statutes";
import { Passage } from "@/components/decision/cited-by-panel";
import { OutcomeBadge } from "@/components/decision/outcome-badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { decisionMessages } from "@/i18n/messages/decision";
import { useT } from "@/i18n/use-t";
import { citedText } from "@/lib/decision-text";
import { errorMessage } from "@/lib/errors";
import { memoLanguage, type MemoLanguage } from "@/lib/research-labels";
import { cn, formatDate, formatNumber } from "@/lib/utils";

/** Pages stop after this many citing decisions (the server's window). */
const MAX_LISTED = 1000;

/** The link's name in the article's language, as lawyers ask for it. */
const STATUTE_CITED_BY_HEADINGS: Record<MemoLanguage, string> = {
  fr: "Décisions qui appliquent cet article",
  de: "Entscheide, die diesen Artikel anwenden",
  it: "Decisioni che applicano questo articolo",
  en: "Decisions applying this article",
};

function CitingArticleItem({ item }: { item: CitingDecision }) {
  return (
    <li className="space-y-1.5 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Link
          to={decisionPath(item.source, item.record_key, citedText(item))}
          state={DECISION_LINK_STATE}
          className="text-sm font-medium text-primary-text hover:underline"
        >
          {item.citation}
        </Link>
        <OutcomeBadge outcome={item.outcome} language={item.language} />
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

/**
 * The decisions citing an article, a page at a time (most recent first),
 * each with its outcome and the passage citing the article: the open list
 * of « Décisions qui appliquent cet article » and the statute page.
 */
export function StatuteCitingList({
  act,
  article,
  lang,
}: {
  act: string;
  article: string;
  lang: string;
}) {
  const t = useT(decisionMessages);
  const [page, setPage] = useState(1);
  const query = useStatuteCitedBy(act, article, lang, page, true);

  if (query.isLoading) {
    return (
      <div
        className="space-y-2"
        aria-busy="true"
        aria-label={t("statuteLoading")}
      >
        {Array.from({ length: 2 }, (_, row) => (
          <div key={row} className="space-y-2 rounded-lg border p-3">
            <Skeleton className="h-4 w-1/3" />
            <Skeleton className="h-3 w-1/4" />
            <Skeleton className="h-10 w-full" />
          </div>
        ))}
      </div>
    );
  }

  if (!query.data) {
    return (
      <div
        className="flex flex-wrap items-center justify-between gap-2 text-xs"
        role="alert"
      >
        <span className="text-muted-foreground">
          {errorMessage(query.error, t("statuteFailed"))}
        </span>
        <Button variant="outline" size="sm" onClick={() => query.refetch()}>
          {t("retry")}
        </Button>
      </div>
    );
  }

  const data = query.data;
  const cited = data.citation || t("thisArticle");
  const since = data.since
    ? ` ${t("statuteSince", { date: formatDate(data.since) })}`
    : "";
  if (data.timed_out) {
    return (
      <div className="space-y-2">
        <div
          className="flex flex-wrap items-center justify-between gap-2 text-xs"
          role="status"
        >
          <span className="text-muted-foreground">
            {t("cutShort", { cited })}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={query.isFetching}
            onClick={() => query.refetch()}
          >
            {t("retry")}
          </Button>
        </div>
        {data.results.length > 0 && (
          <ol className="space-y-2">
            {data.results.map((item) => (
              <CitingArticleItem
                key={`${item.source}/${item.record_key}`}
                item={item}
              />
            ))}
          </ol>
        )}
      </div>
    );
  }
  if (data.total === 0) {
    return (
      <p className="text-xs text-muted-foreground">
        {t("noCitingDecision", { cited })}
        {since}
      </p>
    );
  }
  const pages = Math.max(
    data.page,
    Math.ceil(Math.min(data.total, MAX_LISTED) / data.page_size),
  );
  return (
    <div
      className={cn("space-y-2", query.isPlaceholderData && "opacity-60")}
      aria-busy={query.isFetching || undefined}
    >
      <p className="text-xs text-muted-foreground">
        {t("statuteSummary", { count: data.total, cited })}
        {since}
        {data.total > MAX_LISTED &&
          ` ${t("statuteWindow", { max: MAX_LISTED })}`}
      </p>
      {data.results.length > 0 && (
        <ol className="space-y-2">
          {data.results.map((item) => (
            <CitingArticleItem
              key={`${item.source}/${item.record_key}`}
              item={item}
            />
          ))}
        </ol>
      )}
      {data.unconfirmed > 0 && (
        <p className="text-xs text-muted-foreground">
          {t("unconfirmed", { count: data.unconfirmed })}
        </p>
      )}
      {(data.page > 1 || data.has_more) && (
        <nav
          aria-label={t("statutePages")}
          className="flex flex-wrap items-center justify-between gap-2"
        >
          <Button
            variant="outline"
            size="sm"
            disabled={data.page <= 1 || query.isFetching}
            onClick={() => setPage(data.page - 1)}
          >
            {t("previous")}
          </Button>
          <span className="text-xs tabular-nums text-muted-foreground">
            {t("pageOf", { page: data.page, pages })}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={
              !data.has_more ||
              query.isFetching ||
              data.page >= STATUTE_CITED_BY_MAX_PAGE
            }
            onClick={() => setPage(data.page + 1)}
          >
            {t("next")}
          </Button>
        </nav>
      )}
    </div>
  );
}

/**
 * « Décisions qui appliquent cet article (n) »: how many decisions of the
 * case law cite a statute article, and, once opened, the decisions
 * themselves, the most recent first, each with its outcome and the passage
 * citing the article. `act` is an abbreviation or an SR number; `language`
 * names the heading and picks the article's language. With `countOnOpen`
 * (a memo lists many articles), nothing is asked before the list is opened,
 * and its first page gives the count.
 */
export function StatuteCitedBy({
  act,
  article,
  language,
  className,
  countOnOpen = false,
}: {
  act: string;
  article: string;
  language: string;
  className?: string;
  countOnOpen?: boolean;
}) {
  const t = useT(decisionMessages);
  const [open, setOpen] = useState(false);
  const regionId = useId();
  const lang = statuteLanguage(language);
  const headingLanguage = memoLanguage(language);
  const counted = useStatuteCitedByCount(act, article, lang, !countOnOpen);
  // The list's first page (the same query, asked once).
  const firstPage = useStatuteCitedBy(
    act,
    article,
    lang,
    1,
    countOnOpen && open,
  );
  const data = countOnOpen ? firstPage.data : counted.data;
  const total = data?.total;
  const cutShort = data?.timed_out === true;
  return (
    <section className={cn("space-y-2 print:hidden", className)}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={regionId}
        onClick={() => setOpen((value) => !value)}
        className="inline-flex items-center gap-1 rounded text-left text-xs font-medium text-primary-text hover:underline"
        data-testid="statute-cited-by"
      >
        <ChevronDown
          className={cn(
            "size-3.5 shrink-0 transition-transform",
            open && "rotate-180",
          )}
          aria-hidden
        />
        <span lang={headingLanguage}>
          {STATUTE_CITED_BY_HEADINGS[headingLanguage]}
        </span>
        {total !== undefined && !cutShort && (
          <>
            {" "}
            <span className="tabular-nums">
              ({total > 0 && "≤ "}
              {formatNumber(total)})
            </span>
          </>
        )}
        {cutShort && (
          <>
            {" "}
            <span aria-hidden title={t("countCutShort")}>
              (—)
            </span>
            <span className="sr-only">{t("countCutShort")}</span>
          </>
        )}
      </button>
      <div
        id={regionId}
        hidden={!open}
        className="max-h-[26rem] overflow-y-auto overscroll-contain"
      >
        {open && <StatuteCitingList act={act} article={article} lang={lang} />}
      </div>
    </section>
  );
}
