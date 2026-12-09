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
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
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
  const t = useT(researchMessages);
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
      toast({ variant: "success", title: t("memoCopied") });
    } catch {
      toast({
        variant: "destructive",
        title: t("copyFailed"),
        description: t("clipboardUnavailable"),
      });
    }
  };

  const projectParams = new URLSearchParams({ q: research.question });

  const action = "text-muted-foreground hover:text-foreground";

  return (
    <div
      className="flex flex-wrap items-center gap-0.5 print:hidden"
      role="toolbar"
      aria-label={t("memoActions")}
    >
      <Button variant="ghost" size="sm" className={action} onClick={copy}>
        {copied ? (
          <Check className="text-success" aria-hidden />
        ) : (
          <Copy aria-hidden />
        )}
        {t("copyMemo")}
      </Button>
      <Button asChild variant="ghost" size="sm" className={action}>
        <a href={researchReportUrl(apiUrls, research.id)} download>
          <FileText aria-hidden /> {t("word")}
        </a>
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className={action}
        onClick={() => window.print()}
      >
        <Printer aria-hidden /> {t("print")}
      </Button>
      <Button asChild variant="ghost" size="sm" className={action}>
        <Link to={`${routes.newProject}?${projectParams.toString()}`}>
          <FolderInput aria-hidden /> {t("openAsProject")}
        </Link>
      </Button>
    </div>
  );
}
