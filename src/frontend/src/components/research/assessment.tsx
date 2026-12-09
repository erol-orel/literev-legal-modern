import { Check, ClipboardCopy, FilePenLine } from "lucide-react";
import { useState } from "react";

import type { ResearchMemo } from "@/api/research";
import { Markdown } from "@/components/research/markdown";
import { FieldLabel, MemoSection } from "@/components/research/memo-section";
import { MarkdownList } from "@/components/research/memo-sections";
import { Button } from "@/components/ui/button";
import { useMemoCitations } from "@/hooks/use-memo-citations";
import { useToast } from "@/hooks/use-toast";
import type { MemoLabels } from "@/lib/research-labels";
import {
  conclusionsSection,
  conclusionsTitle,
  plainText,
  stripNumbering,
} from "@/lib/research-memo";

/** A copy button whose texts follow the memo language. */
function CopyButton({ text, labels }: { text: string; labels: MemoLabels }) {
  const { toast } = useToast();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
      toast({ variant: "success", title: labels.copied });
    } catch {
      toast({ variant: "destructive", title: labels.copyFailed });
    }
  };
  return (
    <Button variant="outline" size="sm" onClick={copy} className="print:hidden">
      {copied ? (
        <Check className="text-success" aria-hidden />
      ) : (
        <ClipboardCopy aria-hidden />
      )}
      {labels.copy}
    </Button>
  );
}

/**
 * 15. « Projet d'acte »: the drafted, quantified conclusions (older memos:
 * the draft outline), with one-click copy, and the pleading outline beside
 * them. Conclusions alone are headed « Projet de conclusions ».
 */
export function ConclusionsSection({
  memo,
  labels,
}: {
  memo: ResearchMemo;
  labels: MemoLabels;
}) {
  const { context } = useMemoCitations();
  const section = conclusionsSection(memo);
  if (!section) return null;
  const text = (source: string) =>
    context ? plainText(context, source) : source;

  const numbered =
    section.kind === "conclusions"
      ? section.items
      : (section.draft?.outline ?? []).map(stripNumbering);
  const copyText = [
    section.kind === "draft" ? (section.draft?.title ?? "") : "",
    ...numbered.map((item, position) => `${position + 1}. ${text(item)}`),
  ]
    .filter(Boolean)
    .join("\n");

  return (
    <MemoSection
      id="memo-conclusions"
      title={conclusionsTitle(memo, labels)}
      icon={FilePenLine}
    >
      <div className="space-y-4">
        {numbered.length > 0 && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-start justify-between gap-2">
              {section.kind === "draft" && section.draft?.title ? (
                <p className="text-sm font-semibold text-foreground">
                  {section.draft.title}
                </p>
              ) : section.kind === "conclusions" &&
                section.pleading.length > 0 ? (
                <FieldLabel>{labels.sections.conclusions}</FieldLabel>
              ) : (
                <span />
              )}
              <CopyButton text={copyText} labels={labels} />
            </div>
            <ol className="list-decimal space-y-1.5 pl-6 text-sm leading-relaxed text-foreground/90 marker:font-semibold marker:text-muted-foreground">
              {numbered.map((part, position) => (
                <li key={position} className="pl-1">
                  <Markdown source={part} inline />
                </li>
              ))}
            </ol>
          </div>
        )}
        {section.pleading.length > 0 && (
          <div className="space-y-1.5">
            <FieldLabel>{labels.pleadingOutline}</FieldLabel>
            <MarkdownList items={section.pleading} />
          </div>
        )}
      </div>
    </MemoSection>
  );
}
