import { Check, ClipboardCopy, FilePenLine, Split } from "lucide-react";
import { useState } from "react";

import type { ResearchMemo } from "@/api/research";
import { CitationList } from "@/components/research/citation-chip";
import { Markdown } from "@/components/research/markdown";
import { FieldLabel, MemoSection } from "@/components/research/memo-section";
import { Button } from "@/components/ui/button";
import { useMemoCitations } from "@/hooks/use-memo-citations";
import { useToast } from "@/hooks/use-toast";
import { draftToText } from "@/lib/research-memo";
import type { MemoLabels } from "@/lib/research-labels";

type SectionProps = { memo: ResearchMemo; labels: MemoLabels };

/**
 * The answer branched on facts the question leaves open: one card per
 * scenario — "If <condition>, then <outcome>" — with its amount range.
 */
export function ScenariosSection({ memo, labels }: SectionProps) {
  const scenarios = memo.assessment?.scenarios ?? [];
  if (scenarios.length === 0) return null;
  return (
    <MemoSection
      id="memo-scenarios"
      title={labels.scenarios}
      icon={Split}
      count={scenarios.length}
    >
      <ol className="grid gap-3 lg:grid-cols-2">
        {scenarios.map((scenario, index) => (
          <li
            key={scenario.id || index}
            className="flex flex-col gap-2 rounded-xl border bg-muted/25 p-4 print:break-inside-avoid"
          >
            <div className="flex items-start gap-2">
              <span
                className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary/15 text-xs font-semibold text-primary-text ring-1 ring-inset ring-primary/25"
                aria-hidden
              >
                {scenario.id || index + 1}
              </span>
              <h3 className="text-sm font-semibold text-foreground">
                <span className="text-muted-foreground">
                  {labels.scenarioIf}
                </span>{" "}
                {scenario.condition}
              </h3>
            </div>
            {scenario.outcome && (
              <div className="text-sm text-foreground/90">
                <span className="font-medium text-muted-foreground">
                  {labels.scenarioThen}
                  {labels.colon}
                </span>
                <Markdown source={scenario.outcome} inline />
              </div>
            )}
            {scenario.amount_range && (
              <p className="mt-auto rounded-lg border bg-card px-3 py-2 text-sm">
                <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  {labels.amountRange}
                </span>
                <span className="block font-semibold tabular-nums text-foreground">
                  {scenario.amount_range}
                </span>
              </p>
            )}
            <CitationList ids={scenario.citations} />
          </li>
        ))}
      </ol>
    </MemoSection>
  );
}

/** The outline of the filing, numbered, with one-click copy. */
export function DraftSection({ memo, labels }: SectionProps) {
  const { index } = useMemoCitations();
  const { toast } = useToast();
  const [copied, setCopied] = useState(false);
  const draft = memo.draft;
  if (!draft) return null;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(draftToText(draft, index));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
      toast({ variant: "success", title: "Outline copied" });
    } catch {
      toast({
        variant: "destructive",
        title: "Copy failed",
        description: "The clipboard is unavailable in this browser.",
      });
    }
  };

  return (
    <MemoSection id="memo-draft" title={labels.draft} icon={FilePenLine}>
      <div className="space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          {draft.title ? (
            <FieldLabel className="text-sm normal-case tracking-normal text-foreground">
              {draft.title}
            </FieldLabel>
          ) : (
            <span />
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={copy}
            className="print:hidden"
          >
            {copied ? (
              <Check className="text-success" aria-hidden />
            ) : (
              <ClipboardCopy aria-hidden />
            )}
            Copy outline
          </Button>
        </div>
        <ol className="list-decimal space-y-1.5 pl-6 text-sm text-foreground/90 marker:font-semibold marker:text-muted-foreground">
          {draft.outline.map((part, position) => (
            <li key={position} className="pl-1">
              <Markdown source={part} inline />
            </li>
          ))}
        </ol>
      </div>
    </MemoSection>
  );
}
