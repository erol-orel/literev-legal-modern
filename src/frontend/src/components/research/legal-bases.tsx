import { BookOpen, ChevronDown, ExternalLink } from "lucide-react";
import { useId, useState } from "react";

import {
  useStatute,
  type MemoLegalBasis,
  type ResearchMemo,
  type StatuteArticle,
} from "@/api/research";
import { StatuteCitedBy } from "@/components/decision/statute-cited-by";
import { Markdown } from "@/components/research/markdown";
import { FieldLabel, MemoSection } from "@/components/research/memo-section";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useCitationTarget } from "@/hooks/use-memo-citations";
import { ApiError } from "@/lib/api-client";
import type { MemoLabels } from "@/lib/research-labels";
import { cn } from "@/lib/utils";

/** Structured article text from the statute API (paragraphs and letters). */
function StatuteParagraphs({ article }: { article: StatuteArticle }) {
  if (article.paragraphs.length === 0) {
    return <p className="whitespace-pre-line">{article.text}</p>;
  }
  return (
    <div className="space-y-2">
      {article.paragraphs.map((paragraph, index) => (
        <div key={`${paragraph.number}-${index}`}>
          <p>
            {paragraph.number && (
              <sup className="mr-1 font-sans text-[0.7rem] font-semibold text-muted-foreground">
                {paragraph.number}
              </sup>
            )}
            {paragraph.text}
          </p>
          {paragraph.letters.length > 0 && (
            <ul className="mt-1 space-y-0.5 pl-5">
              {paragraph.letters.map(([letter, text]) => (
                <li key={letter} className="flex gap-1.5">
                  <span className="shrink-0 font-sans text-xs font-semibold text-muted-foreground">
                    {letter}.
                  </span>
                  <span>{text}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  );
}

/**
 * The article text, collapsed by default. The memo normally carries the
 * text; when it does not, the article is fetched from the statute index the
 * first time it is opened.
 */
function ArticleText({
  basis,
  language,
}: {
  basis: MemoLegalBasis;
  language: string;
}) {
  const [open, setOpen] = useState(false);
  const regionId = useId();
  const needsFetch = !basis.text.trim();
  const statute = useStatute(
    basis.act,
    basis.article,
    language,
    open && needsFetch,
  );
  const canFetch = Boolean(basis.act && basis.article);

  if (needsFetch && !canFetch) return null;

  return (
    <div>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={regionId}
        onClick={() => setOpen((value) => !value)}
        className="inline-flex items-center gap-1 rounded text-xs font-medium text-primary-text hover:underline print:hidden"
      >
        <ChevronDown
          className={cn("size-3.5 transition-transform", open && "rotate-180")}
          aria-hidden
        />
        {open ? "Hide article text" : "Show article text"}
      </button>
      <div
        id={regionId}
        hidden={!open}
        className={cn(
          "mt-2 rounded-md border-l-2 border-primary/40 bg-muted/30 p-3 font-serif text-sm leading-relaxed text-foreground/90",
          // Printed in full even when collapsed, once there is text to print.
          (!needsFetch || statute.data) && "print:block",
        )}
      >
        {!needsFetch ? (
          <p className="whitespace-pre-line">{basis.text}</p>
        ) : statute.isLoading ? (
          <div className="space-y-2" aria-busy="true">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-5/6" />
            <Skeleton className="h-4 w-2/3" />
          </div>
        ) : statute.data ? (
          <StatuteParagraphs article={statute.data} />
        ) : statute.isError ? (
          <p className="font-sans text-xs text-muted-foreground" role="alert">
            {statute.error instanceof ApiError && statute.error.status === 404
              ? "The article text is not in the statute index yet."
              : "The article text could not be loaded."}{" "}
            {basis.url && "Open it on Fedlex instead."}
          </p>
        ) : null}
      </div>
      {open && canFetch && (
        <StatuteCitedBy
          act={basis.act}
          article={basis.article}
          language={language}
          className="mt-2"
        />
      )}
    </div>
  );
}

function LegalBasisCard({
  basis,
  language,
  labels,
}: {
  basis: MemoLegalBasis;
  language: string;
  labels: MemoLabels;
}) {
  const target = useCitationTarget(basis.id);
  return (
    <article
      {...target}
      className="scroll-mt-24 space-y-2 rounded-lg border p-4 outline-hidden transition-shadow duration-300 data-[highlighted=true]:border-primary data-[highlighted=true]:bg-primary/5 data-[highlighted=true]:ring-2 data-[highlighted=true]:ring-primary/40 print:break-inside-avoid"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 space-y-0.5">
          <h3 className="flex flex-wrap items-center gap-2 text-sm font-semibold text-foreground">
            <Badge variant="outline" className="font-mono text-[0.7rem]">
              {basis.id}
            </Badge>
            <span>{basis.label}</span>
          </h3>
          {basis.heading && (
            <p className="text-sm italic text-muted-foreground">
              {basis.heading}
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          {basis.sr && (
            <span className="text-xs tabular-nums text-muted-foreground">
              RS/SR {basis.sr}
            </span>
          )}
          {basis.url && (
            <a
              href={basis.url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs font-medium text-foreground transition-colors hover:bg-accent print:hidden"
              aria-label={`Open ${basis.label} on Fedlex (opens in a new tab)`}
            >
              Fedlex
              <ExternalLink className="size-3" aria-hidden />
            </a>
          )}
        </div>
      </div>
      {basis.relevance && (
        <div className="space-y-0.5">
          <FieldLabel>{labels.relevance}</FieldLabel>
          <Markdown
            source={basis.relevance}
            className="text-sm text-foreground/90"
          />
        </div>
      )}
      <ArticleText basis={basis} language={language} />
      {basis.url && (
        <p className="hidden break-all text-xs text-muted-foreground print:block">
          {basis.url}
        </p>
      )}
    </article>
  );
}

export function LegalBasesSection({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  return (
    <MemoSection
      id="memo-legal-bases"
      title={labels.legalBases}
      icon={BookOpen}
      count={memo.legal_bases.length}
    >
      {memo.legal_bases.length === 0 ? (
        <p className="text-sm text-muted-foreground">{labels.noLegalBases}</p>
      ) : (
        <div className="space-y-3">
          {memo.legal_bases.map((basis, index) => (
            <LegalBasisCard
              key={basis.id || index}
              basis={basis}
              language={memo.language}
              labels={labels}
            />
          ))}
        </div>
      )}
    </MemoSection>
  );
}
