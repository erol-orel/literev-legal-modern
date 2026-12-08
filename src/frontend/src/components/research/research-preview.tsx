import {
  BadgeCheck,
  BookOpen,
  ExternalLink,
  FileText,
  Gavel,
  Hourglass,
  ListChecks,
  TriangleAlert,
} from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import {
  DECISION_LINK_STATE,
  decisionPath,
  type PreviewDecision,
  type ResearchPreview as Preview,
} from "@/api/research";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import {
  formatMemoDate,
  memoLabels,
  type MemoLabels,
} from "@/lib/research-labels";
import {
  caseLawTitle,
  practiceLevel,
  verifiedPassage,
} from "@/lib/research-memo";

const TEXT = {
  title: "Found so far",
  note: "Provisional: the memo will confirm, complete or leave out these items.",
  plan: "Research plan",
  planNote:
    "Planned by the assistant from your question; not checked against the sources.",
  decisionsNote:
    "Citations, quotations and amounts in each holding are checked against the decision and the provisions found as soon as it is read, as in the memo.",
  keywordMatch: "keyword match",
  decisionsRead: (read: number, total: number) => `${read} of ${total} read`,
  decisionsFound: (count: number) => `${count} found by the searches`,
  waiting: "Waiting to be read",
  failed: "Could not be read",
  openAtPassage: "Open at passage",
  openDecision: "Open decision",
  fedlex: "Fedlex",
  newTab: " (opens in a new tab)",
};

function PreviewSection({
  id,
  title,
  icon: Icon,
  aside,
  children,
}: {
  id: string;
  title: string;
  icon: typeof Gavel;
  aside?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="space-y-2">
      <h3
        id={id}
        className="flex flex-wrap items-center gap-2 text-sm font-semibold text-foreground"
      >
        <Icon className="size-4 text-muted-foreground" aria-hidden />
        {title}
        {aside && (
          <span className="text-xs font-normal text-muted-foreground">
            {aside}
          </span>
        )}
      </h3>
      {children}
    </section>
  );
}

function DecisionRow({
  decision,
  labels,
}: {
  decision: PreviewDecision;
  labels: MemoLabels;
}) {
  const passage = decision.status === "read" ? verifiedPassage(decision) : null;
  const canOpen = Boolean(decision.source && decision.record_key);
  const practice = practiceLevel(decision.level);
  const meta = [
    decision.court,
    decision.canton && decision.canton !== "CH" ? decision.canton : "",
    formatMemoDate(decision.decision_date, labels),
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <li className="space-y-1.5 rounded-lg border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium text-foreground">
          {decision.citation || decision.record_key}
        </span>
        {practice && (
          <Badge variant="secondary">{labels.practice[practice]}</Badge>
        )}
        {decision.stance && (
          <Badge
            variant={decision.stance === "adverse" ? "warning" : "muted"}
            title={labels.assessment}
          >
            {labels.stances[decision.stance]}
          </Badge>
        )}
        {decision.relevance_level && (
          <Badge variant="outline" title={labels.assessment}>
            {labels.relevanceLevels[decision.relevance_level]}
          </Badge>
        )}
        {decision.leading && <Badge>{labels.leading}</Badge>}
        {decision.former_law && (
          <Badge variant="warning">{labels.formerLaw}</Badge>
        )}
        {decision.status === "pending" && (
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <Hourglass className="size-3" aria-hidden />
            {TEXT.waiting}
          </span>
        )}
        {decision.status === "failed" && (
          <span className="inline-flex items-center gap-1 text-xs text-warning">
            <TriangleAlert className="size-3" aria-hidden />
            {TEXT.failed}
          </span>
        )}
      </div>
      {meta && <p className="text-xs text-muted-foreground">{meta}</p>}
      {decision.holding && (
        <p className="whitespace-pre-line text-foreground/90">
          {decision.holding}
        </p>
      )}
      {passage && (
        <figure className="space-y-1">
          <blockquote
            lang={decision.language || undefined}
            className="border-l-2 border-primary/40 pl-3 font-serif italic text-foreground/80"
          >
            « {passage.quote} »
          </blockquote>
          <figcaption className="flex flex-wrap items-center gap-2 pl-3 text-xs">
            <span className="inline-flex items-center gap-1 font-medium text-success">
              <BadgeCheck className="size-3.5" aria-hidden />
              {labels.quoteVerified}
            </span>
            {passage.pinpoint && (
              <span className="text-muted-foreground">{passage.pinpoint}</span>
            )}
          </figcaption>
        </figure>
      )}
      {canOpen && decision.status !== "pending" && (
        <Link
          to={decisionPath(
            decision.source,
            decision.record_key,
            passage?.quote,
          )}
          state={DECISION_LINK_STATE}
          aria-label={`${passage ? TEXT.openAtPassage : TEXT.openDecision}: ${
            decision.citation || decision.record_key
          }`}
          className="inline-flex items-center gap-1 text-xs font-medium text-primary-text hover:underline"
        >
          <FileText className="size-3.5" aria-hidden />
          {passage ? TEXT.openAtPassage : TEXT.openDecision}
        </Link>
      )}
    </li>
  );
}

