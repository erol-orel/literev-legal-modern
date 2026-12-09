import { ChevronDown, ExternalLink } from "lucide-react";
import { useId, useState } from "react";

import {
  useStatute,
  type MemoLegalBasis,
  type ResearchMemo,
  type StatuteArticle,
} from "@/api/research";
import { StatuteCitedBy } from "@/components/decision/statute-cited-by";
import { Markdown } from "@/components/research/markdown";
import {
  Disclosure,
  FieldLabel,
  MemoSection,
} from "@/components/research/memo-section";
import { Skeleton } from "@/components/ui/skeleton";
import { useCitationTarget } from "@/hooks/use-memo-citations";
import { ApiError } from "@/lib/api-client";
import { fill, type MemoLabels } from "@/lib/research-labels";
import {
  shorten,
  statuteExcerpt,
  statuteLabel,
  statutesAnnex,
} from "@/lib/research-memo";
import { cn } from "@/lib/utils";

/** Fedlex is a name: the same in every language. */
const FEDLEX = "Fedlex";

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
 * The text of an article the memo carries without it, fetched from the
 * statute index the first time it is opened. Not printed.
 */
function FetchedArticle({
  basis,
  language,
  labels,
}: {
  basis: MemoLegalBasis;
  language: string;
  labels: MemoLabels;
}) {
  const [open, setOpen] = useState(false);
  const regionId = useId();
  const statute = useStatute(basis.act, basis.article, language, open);
  if (!basis.act || !basis.article) return null;
  return (
    <div className="print:hidden">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={regionId}
        onClick={() => setOpen((value) => !value)}
        className="inline-flex items-center gap-1 rounded text-xs font-medium text-primary-text hover:underline"
      >
        <ChevronDown
          className={cn("size-3.5 transition-transform", open && "rotate-180")}
          aria-hidden
        />
        {labels.fullArticle}
      </button>
      <div
        id={regionId}
        hidden={!open}
        className="mt-2 rounded-md border-l-2 border-primary/40 bg-muted/30 p-3 font-serif text-sm leading-relaxed text-foreground/90"
      >
        {statute.isLoading ? (
          <div className="space-y-2" aria-busy="true">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-5/6" />
          </div>
        ) : statute.data ? (
          <StatuteParagraphs article={statute.data} />
        ) : statute.isError ? (
          <p className="font-sans text-xs text-muted-foreground" role="alert">
            {statute.error instanceof ApiError && statute.error.status === 404
              ? labels.articleNotIndexed
              : labels.articleUnavailable}
          </p>
        ) : null}
      </div>
    </div>
  );
}

/** The cited paragraph of an article, quoted. */
function ExcerptQuote({ text }: { text: string }) {
  return (
    <blockquote className="whitespace-pre-line rounded-md border-l-2 border-primary/40 bg-muted/30 p-3 font-serif text-sm leading-relaxed text-foreground/90">
      {text}
    </blockquote>
  );
}

/**
 * The statute paragraph an issue relies on, quoted under it — collapsed to
 * one line on screen, in full on paper.
 */
export function InlineStatute({
  basis,
  labels,
}: {
  basis: MemoLegalBasis;
  labels: MemoLabels;
}) {
  const { cited } = statuteExcerpt(basis);
  if (!cited) return null;
  return (
    <Disclosure
      label={
        <span>
          <span className="sr-only">
            {labels.statuteText}
            {labels.colon}
          </span>
          <span className="font-semibold">{statuteLabel(basis)}</span>
          <span className="font-normal text-muted-foreground">
            {" "}
            — {shorten(cited, 90)}
          </span>
        </span>
      }
      buttonClassName="max-w-full"
    >
      <div className="mt-2">
        <ExcerptQuote text={cited} />
      </div>
    </Disclosure>
  );
}

