import {
  AlertTriangle,
  BadgeCheck,
  MessageSquareWarning,
  SearchX,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";

import type { ResearchMemo } from "@/api/research";
import { Markdown } from "@/components/research/markdown";
import { FieldLabel, MemoSection } from "@/components/research/memo-section";
import { useAppContext } from "@/hooks/use-app-context";
import type { MemoLabels } from "@/lib/research-labels";
import { verificationState } from "@/lib/research-memo";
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
  // Nothing checked is not "all checked": 0/0 never turns green.
  const complete = total > 0 && verified >= total;
  const percent = total === 0 ? 0 : Math.round((verified / total) * 100);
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
        aria-valuenow={verified}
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

/** Searched sources that returned nothing, so gaps in coverage are visible. */
function CoverageGaps({
  sources,
  labels,
}: {
  sources: string[];
  labels: MemoLabels;
}) {
  const { search } = useAppContext();
  if (sources.length === 0) return null;
  const names = sources.map(
    (key) =>
      search.sources.find((source) => source.value === key)?.label ?? key,
  );
  return (
    <p className="flex items-start gap-2 rounded-lg border p-3 text-sm text-foreground/90">
      <SearchX className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
      <span>
        {labels.noResultsFrom}
        {labels.colon}
        {names.join(", ")}
      </span>
    </p>
  );
}

/**
 * What the deterministic verifier found: how many citations and quotes it
 * could match against the sources, the sentences that cite nothing, and the
 * citations it had to drop. A memo without a verification report says so —
 * it is never presented as verified.
 */
export function VerificationPanel({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const v = memo.verification;
  const state = verificationState(v);
  const gaps = memo.search_trace.sources_without_results;

  return (
    <MemoSection
      id="memo-verification"
      title={labels.verification}
      icon={ShieldCheck}
    >
      <div className="space-y-4">
        {v === null ? (
          <div
            className="flex items-start gap-2 rounded-lg border border-warning/50 bg-warning/5 p-3 text-sm"
            role="note"
          >
            <ShieldAlert
              className="mt-0.5 size-4 shrink-0 text-warning"
              aria-hidden
            />
            <div>
              <p className="font-semibold text-warning">
                {labels.verificationUnavailable}
              </p>
              <p className="text-foreground/90">
                {labels.verificationUnavailableDetail}
              </p>
            </div>
          </div>
        ) : (
          <>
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

            {state === "verified" ? (
              <p className="flex items-center gap-2 text-sm text-success">
                <BadgeCheck className="size-4" aria-hidden />
                {labels.allVerified}
              </p>
            ) : (
              v.citations_total === 0 && (
                <p className="flex items-center gap-2 text-sm text-warning">
                  <ShieldAlert className="size-4" aria-hidden />
                  {labels.noCitationsVerified}
                </p>
              )
            )}

            {v.unsupported_statements.length > 0 && (
              <div className="space-y-2 rounded-lg border border-warning/40 bg-warning/5 p-3">
                <FieldLabel className="flex items-center gap-1 text-warning">
                  <MessageSquareWarning className="size-3.5" aria-hidden />
                  {labels.unsupportedStatements} (
                  {v.unsupported_statements.length})
                </FieldLabel>
                <ul className="space-y-1.5 text-sm text-foreground/90">
                  {v.unsupported_statements.map((statement, index) => (
                    <li
                      key={index}
                      className="border-l-2 border-warning/50 pl-2.5"
                    >
                      <Markdown source={statement} inline />
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {v.warnings.length > 0 && (
              <div className="space-y-2 rounded-lg border p-3">
                <FieldLabel className="flex items-center gap-1">
                  <AlertTriangle
                    className="size-3.5 text-warning"
                    aria-hidden
                  />
                  {labels.warnings} ({v.warnings.length})
                </FieldLabel>
                <ul className="list-disc space-y-1 pl-5 text-sm text-foreground/80">
                  {v.warnings.map((warning, index) => (
                    <li key={index}>{warning}</li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}

        <CoverageGaps sources={gaps} labels={labels} />
      </div>
    </MemoSection>
  );
}
