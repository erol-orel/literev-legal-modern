import {
  AlertTriangle,
  BadgeCheck,
  MessageSquareWarning,
  ShieldCheck,
} from "lucide-react";

import type { MemoVerification } from "@/api/research";
import { Markdown } from "@/components/research/markdown";
import { FieldLabel, MemoSection } from "@/components/research/memo-section";
import type { MemoLabels } from "@/lib/research-labels";
import { cn } from "@/lib/utils";

function Ratio({
  label,
  verified,
  total,
}: {
  label: string;
  verified: number;
  total: number;
}) {
  const complete = total === 0 || verified >= total;
  const percent =
    total === 0 ? 100 : Math.round((Math.min(verified, total) / total) * 100);
  return (
    <div className="space-y-1.5 rounded-lg border p-3">
      <div className="flex items-center justify-between gap-2">
        <FieldLabel>{label}</FieldLabel>
        <span
          className={cn(
            "inline-flex items-center gap-1 text-sm font-semibold tabular-nums",
            complete ? "text-success" : "text-warning",
          )}
        >
          {complete && <BadgeCheck className="size-4" aria-hidden />}
          {verified}/{total}
        </span>
      </div>
      <div
        className="h-1.5 overflow-hidden rounded-full bg-secondary"
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={Math.min(verified, total)}
      >
        <div
          className={cn(
            "h-full rounded-full",
            complete ? "bg-success" : "bg-warning",
          )}
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  );
}

/**
 * What the deterministic verifier found: how many citations and quotes it
 * could match against the sources, the sentences that cite nothing, and the
 * citations it had to drop.
 */
export function VerificationPanel({
  verification,
  labels,
}: {
  verification: MemoVerification;
  labels: MemoLabels;
}) {
  const v = verification;
  const clean =
    v.citations_verified >= v.citations_total &&
    v.quotes_verified >= v.quotes_total &&
    v.unsupported_statements.length === 0 &&
    v.warnings.length === 0;

  return (
    <MemoSection
      id="memo-verification"
      title={labels.verification}
      icon={ShieldCheck}
    >
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Ratio
            label={labels.citationsVerified}
            verified={v.citations_verified}
            total={v.citations_total}
          />
          <Ratio
            label={labels.quotesVerified}
            verified={v.quotes_verified}
            total={v.quotes_total}
          />
        </div>

        {clean && (
          <p className="flex items-center gap-2 text-sm text-success">
            <BadgeCheck className="size-4" aria-hidden />
            {labels.allVerified}
          </p>
        )}

        {v.unsupported_statements.length > 0 && (
          <div className="space-y-2 rounded-lg border border-warning/40 bg-warning/5 p-3">
            <FieldLabel className="flex items-center gap-1 text-warning">
              <MessageSquareWarning className="size-3.5" aria-hidden />
              {labels.unsupportedStatements} ({v.unsupported_statements.length})
            </FieldLabel>
            <ul className="space-y-1.5 text-sm text-foreground/90">
              {v.unsupported_statements.map((statement, index) => (
                <li key={index} className="border-l-2 border-warning/50 pl-2.5">
                  <Markdown source={statement} inline />
                </li>
              ))}
            </ul>
          </div>
        )}

        {v.warnings.length > 0 && (
          <div className="space-y-2 rounded-lg border p-3">
            <FieldLabel className="flex items-center gap-1">
              <AlertTriangle className="size-3.5 text-warning" aria-hidden />
              {labels.warnings} ({v.warnings.length})
            </FieldLabel>
            <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
              {v.warnings.map((warning, index) => (
                <li key={index}>{warning}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </MemoSection>
  );
}
