import {
  BadgeCheck,
  Check,
  Copy,
  ExternalLink,
  FileText,
  ShieldAlert,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import {
  DECISION_LINK_STATE,
  decisionPath,
  ECHR_CREDIT,
  ECHR_SOURCE,
  HUDOC_URL,
  type DecisionStance,
  type MemoCaseLaw,
  type ResearchMemo,
} from "@/api/research";
import { Markdown } from "@/components/research/markdown";
import { NotRelevantToggle } from "@/components/research/memo-feedback";
import {
  AnnexBody,
  Disclosure,
  FieldLabel,
  MemoSection,
} from "@/components/research/memo-section";
import { MemoTable } from "@/components/research/memo-table";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  citationElementId,
  useCitationTarget,
  useMemoCitations,
} from "@/hooks/use-memo-citations";
import { useToast } from "@/hooks/use-toast";
import {
  formatMemoDate,
  issueNumbersLabel,
  type MemoLabels,
} from "@/lib/research-labels";
import {
  caseLawAnnex,
  courtWithCanton,
  decisionLabel,
  decisionReference,
  formerLawLabel,
  groupCaseLaw,
  holdingLine,
  issueNumberMap,
  otherDecisionAssessment,
  otherPoints,
  practiceLevel,
  verifiedPassage,
} from "@/lib/research-memo";

/** Stance in words first; the colour only repeats it. */
const STANCE_VARIANT: Record<DecisionStance, BadgeProps["variant"]> = {
  favourable: "success",
  adverse: "warning",
  mixed: "secondary",
  neutral: "muted",
};

function CopyReferenceButton({
  decision,
  labels,
}: {
  decision: MemoCaseLaw;
  labels: MemoLabels;
}) {
  const { toast } = useToast();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(decisionReference(decision, labels));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
      toast({ variant: "success", title: labels.copied });
    } catch {
      toast({ variant: "destructive", title: labels.copyFailed });
    }
  };
  return (
    <Button variant="ghost" size="sm" onClick={copy}>
      {copied ? (
        <Check className="text-success" aria-hidden />
      ) : (
        <Copy aria-hidden />
      )}
      {labels.copyReference}
    </Button>
  );
}

/**
 * A verbatim excerpt with whether the verifier found it in the decision;
 * `passagePath` adds a link to read it in the decision (verified ones only).
 */
function Quote({
  text,
  verified,
  pinpoint,
  language,
  labels,
  passagePath,
  passageName,
}: {
  text: string;
  verified: boolean;
  pinpoint: string;
  language: string;
  labels: MemoLabels;
  passagePath?: string;
  passageName?: string;
}) {
  return (
    <figure className="space-y-1.5">
      <blockquote
        lang={language || undefined}
        className="border-l-2 border-primary/40 pl-3 font-serif text-sm italic leading-relaxed text-foreground/80"
      >
        « {text} »
      </blockquote>
      <figcaption className="flex flex-wrap items-center gap-2 pl-3 text-xs">
        {pinpoint && (
          <span className="text-muted-foreground">
            {labels.consideration}
            {labels.colon}
            {pinpoint}
          </span>
        )}
        {verified ? (
          <span className="inline-flex items-center gap-1 font-medium text-success">
            <BadgeCheck className="size-3.5" aria-hidden />
            {labels.quoteVerified}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 font-medium text-warning">
            <ShieldAlert className="size-3.5" aria-hidden />
            {labels.quoteUnverified}
          </span>
        )}
        {verified && passagePath && (
          <Link
            to={passagePath}
            state={DECISION_LINK_STATE}
            aria-label={
              passageName
                ? `${labels.openAtPassage}${labels.colon}${passageName}`
                : labels.openAtPassage
            }
            className="inline-flex items-center gap-1 font-medium text-primary-text hover:underline print:hidden"
          >
            <FileText className="size-3.5" aria-hidden />
            {labels.openAtPassage}
          </Link>
        )}
      </figcaption>
    </figure>
  );
}

/**
 * The reader's assessment as badges: stance, relevance, leading case,
 * former law (with the provision that changed, when the memo says) and the
 * issues the decision addresses.
 */
function AssessmentBadges({
  decision,
  labels,
  issueNumbers,
}: {
  decision: MemoCaseLaw;
  labels: MemoLabels;
  issueNumbers: ReadonlyMap<string, number>;
}) {
  const issues = issueNumbersLabel(decision.issues, issueNumbers, labels);
  const formerLaw = formerLawLabel(decision, labels);
  if (
    !decision.stance &&
    !decision.relevance_level &&
    !issues &&
    !decision.leading &&
    !formerLaw
  )
    return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="sr-only">
        {labels.assessment}
        {labels.colon}
      </span>
      {decision.stance && (
        <Badge variant={STANCE_VARIANT[decision.stance]}>
          {labels.stances[decision.stance]}
        </Badge>
      )}
      {decision.relevance_level && (
        <Badge variant="outline">
          {labels.relevanceLevels[decision.relevance_level]}
        </Badge>
      )}
      {decision.leading && <Badge variant="default">{labels.leading}</Badge>}
      {formerLaw && (
        <Badge variant="warning" className="whitespace-normal text-left">
          {formerLaw}
        </Badge>
      )}
      {issues && <Badge variant="outline">{issues}</Badge>}
    </div>
  );
}

