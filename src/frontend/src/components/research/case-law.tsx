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
import { Link } from "react-router-dom";

import {
  DECISION_LINK_STATE,
  decisionPath,
  ECHR_CREDIT,
  ECHR_SOURCE,
  HUDOC_URL,
  type MemoCaseLaw,
  type ResearchMemo,
} from "@/api/research";
import { Markdown } from "@/components/research/markdown";
import { FieldLabel, MemoSection } from "@/components/research/memo-section";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useCitationTarget } from "@/hooks/use-memo-citations";
import { useToast } from "@/hooks/use-toast";
import {
  formatAmount,
  formatMemoDate,
  type MemoLabels,
} from "@/lib/research-labels";
import { decisionReference, groupCaseLaw } from "@/lib/research-memo";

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

/** A verbatim excerpt with whether the verifier found it in the decision. */
function Quote({
  text,
  verified,
  language,
  labels,
}: {
  text: string;
  verified: boolean;
  language: string;
  labels: MemoLabels;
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
      </figcaption>
    </figure>
  );
}

function DecisionCard({
  decision,
  labels,
}: {
  decision: MemoCaseLaw;
  labels: MemoLabels;
}) {
  const target = useCitationTarget(decision.id);
  const date = formatMemoDate(decision.decision_date, labels);
  const canOpen = Boolean(decision.source && decision.record_key);

  return (
    <article
      {...target}
      className="scroll-mt-24 space-y-3 rounded-lg border p-4 outline-none transition-shadow duration-300 data-[highlighted=true]:border-primary data-[highlighted=true]:bg-primary/5 data-[highlighted=true]:ring-2 data-[highlighted=true]:ring-primary/40 print:break-inside-avoid"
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
  return (
    <MemoSection
      id="memo-case-law"
      title={labels.caseLaw}
      icon={Gavel}
      count={memo.case_law.length}
    >
      {groups.length === 0 ? (
        <p className="text-sm text-muted-foreground">{labels.noCaseLaw}</p>
      ) : (
        <div className="space-y-6">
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
                />
              ))}
            </section>
          ))}
        </div>
      )}
    </MemoSection>
  );
}
