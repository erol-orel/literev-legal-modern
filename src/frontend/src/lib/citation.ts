import { parseSectionAnswers, type RagDocumentAnswer } from "@/api/rag";
import { corpusMessages } from "@/i18n/messages/corpus";
import { translator } from "@/i18n/use-t";
import { formatDate } from "@/lib/utils";

const t = translator(corpusMessages);

/**
 * A citation string for a single decision's answer (header + sections +
 * quote); the section labels and quotation marks are in the interface
 * language, the answer and the quote in the decision's.
 */
export function buildAnswerCitation(answer: RagDocumentAnswer): string {
  const { document } = answer;
  const meta = [document.procedure_type, document.decision_type, document.result]
    .filter(Boolean)
    .join(" · ");
  const header = [
    meta,
    document.decision_date ? formatDate(document.decision_date) : "",
  ]
    .filter(Boolean)
    .join(" · ");

  const section = parseSectionAnswers(answer.answer);
  const body = section
    ? (
        [
          ["facts", section.facts],
          ["subsumption", section.subsumption],
          ["conclusion", section.conclusion],
        ] as const
      )
        .filter(([, text]) => text)
        .map(([label, text]) => t("labelled", { label: t(label), text }))
        .join("\n")
    : answer.answer;

  return [
    header,
    body,
    answer.citation ? t("quoted", { text: answer.citation }) : "",
  ]
    .filter(Boolean)
    .join("\n\n");
}