/**
 * What a running research has established so far, under the progress
 * stepper: the research plan (issues and facts to establish, said to be
 * unchecked), the provisions found and the decisions as each is read (the
 * holding after the memo's checks, the verified passage). Headings follow
 * the language of the question.
 */
export function ResearchPreview({ preview }: { preview: Preview }) {
  const labels = memoLabels(preview.language);
  const read = preview.decisions.filter((d) => d.status === "read").length;
  // Read decisions first, in reading order; the rest keep the search order.
  const decisions = [
    ...preview.decisions.filter((d) => d.status === "read"),
    ...preview.decisions.filter((d) => d.status !== "read"),
  ];

  return (
    <Card role="region" aria-labelledby="research-preview-title">
      <CardContent
        lang={preview.language || undefined}
        className="space-y-5 px-5 pb-6 pt-5 sm:px-6"
      >
        <div className="space-y-1">
          <h2
            id="research-preview-title"
            lang="en"
            className="text-base font-semibold text-foreground"
          >
            {TEXT.title}
          </h2>
          <p lang="en" className="text-xs text-muted-foreground">
            {TEXT.note}
          </p>
        </div>

        {(preview.issues.length > 0 || preview.missing_facts.length > 0) && (
          <section
            aria-labelledby="research-preview-plan"
            className="space-y-3 rounded-lg border border-dashed p-3"
          >
            <div lang="en" className="space-y-0.5">
              <h3
                id="research-preview-plan"
                className="text-sm font-semibold text-foreground"
              >
                {TEXT.plan}
              </h3>
              <p className="text-xs text-muted-foreground">{TEXT.planNote}</p>
            </div>
            {preview.issues.length > 0 && (
              <PreviewSection
                id="research-preview-issues"
                title={labels.issues}
                icon={ListChecks}
              >
                <ol className="list-decimal space-y-1 pl-5 text-sm text-foreground">
                  {preview.issues.map((issue) => (
                    <li key={issue.id || issue.question}>{issue.question}</li>
                  ))}
                </ol>
              </PreviewSection>
            )}
            {preview.missing_facts.length > 0 && (
              <PreviewSection
                id="research-preview-facts"
                title={labels.missingFacts}
                icon={TriangleAlert}
              >
                <ul className="list-disc space-y-1 pl-5 text-sm text-foreground">
                  {preview.missing_facts.map((fact) => (
                    <li key={fact}>{fact}</li>
                  ))}
                </ul>
              </PreviewSection>
            )}
          </section>
        )}

        {preview.statutes.length > 0 && (
          <PreviewSection
            id="research-preview-statutes"
            title={labels.legalBases}
            icon={BookOpen}
          >
            <ul className="space-y-1 text-sm">
              {preview.statutes.map((statute) => (
                <li
                  key={statute.id || statute.label}
                  className="flex flex-wrap items-baseline gap-x-2"
                >
                  <span className="font-medium text-foreground">
                    {statute.label}
                  </span>
                  {statute.heading && (
                    <span className="text-muted-foreground">
                      {statute.heading}
                    </span>
                  )}
                  {!statute.from_plan && (
                    <span lang="en" className="text-xs text-muted-foreground">
                      ({TEXT.keywordMatch})
                    </span>
                  )}
                  {statute.url && (
                    <a
                      href={statute.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      lang="en"
                      className="inline-flex items-center gap-1 text-xs font-medium text-primary-text hover:underline"
                    >
                      <ExternalLink className="size-3" aria-hidden />
                      {TEXT.fedlex}
                      <span className="sr-only">
                        {statute.label}
                        {TEXT.newTab}
                      </span>
                    </a>
                  )}
                </li>
              ))}
            </ul>
          </PreviewSection>
        )}

        {preview.decisions_found !== null && (
          <PreviewSection
            id="research-preview-decisions"
            title={caseLawTitle(preview.decisions, labels)}
            icon={Gavel}
            aside={
              <span lang="en">
                {TEXT.decisionsRead(read, preview.decisions.length)}
                {" · "}
                {TEXT.decisionsFound(preview.decisions_found)}
              </span>
            }
          >
            <p lang="en" className="text-xs text-muted-foreground">
              {TEXT.decisionsNote}
            </p>
            {decisions.length > 0 ? (
              <ul className="space-y-2">
                {decisions.map((decision) => (
                  <DecisionRow
                    key={`${decision.source}/${decision.record_key}`}
                    decision={decision}
                    labels={labels}
                  />
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">
                {labels.noCaseLaw}
              </p>
            )}
          </PreviewSection>
        )}
      </CardContent>
    </Card>
  );
}
