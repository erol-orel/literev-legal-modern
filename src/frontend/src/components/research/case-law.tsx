import {
  BadgeCheck,
  Check,
  Copy,
  ExternalLink,
  FileText,
  Gavel,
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
import { CitationChip } from "@/components/research/citation-chip";
import { Markdown } from "@/components/research/markdown";
import { NotRelevantToggle } from "@/components/research/memo-feedback";
import { FieldLabel, MemoSection } from "@/components/research/memo-section";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useCitationTarget } from "@/hooks/use-memo-citations";
import { useToast } from "@/hooks/use-toast";
import {
  formatAmount,
  formatMemoDate,
  issueNumbersLabel,
  type MemoLabels,
} from "@/lib/research-labels";
import {
  assessmentLabels,
  caseLawTitle,
  decisionReference,
  groupCaseLaw,
  issueNumberMap,
  practiceLevel,
} from "@/lib/research-memo";

/** Stance in words first; the colour only repeats it. */
const STANCE_VARIANT: Record<DecisionStance, BadgeProps["variant"]> = {
  favourable: "success",
  adverse: "warning",
  mixed: "secondary",
  neutral: "muted",
};

const OPEN_AT_PASSAGE = "Open at passage";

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
      toast({ variant: "success", title: "Reference copied" });
    } catch {
      toast({
        variant: "destructive",
        title: "Copy failed",
        description: "The clipboard is unavailable in this browser.",
      });
    }
  };
  return (
    <Button variant="ghost" size="sm" onClick={copy}>
      {copied ? (
        <Check className="text-success" aria-hidden />
      ) : (
        <Copy aria-hidden />
      )}
      Copy reference
    </Button>
  );
}

/**
 * A verbatim excerpt with whether the verifier found it in the decision;
 * `passagePath` adds a link to read it in the decision (verified ones only),
 * whose accessible name ends with `passageName` (which decision, where).
 */
function Quote({
  text,
  verified,
  language,
  labels,
  passagePath,
  passageName,
}: {
  text: string;
  verified: boolean;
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
                ? `${OPEN_AT_PASSAGE}: ${passageName}`
                : OPEN_AT_PASSAGE
            }
            className="inline-flex items-center gap-1 font-medium text-primary-text hover:underline print:hidden"
          >
            <FileText className="size-3.5" aria-hidden />
            {OPEN_AT_PASSAGE}
          </Link>
        )}
      </figcaption>
    </figure>
  );
}

/**
 * The reader's assessment as badges: stance, relevance, leading case, former
 * law and the memo issues the decision addresses. Nothing for older memos.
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
  if (
    !decision.stance &&
    !decision.relevance_level &&
    !issues &&
    !decision.leading &&
    !decision.former_law
  )
    return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-[0.7rem] font-semibold uppercase tracking-wide text-muted-foreground">
        {labels.assessment}
        <span className="sr-only">{labels.colon}</span>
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
      {decision.former_law && (
        <Badge variant="warning">{labels.formerLaw}</Badge>
      )}
      {issues && <Badge variant="outline">{issues}</Badge>}
    </div>
  );
}

/**
 * One line per decision, in the order of the cards: what a litigator scans
 * first (which decisions help, which the other side will cite).
 */
