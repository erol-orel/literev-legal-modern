import { useQuery } from "@tanstack/react-query";
import { ExternalLink, FileText } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router";

import { PageHeader } from "@/components/common/page-header";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { useAppContext } from "@/hooks/use-app-context";
import { useDocumentTitle } from "@/hooks/use-document-title";
import {
  fetchDocumentContent,
  fetchHighlightedDocumentContent,
  type DocumentContent,
  type DocumentMeta,
} from "@/api/documents";
import { ApiError } from "@/lib/api-client";
import { routes } from "@/lib/routes";
import { sanitizeHtml } from "@/lib/sanitize";
import { formatDate } from "@/lib/utils";

/**
 * The full text of a project's decision. With `?answer=<id>` (a RAG answer
 * about it), the passages that answer cited are highlighted.
 */
export function DocumentPage() {
  const { documentId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const answerId = searchParams.get("answer") ?? "";
  const { api: apiUrls } = useAppContext();

  const query = useQuery({
    queryKey: ["document", documentId, answerId],
    queryFn: () =>
      answerId
        ? fetchHighlightedDocumentContent(apiUrls, answerId)
        : fetchDocumentContent(apiUrls, documentId),
    enabled: Boolean(documentId),
  });
  const document = query.data?.document;
  useDocumentTitle(document ? document.procedure_type || "Decision" : "Decision");

  if (query.isLoading) {
    return (
      <>
        <PageHeader title="Decision" />
        <Card>
          <CardContent className="space-y-3 py-6">
            <Skeleton className="h-6 w-48" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-2/3" />
          </CardContent>
        </Card>
      </>
    );
  }

  if (query.isError || !query.data || !document) {
    return (
      <>
        <PageHeader title="Decision" />
        <Alert variant="destructive">
          <AlertTitle>Could not load the decision</AlertTitle>
          <AlertDescription>
            {query.error instanceof ApiError
              ? query.error.messages.join(" ")
              : "Please try again."}
          </AlertDescription>
        </Alert>
      </>
    );
  }

  // An answer about another decision: offer that decision, not this one's
  // text with someone else's passages.
  if (answerId && String(document.id) !== documentId) {
    return (
      <>
        <PageHeader title="Decision" />
        <Alert>
          <AlertTitle>This answer is about another decision</AlertTitle>
          <AlertDescription>
            <Link
              className="font-medium text-primary-text underline-offset-2 hover:underline"
              to={routes.document(document.id, answerId)}
            >
              Open {document.procedure_type || "that decision"}
            </Link>
          </AlertDescription>
        </Alert>
      </>
    );
  }

  const { content } = query.data;
  const highlights = Boolean(answerId && content.highlighted_text?.includes("<mark>"));

  return (
    <>
      <PageHeader
        title={document.procedure_type || "Decision"}
        description={
          !answerId
            ? undefined
            : highlights
              ? "The passages the answer cited are highlighted."
              : "The passages the answer cited could not be found in the text."
        }
      />
      <Card>
        <CardContent className="p-6">
          <DocumentMetadata document={document} />
          <Separator className="my-5" />
          <DocumentBody content={content} highlights={highlights} />
        </CardContent>
      </Card>
    </>
  );
}

function DocumentMetadata({ document }: { document: DocumentMeta }) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {document.language && (
          <Badge variant="outline" className="uppercase">
            {document.language}
          </Badge>
        )}
      </div>
      <p className="text-sm text-foreground">
        <span className="font-semibold">{document.decision_type || "—"}</span>
        {document.decision_date ? `, ${formatDate(document.decision_date)}` : ""}
        {"  "}
        <span className="text-muted-foreground">Result:</span>{" "}
        {document.result || "—"}
      </p>
      <p className="text-sm">
        <span className="font-semibold text-muted-foreground">Norms:</span>{" "}
        {document.standards_refs && document.standards_refs.length > 0 ? (
          document.standards_refs.map((ref, index) => (
            <span key={`${ref.token}-${index}`}>
              {index > 0 && (
                <span className="text-muted-foreground"> · </span>
              )}
              {ref.url ? (
                <a
                  href={ref.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-0.5 text-primary-text underline-offset-2 hover:underline"
                  title="Open the statute on Fedlex"
                >
                  {ref.label}
                  <ExternalLink className="size-3 shrink-0" />
                </a>
              ) : (
                <span className="text-foreground/90">{ref.label}</span>
              )}
            </span>
          ))
        ) : (
          <>{document.standards || "—"}</>
        )}
      </p>
    </div>
  );
}

function DocumentBody({
  content,
  highlights,
}: {
  content: DocumentContent;
  highlights: boolean;
}) {
  // Server-rendered HTML/text, sanitized before injection (the corpus includes
  // externally scraped decisions). `legal-prose` styling lives in index.css so
  // both themes read well. The highlighted text is the plain text with the
  // cited passages in `<mark>`, so it comes before the HTML rendering.
  if (highlights && content.highlighted_text) {
    return (
      <article
        className="legal-prose whitespace-pre-wrap wrap-break-word"
        dangerouslySetInnerHTML={{
          __html: sanitizeHtml(content.highlighted_text),
        }}
      />
    );
  }

  if (content.html_text) {
    return (
      <article
        className="legal-prose"
        dangerouslySetInnerHTML={{ __html: sanitizeHtml(content.html_text) }}
      />
    );
  }

  if (content.raw_text) {
    return (
      <pre className="legal-prose whitespace-pre-wrap wrap-break-word font-sans">
        {content.raw_text}
      </pre>
    );
  }

  return (
    <EmptyState
      icon={FileText}
      title="No content available"
      description="This document has no readable text to display."
    />
  );
}
