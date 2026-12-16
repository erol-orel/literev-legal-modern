import { BookOpen, ExternalLink, FileText, Quote, Scale } from "lucide-react";
import { useId, type ReactNode } from "react";
import { Link } from "react-router";

import {
  DECISION_LINK_STATE,
  decisionPath,
  isResearchActive,
  type MemoCaseLaw,
  type MemoLegalBasis,
  type Research,
} from "@/api/research";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";
import {
  formatMemoDate,
  memoLabels,
  type MemoLabels,
} from "@/lib/research-labels";
import {
  caseLawAnnex,
  courtWithCanton,
  decisionLabel,
  formerLawLabel,
  holdingLine,
  practiceLevel,
  statuteLabel,
  statutesAnnex,
  statuteSite,
  verifiedPassage,
} from "@/lib/research-memo";

/** Holdings and relevance notes are cut to this many characters. */
const NOTE_MAX_CHARS = 320;

function SourceSection({
  title,
  count,
  icon: Icon,
  children,
}: {
  title: string;
  count: number;
  icon: typeof Scale;
  children: ReactNode;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="space-y-3">
      <h2
        id={headingId}
        className="flex items-center gap-2 text-base font-semibold text-foreground"
      >
        <Icon className="size-4 text-muted-foreground" aria-hidden />
        {title}
        <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium tabular-nums text-muted-foreground">
          {count}
        </span>
      </h2>
      <ul className="divide-y overflow-hidden rounded-2xl border bg-card shadow-soft">
        {children}
      </ul>
    </section>
  );
}

/** One article: its reference, heading, why it matters, its official text. */
function StatuteRow({
  basis,
  labels,
  language,
}: {
  basis: MemoLegalBasis;
  labels: MemoLabels;
  language: string;
}) {
  const t = useT(dossierMessages);
  const label = statuteLabel(basis);
  const relevance = holdingLine(basis.relevance, NOTE_MAX_CHARS);
  return (
    <li
      lang={language}
      className="flex flex-col gap-2 px-4 py-3.5 sm:flex-row sm:items-start sm:gap-4 sm:px-5"
    >
      <div className="min-w-0 flex-1 space-y-1">
        <h3 className="text-sm font-semibold text-foreground">
          {label}
          {basis.heading && (
            <span className="font-normal text-muted-foreground">
              {" "}
              — {basis.heading}
            </span>
          )}
        </h3>
        {relevance && (
          <p className="text-sm leading-relaxed text-foreground/85">
            {relevance}
          </p>
        )}
      </div>
      {basis.url && (
        <Button
          asChild
          variant="ghost"
          size="sm"
          className="shrink-0 self-start"
        >
          <a
            href={basis.url}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`${t("openOn", { site: statuteSite(basis.url) })}${labels.colon}${label}${labels.newTab}`}
          >
            <ExternalLink aria-hidden />
            {t("openOn", { site: statuteSite(basis.url) })}
          </a>
        </Button>
      )}
    </li>
  );
}

/** Court (with its canton), the practice it is, and the date. */
function decisionMeta(decision: MemoCaseLaw, labels: MemoLabels): string {
  const practice = practiceLevel(decision.level);
  return [
    courtWithCanton(decision.court, decision.canton, labels),
    practice ? labels.practice[practice] : "",
    formatMemoDate(decision.decision_date, labels),
  ]
    .filter(Boolean)
    .join(" · ");
}

/**
 * One decision: reference, court and date, outcome, holding, the verified
 * passage with its pinpoint, and the links to its text and « Cited by ».
 */
