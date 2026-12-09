import type { RagContext, RagDocumentAnswer } from "@/api/rag";
import { ConfidenceMeter } from "@/components/rag/confidence";
import { meanConfidence } from "@/lib/confidence";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { cn, formatNumber, formatPercent } from "@/lib/utils";

type VerdictKey = "oui" | "non" | "peut_etre" | "mixte";

const VERDICT_LABEL = {
  oui: "yes",
  non: "no",
  peut_etre: "maybe",
  mixte: "mixed",
} as const satisfies Record<VerdictKey, string>;

const VERDICT_BAR: Record<VerdictKey, string> = {
  oui: "bg-success",
  non: "bg-destructive",
  peut_etre: "bg-warning",
  mixte: "bg-muted-foreground",
};

const VERDICT_ORDER: VerdictKey[] = ["oui", "non", "peut_etre", "mixte"];

/**
 * The answer-first hero: the general summary reads as the lead, with the
 * closed-question verdict distribution, aggregate confidence, key
 * considerations and the rule of law grouped beneath it. This is the first
 * thing a jurist sees — the direct answer to their question.
 */
export function AnswerVerdict({
  context,
  answers,
}: {
  context: RagContext;
  answers: RagDocumentAnswer[];
}) {
  const t = useT(corpusMessages);
  const current = context.current;
  if (!current) return null;

  const confidence = meanConfidence(answers);
  const dominant = current.show_closed_stats
    ? VERDICT_ORDER.reduce<VerdictKey | null>((best, key) => {
        if (best === null) return key;
        return current.counts[key] > current.counts[best] ? key : best;
      }, null)
    : null;

  return (
    <Card className="overflow-hidden">
      <div className="h-1 w-full bg-linear-to-r from-primary/70 to-primary" />
      <CardContent className="space-y-5 pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            {t("generalSummary")}
          </p>
          {dominant && (
            <Badge
              variant={
                dominant === "oui"
                  ? "success"
                  : dominant === "non"
                    ? "destructive"
                    : dominant === "peut_etre"
                      ? "warning"
                      : "muted"
              }
              className="text-sm"
            >
              {t(VERDICT_LABEL[dominant])} ·{" "}
              {formatPercent(current.percentages[dominant], 2)}
            </Badge>
          )}
        </div>

        {current.summary_text ? (
          <p className="font-serif text-lg leading-relaxed text-foreground">
            {current.summary_text}
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">
            {t("noGeneralSummary")}
          </p>
        )}

        {current.show_closed_stats && (
          <div className="space-y-2">
            <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-secondary">
              {VERDICT_ORDER.map((key) =>
                current.percentages[key] > 0 ? (
                  <div
                    key={key}
                    className={cn("h-full", VERDICT_BAR[key])}
                    style={{ width: `${current.percentages[key]}%` }}
                    title={`${t(VERDICT_LABEL[key])} — ${formatNumber(current.counts[key])} (${formatPercent(current.percentages[key], 2)})`}
                  />
                ) : null,
              )}
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {VERDICT_ORDER.map((key) => (
                <div key={key} className="flex items-center gap-1.5 text-xs">
                  <span
                    className={cn("size-2 rounded-full", VERDICT_BAR[key])}
                    aria-hidden
                  />
                  <span className="text-muted-foreground">
                    {t(VERDICT_LABEL[key])}
                  </span>
                  <span className="font-medium tabular-nums text-foreground">
                    {formatNumber(current.counts[key])} (
                    {formatPercent(current.percentages[key], 2)})
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {confidence != null && (
          <div className="space-y-1.5 rounded-lg border bg-muted/30 p-3">
            <div className="flex items-center justify-between">
              <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {t("answerConfidence")}
              </p>
              <span className="text-xs text-muted-foreground">
                {t("meanFaithfulness")}
              </span>
            </div>
            <ConfidenceMeter score={confidence} />
          </div>
        )}

        {current.considerations.length > 0 && (
          <div className="space-y-2">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              {t("keyConsiderations")}
            </p>
            <ul className="space-y-2">
              {current.considerations.slice(0, 8).map((consideration, index) => (
                <li key={index} className="space-y-1 text-sm">
                  <div className="flex items-start justify-between gap-3">
                    <span className="text-foreground/90">
                      {consideration.text}
                    </span>
                    <Badge variant="muted" className="shrink-0 tabular-nums">
                      {formatPercent(consideration.percent)}
                    </Badge>
                  </div>
                  {consideration.procedure_types.length > 0 && (
                    // Which decision types raised this consideration — a
                    // traceable link between the summary and the corpus.
                    <div className="flex flex-wrap gap-1">
                      {consideration.procedure_types.map((type) => (
                        <Badge
                          key={type}
                          variant="outline"
                          className="text-[0.7rem] font-normal"
                        >
                          {type}
                        </Badge>
                      ))}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}

        {current.regle_droit && (
          <div className="rounded-lg border-l-2 border-primary bg-muted/30 p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              {t("ruleOfLaw")}
            </p>
            <p className="mt-1 text-sm leading-relaxed text-foreground/90">
              {current.regle_droit}
            </p>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
