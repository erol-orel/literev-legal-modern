import {
  Check,
  ChevronDown,
  Copy,
  Download,
  FileText,
  Printer,
} from "lucide-react";
import { Fragment, useState } from "react";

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
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { useDownload } from "@/hooks/use-download";
import { useToast } from "@/hooks/use-toast";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { memoToText } from "@/lib/research-memo";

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
 * Memo actions: export (the note or the full dossier, in Word or PDF, the
 * main action), copy as text and print. On small screens copy and print
 * show their icon only (their name stays their accessible name).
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
  const download = useDownload();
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

  const action = "text-muted-foreground hover:text-foreground";

  return (
    <div
      className="flex flex-wrap items-center gap-0.5 print:hidden"
      role="toolbar"
      aria-label={t("memoActions")}
    >
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size="sm" className="mr-1" disabled={download.isPending}>
            {download.isPending ? (
              <Spinner className="size-4 text-primary-foreground" />
            ) : (
              <Download aria-hidden />
            )}{" "}
            {t(download.isPending ? "exporting" : "exportMemo")}
            <ChevronDown aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          {EXPORTS.map(({ mode, format, label }, index) => (
            <Fragment key={label}>
              {index > 0 && mode !== EXPORTS[index - 1].mode && (
                <DropdownMenuSeparator />
              )}
              <DropdownMenuItem
                className="cursor-pointer"
                onSelect={() =>
                  download.mutate({
                    url: researchReportUrl(apiUrls, research.id, format, mode),
                    fallback: `memo-${research.id}.${format}`,
                  })
                }
              >
                <FileText className="text-muted-foreground" aria-hidden />
                {t(label)}
              </DropdownMenuItem>
            </Fragment>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      <Button
        variant="ghost"
        size="sm"
        className={action}
        onClick={copy}
        aria-label={t("copyMemo")}
      >
        {copied ? (
          <Check className="text-success" aria-hidden />
        ) : (
          <Copy aria-hidden />
        )}
        <span className="hidden sm:inline">{t("copyMemo")}</span>
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className={action}
        onClick={() => window.print()}
        aria-label={t("print")}
      >
        <Printer aria-hidden />
        <span className="hidden sm:inline">{t("print")}</span>
      </Button>
    </div>
  );
}
