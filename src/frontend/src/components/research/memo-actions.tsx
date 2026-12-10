import {
  Check,
  ChevronDown,
  Copy,
  Download,
  FileText,
  FolderInput,
  Printer,
} from "lucide-react";
import { Fragment, useState } from "react";
import { Link } from "react-router";

import {
  researchReportUrl,
  type ReportFormat,
  type ReportMode,
  type Research,
  type ResearchMemo,
} from "@/api/research";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAppContext } from "@/hooks/use-app-context";
import { useToast } from "@/hooks/use-toast";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { memoToText } from "@/lib/research-memo";
import { routes } from "@/lib/routes";

type ExportKey =
  | "exportNoteWord"
  | "exportNotePdf"
  | "exportFullWord"
  | "exportFullPdf";

/** The exports, the note first: each mode in Word, then in PDF. */
const EXPORTS: ReadonlyArray<{
  mode: ReportMode;
  format: ReportFormat;
  label: ExportKey;
}> = [
  { mode: "note", format: "docx", label: "exportNoteWord" },
  { mode: "note", format: "pdf", label: "exportNotePdf" },
  { mode: "full", format: "docx", label: "exportFullWord" },
  { mode: "full", format: "pdf", label: "exportFullPdf" },
];

/**
 * Memo actions: copy as text, export (the note or the full dossier, in Word
 * or PDF), print, and "open as project", which hands the question to the
 * search workflow for a document-by-document review (`/search/?q=…`).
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
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="sm" className={action}>
            <Download aria-hidden /> {t("exportMemo")}
            <ChevronDown aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          {EXPORTS.map(({ mode, format, label }, index) => (
            <Fragment key={label}>
              {index > 0 && mode !== EXPORTS[index - 1].mode && (
                <DropdownMenuSeparator />
              )}
              <DropdownMenuItem asChild>
                <a
                  href={researchReportUrl(apiUrls, research.id, format, mode)}
                  download
                  className="cursor-pointer"
                >
                  <FileText className="text-muted-foreground" aria-hidden />
                  {t(label)}
                </a>
              </DropdownMenuItem>
            </Fragment>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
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
