import {
  AlertTriangle,
  BadgeCheck,
  Info,
  MessageSquareWarning,
  ShieldAlert,
} from "lucide-react";

import type { ResearchMemo } from "@/api/research";
import { Markdown } from "@/components/research/markdown";
import {
  AnnexBody,
  Disclosure,
  FieldLabel,
  MemoSection,
} from "@/components/research/memo-section";
import { SearchQueries } from "@/components/research/search-trace";
import { useMemoCitations } from "@/hooks/use-memo-citations";
import {
  cantonName,
  fill,
  formatMemoNumber,
  formatMemoDate,
  type MemoLabels,
} from "@/lib/research-labels";
import {
  DECISION_LEVELS,
  issueNumberMap,
  methodSources,
  verificationLine,
  verificationWarnings,
} from "@/lib/research-memo";
import { revealSection, scrollToElement } from "@/lib/scroll";
import { cn } from "@/lib/utils";

/** DOM id of the method appendix, where the verification details are. */
export const METHOD_ANNEX_ID = "memo-annex-method";

/**
 * Page 1's one line on verification, in plain words: what was found word
 * for word, what the verifier removed, what is left to check. Green only
 * when nothing was removed and nothing is left to check.
 */
export function VerificationSummary({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const line = verificationLine(memo);
  const Icon =
    line.state === "verified"
      ? BadgeCheck
      : line.state === "incomplete"
        ? Info
        : ShieldAlert;
  return (
    <p
      className={cn(
        "flex items-start gap-1.5 border-t pt-3 text-xs leading-relaxed",
        line.state === "verified" ? "text-success" : "text-muted-foreground",
      )}
      data-state={line.state}
    >
      <Icon
        className={cn(
          "mt-0.5 size-3.5 shrink-0",
          line.state === "attention" || line.state === "unavailable"
            ? "text-warning"
            : undefined,
        )}
        aria-hidden
      />
      <span>
        {line.state !== "unavailable" && `${labels.verificationLead} `}
        {line.parts.join(" · ")}
        {line.state !== "unavailable" && (
          <>
            {" · "}
            <a
              href={`#${METHOD_ANNEX_ID}`}
              onClick={(event) => {
                const target = document.getElementById(METHOD_ANNEX_ID);
                if (!target) return;
                event.preventDefault();
                revealSection(target);
                scrollToElement(target);
                target.focus({ preventScroll: true });
              }}
              className="font-medium text-primary-text underline-offset-2 hover:underline print:no-underline"
            >
              {labels.verificationDetails}
            </a>
          </>
        )}
      </span>
    </p>
  );
}

/** A list of court names, collapsed behind its count on screen. */
function SourceNames({
  title,
  names,
  colon,
}: {
  title: string;
  names: string[];
  colon: string;
}) {
  if (names.length === 0) return null;
  return (
    <Disclosure label={`${title} (${names.length})`}>
      <p className="mt-1.5 text-sm leading-relaxed text-foreground/90">
        <span className="hidden font-medium print:inline">
          {title} ({names.length}){colon}
        </span>
        {names.join(", ")}
      </p>
    </Disclosure>
  );
}

/**
 * Appendix D, « Méthode et vérification »: what was searched (court names,
 * coverage per level), what the automatic check confirmed and what it did
 * not — in a lawyer's words — and the search queries (collapsed on screen,
 * printed).
 */
export function MethodAnnex({
  memo,
  labels,
  title,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
  title: string;
}) {
  const { context } = useMemoCitations();
  const trace = memo.search_trace;
  const v = memo.verification;
  const warnings = verificationWarnings(memo);
  const sources = context
    ? methodSources(context)
    : {
        searched: trace.sources_searched,
        withoutResults: trace.sources_without_results,
      };
  const levels = DECISION_LEVELS.filter((level) => trace.levels[level]);
  const show = (value: number | null) =>
    value === null ? "—" : formatMemoNumber(value, labels);
  const facts = [
    trace.decisions_considered !== null &&
      `${labels.decisionsConsidered}${labels.colon}${show(trace.decisions_considered)}`,
    trace.statutes_considered !== null &&
      `${labels.statutesConsidered}${labels.colon}${show(trace.statutes_considered)}`,
    trace.forum_canton &&
      `${labels.forumCanton}${labels.colon}${cantonName(trace.forum_canton, labels)}`,
    ...trace.regime_changes.map(
      (change) =>
        `${labels.regimeChanges} ${formatMemoDate(change.since, labels)}${labels.colon}${change.act}`,
    ),
  ].filter(Boolean);

  return (
    <MemoSection id={METHOD_ANNEX_ID} title={title}>
      <AnnexBody labels={labels}>
        <div className="space-y-4 text-sm">
          {facts.length > 0 && (
            <p className="text-muted-foreground">{facts.join(" · ")}</p>
          )}
          {levels.length > 0 && (
            <div className="overflow-x-auto rounded-md border">
              <table className="w-full text-sm">
                <caption className="sr-only">{labels.coverage}</caption>
                <thead className="bg-muted/40 text-left text-xs text-muted-foreground">
                  <tr>
                    <th scope="col" className="px-3 py-1.5 font-medium">
                      {labels.coverage}
                    </th>
                    <th
                      scope="col"
                      className="px-3 py-1.5 text-right font-medium"
                    >
                      {labels.coverageFound}
                    </th>
                    <th
                      scope="col"
                      className="px-3 py-1.5 text-right font-medium"
                    >
                      {labels.coverageRead}
                    </th>
                    <th
                      scope="col"
                      className="px-3 py-1.5 text-right font-medium"
                    >
                      {labels.coverageRetained}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {levels.map((level) => {
                    const row = trace.levels[level];
                    return (
                      <tr key={level} className="border-t">
                        <th
                          scope="row"
                          className="px-3 py-1.5 text-left font-normal"
                        >
                          {labels.levels[level]}
                        </th>
                        <td className="px-3 py-1.5 text-right tabular-nums">
                          {show(row?.found ?? null)}
                        </td>
                        <td className="px-3 py-1.5 text-right tabular-nums">
                          {show(row?.read ?? null)}
                        </td>
                        <td className="px-3 py-1.5 text-right font-semibold tabular-nums">
                          {show(row?.retained ?? null)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <div className="space-y-2">
            <SourceNames
              title={labels.sourcesSearched}
              names={sources.searched}
              colon={labels.colon}
            />
            <SourceNames
              title={labels.noResultsFrom}
              names={sources.withoutResults}
              colon={labels.colon}
            />
          </div>

          {v === null ? (
            <p
              className="flex items-start gap-2 rounded-lg border border-warning/50 bg-warning/5 p-3"
              role="note"
            >
              <ShieldAlert
                className="mt-0.5 size-4 shrink-0 text-warning"
                aria-hidden
              />
              {labels.verificationUnavailable}
            </p>
          ) : (
            <div className="space-y-1">
              <p>
                {fill(labels.citationsChecked, {
                  verified: v.citations_verified,
                  total: v.citations_total,
                })}
              </p>
              <p>
                {fill(labels.quotesChecked, {
                  verified: v.quotes_verified,
                  total: v.quotes_total,
                })}
              </p>
              <p className="text-xs text-muted-foreground">
                {labels.verificationExplain}
              </p>
            </div>
          )}

          {v && v.unsupported_statements.length > 0 && (
            <div className="space-y-2 rounded-lg border border-warning/40 bg-warning/5 p-3">
              <FieldLabel className="flex items-center gap-1 text-warning">
                <MessageSquareWarning className="size-3.5" aria-hidden />
                {labels.unsupportedStatements} (
                {v.unsupported_statements.length})
              </FieldLabel>
              <ul className="space-y-1.5 text-foreground/90">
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

          {warnings.act.length > 0 && (
            <div className="space-y-2 rounded-lg border p-3">
              <FieldLabel className="flex items-center gap-1">
                <AlertTriangle className="size-3.5 text-warning" aria-hidden />
                {labels.warnings} ({warnings.act.length})
              </FieldLabel>
              <ul className="list-disc space-y-1 pl-5 text-foreground/80">
                {warnings.act.map((warning, index) => (
                  <li key={index}>
                    <Markdown source={warning} inline />
                  </li>
                ))}
              </ul>
            </div>
          )}

          {warnings.technical.length > 0 && (
            <Disclosure
              label={`${labels.warningsTechnical} (${warnings.technical.length})`}
            >
              <p className="mt-1.5 hidden font-medium print:block">
                {labels.warningsTechnical}
              </p>
              <ul className="mt-1.5 list-disc space-y-1 pl-5 text-muted-foreground">
                {warnings.technical.map((warning, index) => (
                  <li key={index}>
                    <Markdown source={warning} inline />
                  </li>
                ))}
              </ul>
            </Disclosure>
          )}

          <SearchQueries
            memo={memo}
            labels={labels}
            issueNumbers={issueNumberMap(memo)}
          />
        </div>
      </AnnexBody>
    </MemoSection>
  );
}