function DecisionRow({
  decision,
  labels,
  language,
}: {
  decision: MemoCaseLaw;
  labels: MemoLabels;
  language: string;
}) {
  const t = useT(dossierMessages);
  const name = decisionLabel(decision);
  const canOpen = Boolean(decision.source && decision.record_key);
  const passage = verifiedPassage(decision);
  const holding = holdingLine(decision.holding, NOTE_MAX_CHARS);
  const outcome = holdingLine(decision.outcome);
  const formerLaw = formerLawLabel(decision, labels);
  return (
    <li lang={language} className="space-y-2 px-4 py-3.5 sm:px-5">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-foreground">{name}</h3>
          {decision.leading && <Badge>{labels.leading}</Badge>}
          {formerLaw && (
            <Badge variant="warning" className="whitespace-normal text-left">
              {formerLaw}
            </Badge>
          )}
        </div>
        <p className="text-xs text-muted-foreground">
          {decisionMeta(decision, labels)}
        </p>
      </div>
      {outcome && (
        <p className="text-sm">
          <span className="font-medium text-foreground">
            {labels.outcome}
            {labels.colon}
          </span>
          {outcome}
        </p>
      )}
      {holding && (
        <p className="text-sm leading-relaxed text-foreground/85">{holding}</p>
      )}
      {passage && (
        <figure className="border-l-2 border-primary/60 pl-3.5">
          <blockquote className="font-serif text-sm italic leading-relaxed text-foreground/90">
            <Quote
              className="mr-1 inline size-3 -translate-y-0.5 text-muted-foreground"
              aria-hidden
            />
            {passage.quote}
          </blockquote>
          <figcaption className="mt-1 text-xs text-muted-foreground">
            {[passage.pinpoint, labels.quoteVerified]
              .filter(Boolean)
              .join(" · ")}
          </figcaption>
        </figure>
      )}
      <div className="flex flex-wrap items-center gap-1.5 print:hidden">
        {canOpen && (
          <>
            <Button asChild variant="secondary" size="sm">
              <Link
                to={decisionPath(
                  decision.source,
                  decision.record_key,
                  passage?.quote,
                )}
                state={DECISION_LINK_STATE}
                aria-label={`${labels.openDecision}${labels.colon}${name}`}
              >
                <FileText aria-hidden />
                {labels.openDecision}
              </Link>
            </Button>
            <Button asChild variant="ghost" size="sm">
              <Link
                to={`${decisionPath(decision.source, decision.record_key)}?view=cited-by`}
                state={DECISION_LINK_STATE}
                aria-label={t("citedByNamed", { title: name })}
              >
                <BookOpen aria-hidden />
                {t("citedBy")}
              </Link>
            </Button>
          </>
        )}
        {!canOpen && decision.url && (
          <Button asChild variant="ghost" size="sm">
            <a
              href={decision.url}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={`${labels.original}${labels.colon}${name}${labels.newTab}`}
            >
              <ExternalLink aria-hidden />
              {labels.original}
            </a>
          </Button>
        )}
      </div>
    </li>
  );
}

/**
 * « Sources »: what the memo rests on, from the memo itself (no request):
 * the articles it cites (then those it found without citing them), the
 * decisions it cites and the decisions it read without citing them. The
 * chrome follows the interface language, the sources the memo's language.
 */
export function DossierSources({ research }: { research: Research }) {
  const t = useT(dossierMessages);
  const memo = research.result;

  if (!memo) {
    return (
      <EmptyState
        icon={Scale}
        title={t(
          isResearchActive(research.status) ? "sourcesWaiting" : "noMemoTitle",
        )}
        className="py-10"
      />
    );
  }

  const labels = memoLabels(memo.language);
  const statutes = statutesAnnex(memo);
  const caseLaw = caseLawAnnex(memo);
  if (memo.legal_bases.length === 0 && memo.case_law.length === 0) {
    return <EmptyState icon={Scale} title={t("sourcesNone")} className="py-10" />;
  }

  return (
    <div className="max-w-4xl space-y-8">
      <p className="max-w-3xl text-sm text-muted-foreground">
        {t("sourcesLead")}
      </p>
      <div className="space-y-8">
        {statutes.cited.length > 0 && (
          <SourceSection
            title={t("statutesHeading")}
            count={statutes.cited.length}
            icon={Scale}
          >
            {statutes.cited.map((basis) => (
              <StatuteRow
                key={basis.id}
                basis={basis}
                labels={labels}
                language={memo.language}
              />
            ))}
          </SourceSection>
        )}
        {caseLaw.cited.length > 0 && (
          <SourceSection
            title={t("caseLawHeading")}
            count={caseLaw.cited.length}
            icon={FileText}
          >
            {caseLaw.cited.map((decision) => (
              <DecisionRow
                key={decision.id}
                decision={decision}
                labels={labels}
                language={memo.language}
              />
            ))}
          </SourceSection>
        )}
        {caseLaw.others.length > 0 && (
          <SourceSection
            title={t("decisionsReadHeading")}
            count={caseLaw.others.length}
            icon={FileText}
          >
            {caseLaw.others.map((decision) => (
              <DecisionRow
                key={decision.id}
                decision={decision}
                labels={labels}
                language={memo.language}
              />
            ))}
          </SourceSection>
        )}
        {statutes.uncited.length > 0 && (
          <SourceSection
            title={t("statutesUncited")}
            count={statutes.uncited.length}
            icon={Scale}
          >
            {statutes.uncited.map((basis) => (
              <StatuteRow
                key={basis.id}
                basis={basis}
                labels={labels}
                language={memo.language}
              />
            ))}
          </SourceSection>
        )}
      </div>
    </div>
  );
}
