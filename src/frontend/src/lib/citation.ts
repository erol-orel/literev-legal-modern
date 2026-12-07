import { parseSectionAnswers, type RagDocumentAnswer } from "@/api/rag";
import { formatDate } from "@/lib/utils";

/** A citation string for a single decision's answer (header + sections + quote). */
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
          ["Facts", section.facts],
          ["Subsumption", section.subsumption],
          ["Conclusion", section.conclusion],
        ] as const
      )
        .filter(([, text]) => text)
        .map(([label, text]) => `${label}: ${text}`)
        .join("\n")
    : answer.answer;

  return [header, body, answer.citation ? `“${answer.citation}”` : ""]
    .filter(Boolean)
    .join("\n\n");
}