/** Court (with its canton), kind of body for practice, date. */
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

function DecisionCard({
  decision,
  labels,
  issueNumbers,
}: {
  decision: MemoCaseLaw;
  labels: MemoLabels;
  issueNumbers: ReadonlyMap<string, number>;
}) {
  const target = useCitationTarget(decision.id);
  const canOpen = Boolean(decision.source && decision.record_key);
  const passage = verifiedPassage(decision);
  const points = otherPoints(decision);
  const name = decisionLabel(decision);
  const pathAt = (quote: string) =>
    canOpen ? decisionPath(decision.source, decision.record_key, quote) : "";

  return (
    <article
      {...target}
      className="scroll-mt-24 space-y-3 rounded-lg border p-4 outline-hidden transition-shadow duration-300 data-[highlighted=true]:border-primary data-[highlighted=true]:bg-primary/5 data-[highlighted=true]:ring-2 data-[highlighted=true]:ring-primary/40 print:break-inside-avoid"
    >
      <header className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <h4 className="text-sm font-semibold text-foreground">{name}</h4>
          {decision.language && (
            <Badge variant="secondary" className="uppercase">
              {decision.language}
            </Badge>
          )}
        </div>
        <p className="text-xs text-muted-foreground">
          {decisionMeta(decision, labels)}
        </p>
        <AssessmentBadges
          decision={decision}
          labels={labels}
          issueNumbers={issueNumbers}
        />
      </header>

      {decision.outcome && (
        <p className="text-sm">
          <span className="font-medium text-foreground">
            {labels.outcome}
            {labels.colon}
          </span>
          <Markdown source={decision.outcome} inline />
        </p>
      )}
      {decision.facts && (
        <p className="text-sm text-foreground/90">
          <span className="font-medium text-foreground">
            {labels.decisionFacts}
            {labels.colon}
          </span>
          <Markdown source={decision.facts} inline />
        </p>
      )}
      {decision.holding && (
        <div className="space-y-0.5">
          <FieldLabel>{labels.holding}</FieldLabel>
          <Markdown
            source={decision.holding}
            className="text-sm text-foreground/90"
          />
        </div>
      )}
      {passage ? (
        <Quote
          text={passage.quote}
          verified
          pinpoint={passage.pinpoint}
          language={decision.language}
          labels={labels}
          passagePath={pathAt(passage.quote)}
          passageName={[name, passage.pinpoint].filter(Boolean).join(", ")}
        />
      ) : (
        decision.pinpoint && (
          <p className="text-xs text-muted-foreground">
            {labels.consideration}
            {labels.colon}
            {decision.pinpoint}
          </p>
        )
      )}
      {decision.relevance && (
        <div className="space-y-0.5">
          <FieldLabel>{labels.relevance}</FieldLabel>
          <Markdown
            source={decision.relevance}
            className="text-sm text-foreground/90"
          />
        </div>
      )}

      {points.length > 0 && (
        <Disclosure label={`${labels.otherPassages} (${points.length})`}>
          <ul className="mt-2 space-y-2.5">
            {points.map((point, index) => (
              <li key={index} className="space-y-1 text-sm">
                {(point.rule || point.pinpoint) && (
                  <p className="font-medium text-foreground">
                    {point.rule}
                    {point.pinpoint && (
                      <span className="font-normal text-muted-foreground">
                        {point.rule ? " " : ""}({point.pinpoint})
                      </span>
                    )}
                  </p>
                )}
                {point.quote && (
                  <Quote
                    text={point.quote}
                    verified={point.quote_verified}
                    pinpoint=""
                    language={decision.language}
                    labels={labels}
                    passagePath={pathAt(point.quote)}
                    passageName={[name, point.pinpoint]
                      .filter(Boolean)
                      .join(", ")}
                  />
                )}
              </li>
            ))}
          </ul>
        </Disclosure>
      )}

      {decision.cited.length > 0 && (
        <p className="text-xs text-muted-foreground">
          <span className="font-semibold">{labels.cited}</span>
          {labels.colon}
          {decision.cited.join(" ; ")}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-1.5 pt-1 print:hidden">
        {canOpen && (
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
        )}
        {decision.url && (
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
        <CopyReferenceButton decision={decision} labels={labels} />
        <NotRelevantToggle
          decisionId={decision.id}
          citation={name}
          labels={labels}
        />
      </div>
      {decision.url && (
        <p className="hidden break-all text-xs text-muted-foreground print:block">
          {decision.url}
        </p>
      )}
      {decision.source === ECHR_SOURCE && <EchrCredit labels={labels} />}
    </article>
  );
}

/**
 * The Court's terms require its credit wherever its text (holding, quotes)
 * is reproduced.
 */
function EchrCredit({ labels }: { labels: MemoLabels }) {
  return (
    <p className="text-xs text-muted-foreground">
      {ECHR_CREDIT}
      {" · "}
      <a
        href={HUDOC_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="underline underline-offset-2 hover:text-foreground"
      >
        HUDOC
        <span className="sr-only">{labels.newTab}</span>
      </a>
    </p>
  );
}

/**
 * Appendix A, « Jurisprudence »: the decisions the memo's body cites, as
 * cards by court level (practice after the courts), then the other
 * decisions consulted as a compact table.
 */
export function CaseLawAnnex({
  memo,
  labels,
  title,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
  title: string;
}) {
  const { highlightedId, clean } = useMemoCitations();
  const { cited, others } = caseLawAnnex(memo);
  const issueNumbers = issueNumberMap(memo);
  const groups = groupCaseLaw(cited);
  const otherRows = groupCaseLaw(others).flatMap((group) => group.decisions);

  return (
    <MemoSection
      id="memo-annex-case-law"
      title={title}
      count={memo.case_law.length}
    >
      <AnnexBody count={memo.case_law.length} labels={labels}>
        <div className="space-y-6">
          {groups.length > 0 && (
            <div className="space-y-4">
              <FieldLabel>{labels.citedDecisions}</FieldLabel>
              {groups.map(({ level, decisions }) => (
                <section
                  key={level}
                  aria-labelledby={`memo-case-law-${level}`}
                  className="space-y-3"
                >
                  <h3
                    id={`memo-case-law-${level}`}
                    className="flex items-center gap-2 text-sm font-semibold text-foreground"
                  >
                    {labels.levels[level]}
                    <Badge variant="muted" className="tabular-nums">
                      {decisions.length}
                    </Badge>
                  </h3>
                  {decisions.map((decision, index) => (
                    <DecisionCard
                      key={decision.id || `${level}-${index}`}
                      decision={decision}
                      labels={labels}
                      issueNumbers={issueNumbers}
                    />
                  ))}
                </section>
              ))}
            </div>
          )}
          {otherRows.length > 0 && (
            <div className="space-y-2">
              <FieldLabel>{labels.otherDecisions}</FieldLabel>
              <MemoTable
                caption={labels.otherDecisions}
                labels={labels}
                rows={otherRows}
                rowKey={(row, position) => row.id || String(position)}
                rowProps={(row) =>
                  row.id
                    ? {
                        id: citationElementId(row.id),
                        tabIndex: -1,
                        "data-highlighted": highlightedId === row.id,
                      }
                    : {}
                }
                columns={[
                  {
                    key: "decision",
                    header: labels.columnDecision,
                    cell: (row) =>
                      row.source && row.record_key ? (
                        <Link
                          to={decisionPath(row.source, row.record_key)}
                          state={DECISION_LINK_STATE}
                          className="font-medium text-primary-text hover:underline"
                        >
                          {decisionLabel(row)}
                        </Link>
                      ) : (
                        <span className="font-medium">
                          {decisionLabel(row)}
                        </span>
                      ),
                  },
                  {
                    key: "court",
                    header: labels.columnCourt,
                    cell: (row) =>
                      courtWithCanton(row.court, row.canton, labels),
                    has: (row) => Boolean(row.court),
                  },
                  {
                    key: "date",
                    header: labels.columnDate,
                    cell: (row) => formatMemoDate(row.decision_date, labels),
                    has: (row) => Boolean(row.decision_date),
                    className: "whitespace-nowrap",
                  },
                  {
                    key: "outcome",
                    header: labels.outcome,
                    cell: (row) => <Markdown source={row.outcome} inline />,
                    has: (row) => Boolean(row.outcome),
                  },
                  {
                    key: "holding",
                    header: labels.columnHolding,
                    cell: (row) => (
                      <span className="block space-y-0.5">
                        {row.holding && (
                          // Three lines on screen; paper has it whole.
                          <span className="line-clamp-3 text-foreground/90 print:line-clamp-none">
                            {holdingLine(clean(row.holding))}
                          </span>
                        )}
                        {row.facts && (
                          <span className="block text-xs text-muted-foreground">
                            {labels.decisionFacts}
                            {labels.colon}
                            {holdingLine(clean(row.facts))}
                          </span>
                        )}
                      </span>
                    ),
                    has: (row) => Boolean(row.holding || row.facts),
                    className: "sm:w-[40%]",
                  },
                  {
                    key: "assessment",
                    header: labels.columnAssessment,
                    cell: (row) => otherDecisionAssessment(row, labels),
                    has: (row) => otherDecisionAssessment(row, labels) !== "",
                  },
                ]}
              />
              {otherRows.some((row) => row.source === ECHR_SOURCE) && (
                <EchrCredit labels={labels} />
              )}
            </div>
          )}
        </div>
      </AnnexBody>
    </MemoSection>
  );
}
