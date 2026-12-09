import { parseSectionAnswers, type RagDocumentAnswer } from "@/api/rag";
import { isLocale, type Locale } from "@/i18n/locale";
import { corpusMessages } from "@/i18n/messages/corpus";
import { translator } from "@/i18n/use-t";
import { formatDate } from "@/lib/utils";

const t = translator(corpusMessages);

/**
 * The language a decision is written in, when the app speaks it (`fr-CH` →
 * `fr`); `undefined` otherwise, which keeps the interface language.
 */
export function decisionLocale(
  language: string | null | undefined,
): Locale | undefined {
  const code = language?.slice(0, 2).toLowerCase();
  return isLocale(code) ? code : undefined;
}

/**
 * A citation string for a single decision's answer (header + sections +
 * quote), all in the decision's language: the answer and the quote are
 * written in it, so the date, section labels and quotation marks follow.
 */
export function buildAnswerCitation(answer: RagDocumentAnswer): string {
  const { document } = answer;
  const lang = decisionLocale(document.language);
  const meta = [document.procedure_type, document.decision_type, document.result]
    .filter(Boolean)
    .join(" · ");
  const header = [
    meta,
    document.decision_date ? formatDate(document.decision_date, lang) : "",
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
        .map(([label, text]) =>
          t("labelled", { label: t(label, undefined, lang), text }, lang),
        )
        .join("\n")
    : answer.answer;

  return [
    header,
    body,
    answer.citation ? t("quoted", { text: answer.citation }, lang) : "",
  ]
    .filter(Boolean)
    .join("\n\n");
}