/** Court, canton and, for a body that is not a court, its kind. */
function courtLine(decision: MemoCaseLaw, labels: MemoLabels): string {
  const practice = practiceLevel(decision.level);
  return [
    decision.court,
    decision.canton && decision.canton !== "CH" ? decision.canton : "",
    practice ? labels.practice[practice] : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

function CaseLawOverview({
  decisions,
  labels,
  issueNumbers,
}: {
  decisions: MemoCaseLaw[];
  labels: MemoLabels;
  issueNumbers: ReadonlyMap<string, number>;
}) {
  return (
    <details open className="group rounded-lg border print:hidden">
      <summary className="cursor-pointer select-none px-4 py-2.5 text-sm font-semibold text-foreground">
        {labels.caseLawOverview}
      </summary>
      <div className="overflow-x-auto border-t">
        <table className="w-full text-left text-xs">
          <thead className="bg-muted/40 text-muted-foreground">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">
                <span className="sr-only">{labels.sources}</span>
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                {labels.columnDecision}
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                {labels.columnCourt}
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                {labels.columnDate}
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                {labels.assessment}
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                {labels.issueRef.other}
              </th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {decisions.map((decision, index) => (
              <tr key={decision.id || index} className="align-top">
                <td className="px-3 py-2">
                  {decision.id && <CitationChip id={decision.id} />}
                </td>
                <td className="px-3 py-2 font-medium text-foreground">
                  {decision.citation || decision.record_key}
                </td>
                <td className="px-3 py-2 text-muted-foreground">
                  {courtLine(decision, labels)}
                </td>
                <td className="whitespace-nowrap px-3 py-2 tabular-nums text-muted-foreground">
                  {formatMemoDate(decision.decision_date, labels)}
                </td>
                <td className="px-3 py-2 text-foreground">
                  {assessmentLabels(
                    { ...decision, issues: [] },
                    labels,
                    issueNumbers,
                  ).join(" · ")}
                </td>
                <td className="px-3 py-2 tabular-nums text-muted-foreground">
                  {decision.issues
                    .map((id) => issueNumbers.get(id))
                    .filter((n): n is number => n !== undefined)
                    .sort((a, b) => a - b)
                    .join(", ")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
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
  const date = formatMemoDate(decision.decision_date, labels);
  const canOpen = Boolean(decision.source && decision.record_key);

  return (
    <article
      {...target}
      className="scroll-mt-24 space-y-3 rounded-lg border p-4 outline-hidden transition-shadow duration-300 data-[highlighted=true]:border-primary data-[highlighted=true]:bg-primary/5 data-[highlighted=true]:ring-2 data-[highlighted=true]:ring-primary/40 print:break-inside-avoid"
    >
      <header className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="outline" className="font-mono text-[0.7rem]">
            {decision.id}
          </Badge>
          <h4 className="text-sm font-semibold text-foreground">
            {decision.citation || decision.court || decision.record_key}
          </h4>
          {decision.language && (
            <Badge variant="secondary" className="uppercase">
              {decision.language}
            </Badge>
          )}
        </div>
        <p className="text-xs text-muted-foreground">
          {[
            decision.court,
            decision.canton && decision.canton !== "CH" ? decision.canton : "",
            date,
            decision.pinpoint,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <AssessmentBadges
          decision={decision}
          labels={labels}
          issueNumbers={issueNumbers}
        />
      </header>

      {decision.holding && (
        <div className="space-y-0.5">
          <FieldLabel>{labels.holding}</FieldLabel>
          <Markdown
            source={decision.holding}
            className="text-sm text-foreground/90"
          />
        </div>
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

      {decision.quote && (
        <Quote
          text={decision.quote}
          verified={decision.quote_verified}
          language={decision.language}
          labels={labels}
        />
      )}

      {decision.points.length > 0 && (
        <div className="space-y-1.5">
          <FieldLabel>{labels.points}</FieldLabel>
          <ul className="space-y-2.5">
            {decision.points.map((point, index) => (
              <li key={index} className="space-y-1 text-sm">
                <p className="font-medium text-foreground">
                  {point.rule}
                  {point.pinpoint && (
                    <span className="font-normal text-muted-foreground">
                      {" "}
                      ({point.pinpoint})
                    </span>
                  )}
                </p>
                {point.quote && (
                  <Quote
                    text={point.quote}
                    verified={point.quote_verified}
                    language={decision.language}
                    labels={labels}
                    passagePath={
                      canOpen
                        ? decisionPath(
                            decision.source,
                            decision.record_key,
                            point.quote,
                          )
                        : undefined
                    }
                    passageName={[
                      decision.citation || decision.record_key,
                      point.pinpoint,
                    ]
                      .filter(Boolean)
                      .join(", ")}
                  />
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {decision.cited.length > 0 && (
        <p className="text-xs text-muted-foreground">
          <span className="font-semibold uppercase tracking-wide">
            {labels.cited}
          </span>
          {labels.colon}
          {decision.cited.join(" ; ")}
        </p>
      )}

      {decision.amounts.length > 0 && (
        <div className="space-y-1">
          <FieldLabel>{labels.amountsAwarded}</FieldLabel>
          <ul className="flex flex-wrap gap-1.5">
            {decision.amounts.map((amount, index) => (
              <li
                key={index}
                className="rounded-md border bg-muted/30 px-2 py-1 text-xs text-foreground"
              >
                <span className="font-semibold tabular-nums">
                  {formatAmount(amount, labels)}
                </span>
                {amount.days !== null && (
                  <span className="tabular-nums text-muted-foreground">
                    {" "}
                    · {amount.days} {labels.daysUnit}
                  </span>
                )}
                {amount.basis && (
                  <span className="text-muted-foreground">
                    {" "}
                    · {amount.basis}
                  </span>
                )}
                {amount.context && (
                  <span className="text-muted-foreground">
                    {" "}
                    — {amount.context}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-1.5 pt-1 print:hidden">
        {canOpen && (
          <Button asChild variant="secondary" size="sm">
            <Link
              to={decisionPath(
                decision.source,
                decision.record_key,
                decision.quote,
              )}
              state={DECISION_LINK_STATE}
              aria-label={`Open ${
                decision.citation || "the decision"
              } (full text${decision.quote ? ", quote highlighted" : ""})`}
            >
              <FileText aria-hidden />
              Open decision
            </Link>
          </Button>
        )}
        {decision.url && (
          <Button asChild variant="ghost" size="sm">
            <a
              href={decision.url}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={`Original of ${
                decision.citation || "the decision"
              } (opens in a new tab)`}
            >
              <ExternalLink aria-hidden />
              Original
            </a>
          </Button>
        )}
        <CopyReferenceButton decision={decision} labels={labels} />
        <NotRelevantToggle
          decisionId={decision.id}
          citation={decision.citation || decision.record_key}
        />
      </div>
      {decision.url && (
        <p className="hidden break-all text-xs text-muted-foreground print:block">
          {decision.url}
        </p>
      )}
      {decision.source === ECHR_SOURCE && (
        // The Court's terms require its credit wherever its text (holding,
        // quotes) is reproduced.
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
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
        </p>
      )}
    </article>
  );
}

export function CaseLawSection({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const groups = groupCaseLaw(memo.case_law);
  const issueNumbers = issueNumberMap(memo);
  const ordered = groups.flatMap((group) => group.decisions);
  return (
    <MemoSection
      id="memo-case-law"
      title={caseLawTitle(memo.case_law, labels)}
      icon={Gavel}
      count={memo.case_law.length}
    >
      {groups.length === 0 ? (
        <p className="text-sm text-muted-foreground">{labels.noCaseLaw}</p>
      ) : (
        <div className="space-y-6">
          {ordered.length > 1 && (
            <CaseLawOverview
              decisions={ordered}
              labels={labels}
              issueNumbers={issueNumbers}
            />
          )}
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
    </MemoSection>
  );
}
