import { FileText } from "lucide-react";

import type { RagContext } from "@/api/rag";
import { RagFactsTable } from "@/components/rag/facts-table";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAppContext } from "@/hooks/use-app-context";

/**
 * The extractable report: the "key elements" and "statutes" tables the
 * pipeline produced, and the Word memo of the run (its question, summary,
 * rule of law and every cited decision) a jurist can drop into a memo.
 */
export function ReportPanel({ context }: { context: RagContext }) {
  const { api: apiUrls } = useAppContext();
  const current = context.current;
  if (!current) return null;

  // Server-rendered Word memo (see `api-rag-report-docx`); session-cookie auth,
  // so a plain download link works.
  const docxUrl = `${apiUrls.ragReportBase}${context.project.id}/${current.id}/report.docx/`;

  const showKeyElements =
    current.has_section_ans &&
    Boolean(current.summary_text) &&
    current.key_elements.length > 0;
  const showLawArticles = current.law_articles.length > 0;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="text-base">Report</CardTitle>
            <CardDescription>Extract the analysis for your memo.</CardDescription>
          </div>
          <Button asChild variant="default" size="sm">
            <a href={docxUrl} download>
              <FileText className="size-3.5" /> Word
            </a>
          </Button>
        </div>
      </CardHeader>
      {(showKeyElements || showLawArticles) && (
        <CardContent>
          {showKeyElements && showLawArticles ? (
            <Tabs defaultValue="key-elements">
              <TabsList>
                <TabsTrigger value="key-elements">Key elements</TabsTrigger>
                <TabsTrigger value="law-articles">Statutes</TabsTrigger>
              </TabsList>
              <TabsContent value="key-elements" className="pt-3">
                <RagFactsTable rows={current.key_elements} />
              </TabsContent>
              <TabsContent value="law-articles" className="pt-3">
                <RagFactsTable rows={current.law_articles} />
              </TabsContent>
            </Tabs>
          ) : showKeyElements ? (
            <RagFactsTable title="Key elements" rows={current.key_elements} />
          ) : (
            <RagFactsTable title="Statutes" rows={current.law_articles} />
          )}
        </CardContent>
      )}
    </Card>
  );
}