function StatuteCard({
  basis,
  language,
  labels,
}: {
  basis: MemoLegalBasis;
  language: string;
  labels: MemoLabels;
}) {
  const target = useCitationTarget(basis.id);
  const { cited, partial } = statuteExcerpt(basis);
  const label = statuteLabel(basis);
  return (
    <article
      {...target}
      className="scroll-mt-24 space-y-2 rounded-lg border p-4 outline-hidden transition-shadow duration-300 data-[highlighted=true]:border-primary data-[highlighted=true]:bg-primary/5 data-[highlighted=true]:ring-2 data-[highlighted=true]:ring-primary/40 print:break-inside-avoid"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 space-y-0.5">
          <h3 className="text-sm font-semibold text-foreground">
            {label}
            {basis.sr && (
              <span className="font-normal text-muted-foreground">
                {" · "}
                {fill(labels.classifiedNumber, { sr: basis.sr })}
              </span>
            )}
          </h3>
          {basis.heading && (
            <p className="text-sm italic text-muted-foreground">
              {basis.heading}
            </p>
          )}
        </div>
        {basis.url && (
          <a
            href={basis.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs font-medium text-foreground transition-colors hover:bg-accent print:hidden"
            aria-label={`${FEDLEX}: ${label}${labels.newTab}`}
          >
            {FEDLEX}
            <ExternalLink className="size-3" aria-hidden />
          </a>
        )}
      </div>
      {cited ? (
        <ExcerptQuote text={cited} />
      ) : (
        <FetchedArticle basis={basis} language={language} labels={labels} />
      )}
      {partial && (
        <Disclosure label={labels.fullArticle}>
          <FieldLabel className="mt-2 hidden print:block">
            {labels.fullArticle}
          </FieldLabel>
          <p className="mt-2 whitespace-pre-line rounded-md bg-muted/20 p-3 font-serif text-sm leading-relaxed text-foreground/80 print:mt-1 print:p-0">
            {basis.text}
          </p>
        </Disclosure>
      )}
      {basis.relevance && (
        <div className="space-y-0.5">
          <FieldLabel>{labels.relevance}</FieldLabel>
          <Markdown
            source={basis.relevance}
            className="text-sm text-foreground/90"
          />
        </div>
      )}
      {basis.act && basis.article && (
        // « Décisions qui appliquent cet article »: counted once opened.
        <StatuteCitedBy
          act={basis.act}
          article={basis.article}
          language={language}
          countOnOpen
        />
      )}
      {basis.url && (
        <p className="hidden break-all text-xs text-muted-foreground print:block">
          {basis.url}
        </p>
      )}
    </article>
  );
}

/** An article the memo lists without citing it: one line, its link. */
function UncitedStatute({
  basis,
  labels,
}: {
  basis: MemoLegalBasis;
  labels: MemoLabels;
}) {
  const target = useCitationTarget(basis.id);
  return (
    <li
      {...target}
      className="scroll-mt-24 rounded outline-hidden data-[highlighted=true]:bg-primary/5 data-[highlighted=true]:ring-2 data-[highlighted=true]:ring-primary/40"
    >
      {basis.url ? (
        <a
          href={basis.url}
          target="_blank"
          rel="noopener noreferrer"
          className="font-medium text-primary-text hover:underline"
        >
          {statuteLabel(basis)}
          <span className="sr-only">{labels.newTab}</span>
        </a>
      ) : (
        <span className="font-medium text-foreground">
          {statuteLabel(basis)}
        </span>
      )}
      {basis.heading && (
        <span className="italic text-muted-foreground">
          {" — "}
          {basis.heading}
        </span>
      )}
      {basis.relevance && (
        <span className="text-foreground/90">
          {" — "}
          <Markdown source={basis.relevance} inline />
        </span>
      )}
    </li>
  );
}

/**
 * Appendix B, « Textes légaux »: each article the memo cites, its cited
 * paragraph (or letter) in full and the rest of the article collapsed on
 * screen, printed in full; then, one line each, the articles the memo lists
 * without citing them (older memos kept what the search found).
 */
export function StatutesAnnex({
  memo,
  labels,
  title,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
  title: string;
}) {
  const { cited, uncited } = statutesAnnex(memo);
  return (
    <MemoSection
      id="memo-annex-statutes"
      title={title}
      count={cited.length + uncited.length}
    >
      <div className="space-y-4">
        {cited.length > 0 && (
          <div className="space-y-3">
            {cited.map((basis, index) => (
              <StatuteCard
                key={basis.id || index}
                basis={basis}
                language={memo.language}
                labels={labels}
              />
            ))}
          </div>
        )}
        {uncited.length > 0 && (
          <div className="space-y-1.5">
            <FieldLabel>{labels.uncitedStatutes}</FieldLabel>
            <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed marker:text-muted-foreground">
              {uncited.map((basis, index) => (
                <UncitedStatute
                  key={basis.id || index}
                  basis={basis}
                  labels={labels}
                />
              ))}
            </ul>
          </div>
        )}
      </div>
    </MemoSection>
  );
}
