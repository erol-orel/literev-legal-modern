import { ArrowRight, ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import type { DecisionLinkToStatute } from "@/api/decisions";
import { DECISION_LINK_STATE, useStatute } from "@/api/research";
import { articleNumber, statuteLanguage } from "@/api/statutes";
import { ArticleCommentaries } from "@/components/decision/article-commentaries";
import { StatuteCitedBy } from "@/components/decision/statute-cited-by";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/skeleton";
import { decisionMessages } from "@/i18n/messages/decision";
import { useT } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { statuteSite } from "@/lib/research-memo";
import { routes } from "@/lib/routes";
import { cn, formatDate } from "@/lib/utils";

function ArticlePreview({
  link,
  language,
}: {
  link: DecisionLinkToStatute;
  language: string;
}) {
  const t = useT(decisionMessages);
  const lang = statuteLanguage(language);
  const statute = useStatute(link.sr, link.article, lang);
  if (statute.isLoading) {
    return (
      <div className="space-y-2" aria-busy="true">
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-5/6" />
      </div>
    );
  }
  if (!statute.data) {
    return (
      <p className="text-sm text-muted-foreground" role="alert">
        {statute.error instanceof ApiError && statute.error.status === 404
          ? t("articleNotIndexed")
          : t("articleFailed")}
      </p>
    );
  }
  const article = statute.data;
  return (
    <div className="space-y-2" lang={article.lang || undefined}>
      <p className="text-sm font-semibold">
        Art. {articleNumber(article.article, article.lang)} {article.act_abbr}
        {article.heading && (
          <span className="font-normal text-muted-foreground">
            {" "}
            · {article.heading}
          </span>
        )}
      </p>
      <p className="max-h-64 overflow-y-auto whitespace-pre-line font-serif text-sm leading-relaxed text-foreground/90">
        {article.text}
      </p>
      <p className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <span>
          {article.act_title}
          {article.version_date &&
            ` · ${t("articleVersion", { date: formatDate(article.version_date) })}`}
        </span>
        {article.url && (
          <a
            href={article.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-primary-text hover:underline"
          >
            <ExternalLink className="size-3" aria-hidden />
            {statuteSite(article.url)}
            <span className="sr-only">{t("newTab")}</span>
          </a>
        )}
      </p>
      <ArticleCommentaries
        commentaries={article.commentaries}
        className="border-t pt-2"
      />
      <p className="border-t pt-2 font-sans">
        <Link
          to={routes.statute(link.sr, link.article, lang)}
          state={DECISION_LINK_STATE}
          className="inline-flex items-center gap-1 text-xs font-medium text-primary-text hover:underline"
        >
          {t("openArticlePage")}
          <ArrowRight className="size-3" aria-hidden />
        </Link>
      </p>
      {!link.canton && (
        // No « Décisions qui appliquent cet article » for Geneva yet.
        <StatuteCitedBy
          act={link.sr}
          article={link.article}
          language={lang}
          className="border-t pt-2"
        />
      )}
    </div>
  );
}

/**
 * A statute article cited in a decision's text: opens the article's text
 * (from the statute index) in a popover, fetched the first time it opens.
 */
export function StatuteLink({
  link,
  language,
  className,
  children,
}: {
  link: DecisionLinkToStatute;
  language: string;
  className?: string;
  children: ReactNode;
}) {
  const t = useT(decisionMessages);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className={cn("inline whitespace-pre-wrap text-left", className)}
          data-link="statute"
        >
          {children}
        </button>
      </PopoverTrigger>
      <PopoverContent
        aria-label={t("articleDialog", {
          article: link.article,
          act: link.act || t("srNumber", { sr: link.sr }),
        })}
      >
        <ArticlePreview link={link} language={language} />
      </PopoverContent>
    </Popover>
  );
}
