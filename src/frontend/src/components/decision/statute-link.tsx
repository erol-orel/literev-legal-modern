import { ExternalLink } from "lucide-react";
import type { ReactNode } from "react";

import type { DecisionLinkToStatute } from "@/api/decisions";
import { useStatute } from "@/api/research";
import { statuteLanguage } from "@/api/statutes";
import { StatuteCitedBy } from "@/components/decision/statute-cited-by";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api-client";
import { cn, formatDate } from "@/lib/utils";

const STRINGS = {
  notFound: "This article is not in the statute index yet.",
  failed: "The article could not be loaded.",
  version: (date: string) => `Version of ${formatDate(date)}`,
  fedlex: "Fedlex",
  newTab: " (opens in a new tab)",
  dialog: (link: DecisionLinkToStatute) =>
    `Text of art. ${link.article} ${link.act || `SR ${link.sr}`}`,
};

function ArticlePreview({
  link,
  language,
}: {
  link: DecisionLinkToStatute;
  language: string;
}) {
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
          ? STRINGS.notFound
          : STRINGS.failed}
      </p>
    );
  }
  const article = statute.data;
  return (
    <div className="space-y-2" lang={article.lang || undefined}>
      <p className="text-sm font-semibold">
        Art. {article.article} {article.act_abbr}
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
            ` · ${STRINGS.version(article.version_date)}`}
        </span>
        {article.url && (
          <a
            href={article.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-primary-text hover:underline"
          >
            <ExternalLink className="size-3" aria-hidden />
            {STRINGS.fedlex}
            <span className="sr-only">{STRINGS.newTab}</span>
          </a>
        )}
      </p>
      <StatuteCitedBy
        act={link.sr}
        article={link.article}
        language={lang}
        className="border-t pt-2"
      />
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
      <PopoverContent aria-label={STRINGS.dialog(link)}>
        <ArticlePreview link={link} language={language} />
      </PopoverContent>
    </Popover>
  );
}
