import { Check, Copy, FileText, FolderInput, Printer } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import {
  researchReportUrl,
  type Research,
  type ResearchMemo,
} from "@/api/research";
import { Button } from "@/components/ui/button";
import { useAppContext } from "@/hooks/use-app-context";
import { useToast } from "@/hooks/use-toast";
import { memoToText } from "@/lib/research-memo";
import { routes } from "@/lib/routes";

/**
 * Memo actions: copy as text, Word export, print, and "open as project",
 * which hands the question to the search workflow for a document-by-document
 * review (`/search/?q=…`).
 */
export function MemoActions({
  research,
  memo,
}: {
  research: Research;
  memo: ResearchMemo;
}) {
  const { api: apiUrls, search } = useAppContext();
  const { toast } = useToast();
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      const text = memoToText(memo, research.question, {
        sourceLabels: new Map(
          search.sources.map((source) => [source.value, source.label]),
        ),
        createdAt: research.created_at,
      });
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
      toast({ variant: "success", title: "Memo copied as text" });
    } catch {
      toast({
        variant: "destructive",
        title: "Copy failed",
        description: "The clipboard is unavailable in this browser.",
      });
    }
  };

  const projectParams = new URLSearchParams({ q: research.question });

  const action = "text-muted-foreground hover:text-foreground";

  return (
    <div
      className="flex flex-wrap items-center gap-0.5 print:hidden"
      role="toolbar"
      aria-label="Memo actions"
    >
      <Button variant="ghost" size="sm" className={action} onClick={copy}>
        {copied ? (
          <Check className="text-success" aria-hidden />
        ) : (
          <Copy aria-hidden />
        )}
        Copy memo
      </Button>
      <Button asChild variant="ghost" size="sm" className={action}>
        <a href={researchReportUrl(apiUrls, research.id)} download>
          <FileText aria-hidden /> Word
        </a>
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className={action}
        onClick={() => window.print()}
      >
        <Printer aria-hidden /> Print
      </Button>
      <Button asChild variant="ghost" size="sm" className={action}>
        <Link to={`${routes.newProject}?${projectParams.toString()}`}>
          <FolderInput aria-hidden /> Open as project
        </Link>
      </Button>
    </div>
  );
}
