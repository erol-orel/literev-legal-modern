import { ExternalLink, SearchX } from "lucide-react";
import { Link, useLocation, useSearchParams } from "react-router";

import { useStatute } from "@/api/research";
import {
  articleNumber,
  STATUTE_LANGUAGES,
  statuteLanguage,
} from "@/api/statutes";
import { ArticleCommentaries } from "@/components/decision/article-commentaries";
import { BackButton } from "@/components/decision/back-button";
import { StatuteCitingList } from "@/components/decision/statute-cited-by";
import { StatuteParagraphs } from "@/components/decision/statute-paragraphs";
import { PageTransition } from "@/components/layout/page-transition";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { languageName } from "@/i18n/format";
import { decisionMessages } from "@/i18n/messages/decision";
import { useLocale, useT } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { errorMessage } from "@/lib/errors";
import { statuteSite } from "@/lib/research-memo";
import { parseStatutePath, routes } from "@/lib/routes";
import { cn, formatDate } from "@/lib/utils";

/** FR · DE · IT: the article in another official language, same page. */
function LanguageSwitch({
  act,
  article,
  lang,
}: {
  act: string;
  article: string;
  lang: string;
}) {
  const t = useT(decisionMessages);
  const location = useLocation();
  return (
    <nav
      aria-label={t("articleLanguage")}
      className="inline-flex h-8 items-center rounded-lg border bg-muted/70 p-0.5 print:hidden"
    >
      {STATUTE_LANGUAGES.map((code) => (
        <Link
          key={code}
          to={routes.statute(act, article, code)}
          replace
          state={location.state}
          lang={code}
          title={languageName(code, { capitalized: true })}
          aria-current={code === lang ? "true" : undefined}
          className={cn(
            "rounded-md px-2.5 py-0.5 text-xs font-semibold uppercase transition-colors",
            code === lang
              ? "bg-card text-foreground shadow-soft"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {code}
        </Link>
      ))}
    </nav>
  );
}

function StatuteSkeleton() {
  const t = useT(decisionMessages);
  return (
    <div className="space-y-6" aria-busy="true" aria-label={t("loadingArticle")}>
      <div className="space-y-3">
        <Skeleton className="h-4 w-40" />
        <Skeleton className="h-9 w-2/3" />
        <Skeleton className="h-4 w-1/2" />
      </div>
      <Card>
        <CardContent className="space-y-2.5 p-5 sm:p-6">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
        </CardContent>
      </Card>
    </div>
  );
}

function StatuteView() {
  const t = useT(decisionMessages);
  const locale = useLocale();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  // Read from the raw path, each segment decoded once (as the decision page).
  const parsed = parseStatutePath(location.pathname);
  const act = parsed?.act ?? "";
  const article = parsed?.article ?? "";
  const lang = statuteLanguage(searchParams.get("lang") || locale);
  const statute = useStatute(act, article, lang, Boolean(parsed));
  const data = statute.data;
  const title = data
    ? `Art. ${articleNumber(data.article, data.lang)} ${data.act_abbr}`
    : "";
  useDocumentTitle(title || null);

  if (!parsed) {
    return (
      <EmptyState
        heading="h1"
        icon={SearchX}
        title={t("invalidLink")}
        description={t("invalidStatuteLinkBody")}
        className="mt-4"
      />
    );
  }
  if (statute.isLoading) return <StatuteSkeleton />;
  if (!data) {
    if (statute.error instanceof ApiError && statute.error.status === 404) {
      return (
        <EmptyState
          heading="h1"
          icon={SearchX}
          title={`Art. ${article} ${act}`}
          description={t("articleNotIndexed")}
          className="mt-4"
        />
      );
    }
    return (
      <Alert variant="destructive" className="mt-4">
        <h1 className="sr-only">{`Art. ${article} ${act}`}</h1>
        <AlertTitle>{t("articleFailed")}</AlertTitle>
        <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
          <span>{errorMessage(statute.error, t("articleFailed"))}</span>
          <Button
            variant="outline"
            size="sm"
            disabled={statute.isFetching}
            onClick={() => statute.refetch()}
          >
            {t("retry")}
          </Button>
        </AlertDescription>
      </Alert>
    );
  }

  // No « Décisions qui appliquent cet article » for cantonal law yet.
  const cantonal = Boolean(data.canton);
  // Geneva law is French; another canton's may be in several languages.
  const geneva = data.canton === "GE";
  return (
    <div className="space-y-6" lang={data.lang || undefined}>
      <header className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted-foreground">
            {[
              data.sr &&
                (geneva
                  ? `rsGE ${data.sr}`
                  : cantonal
                    ? data.sr
                    : t("srNumber", { sr: data.sr })),
              data.version_date &&
                t("articleVersion", { date: formatDate(data.version_date) }),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {!geneva && (
            <LanguageSwitch act={act} article={article} lang={lang} />
          )}
        </div>
        <h1
          title={title}
          className="line-clamp-3 font-serif text-[1.65rem] font-semibold leading-tight tracking-tight text-balance text-foreground sm:text-[2rem] print:line-clamp-none"
        >
          {title}
          {data.heading && (
            <span className="font-normal text-muted-foreground">
              {" "}
              · {data.heading}
            </span>
          )}
        </h1>
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
          <span>{data.act_title}</span>
          {data.url && (
            <a
              href={data.url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-primary-text hover:underline print:hidden"
            >
              <ExternalLink className="size-3.5" aria-hidden />
              {statuteSite(data.url)}
              <span className="sr-only">{t("newTab")}</span>
            </a>
          )}
        </p>
      </header>

      <Card>
        <CardContent className="p-5 sm:p-6">
          <section
            aria-label={t("articleText")}
            className="font-serif text-[0.95rem] leading-relaxed text-foreground/90"
          >
            <StatuteParagraphs article={data} />
          </section>
        </CardContent>
      </Card>

      {data.commentaries.length > 0 && (
        <Card>
          <CardContent className="p-5 sm:p-6">
            <ArticleCommentaries commentaries={data.commentaries} />
          </CardContent>
        </Card>
      )}

      <Card className="print:hidden">
        <CardContent className="space-y-3 p-5 sm:p-6">
          <h2 className="text-base font-semibold text-foreground">
            {t("statuteCitedByTitle")}
          </h2>
          {cantonal ? (
            <p className="text-sm text-muted-foreground">
              {t("noCitedByForCanton")}
            </p>
          ) : (
            <StatuteCitingList act={act} article={article} lang={lang} />
          )}
        </CardContent>
      </Card>
    </div>
  );
}

/**
 * `/statute/<act>/<article>/?lang=` — a statute article: its text (from
 * the statute index, in French, German or Italian), the commentaries on it
 * (onlinekommentar.ch, with their attribution) and the decisions applying
 * it, a page at a time.
 */
export function StatutePage() {
  const location = useLocation();
  return (
    <PageTransition>
      <div className="mx-auto max-w-4xl space-y-4">
        <BackButton />
        {/* Keyed by path: nothing carries over to another article. */}
        <StatuteView key={`${location.pathname}${location.search}`} />
      </div>
    </PageTransition>
  );
}
