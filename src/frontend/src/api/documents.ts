import { api } from "@/lib/api-client";
import type { ApiUrls } from "@/lib/context";

/** A parsed legal-norm citation with its canonical statute URL, if any. */
export interface NormRefEntry {
  token: string;
  label: string;
  url: string | null;
}

/** Metadata header shown above every document body. */
export interface DocumentMeta {
  /** The project document (`routes.document(id)`). */
  id: number;
  procedure_type: string;
  decision_type: string;
  decision_date: string | null;
  result: string;
  standards: string;
  standards_refs?: NormRefEntry[];
  /** Decision language: "de" / "fr" / "it" (empty when unknown). */
  language?: string;
}

/**
 * Document body: the decision's `html_text` and `raw_text` (either may be
 * empty) and, for one RAG answer, `highlighted_text`: the escaped raw text
 * with the sentences that answer cited in `<mark>`.
 */
export interface DocumentContent {
  html_text?: string;
  highlighted_text?: string;
  raw_text?: string;
}

export interface DocumentPayload {
  document: DocumentMeta;
  content: DocumentContent;
}

export function fetchDocumentContent(
  apiUrls: ApiUrls,
  documentId: string | number,
): Promise<DocumentPayload> {
  return api.get(`${apiUrls.documentContentBase}${documentId}/`);
}

/** A decision with the passages one RAG answer (its id) cited highlighted. */
export function fetchHighlightedDocumentContent(
  apiUrls: ApiUrls,
  documentRagId: string | number,
): Promise<DocumentPayload> {
  return api.get(
    `${apiUrls.documentHighlightedBase}${documentRagId}/highlighted/`,
  );
}
