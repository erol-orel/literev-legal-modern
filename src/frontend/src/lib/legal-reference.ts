/*
 * What someone types to reach a text directly: the citation of a decision
 * (« ATF 143 IV 339 », « 6B_123/2020 », « CAPH/38/2022 », « VB.2021.00186 »)
 * or of a statute article (« art. 336a CO »). Only the whole text counts: a
 * question that quotes one stays a question.
 */

const DECISION_FORMS = [
  // Published Federal Court decisions: ATF / BGE / DTF volume part page.
  /^(?:ATF|BGE|DTF)\s*\d{1,3}\s+[IV]{1,3}[ab]?\s+\d{1,4}(?:\s*(?:consid\.|E\.|c\.)\s*[\d.a-z]+)?$/i,
  /^\d{1,3}\s+[IV]{1,3}[ab]?\s+\d{1,4}$/,
  // Federal dockets, since 2007 (6B_123/2020) and before (6S.12/2005).
  /^\d[A-Z][_.\s]\d{1,5}\/\d{4}$/i,
  // Other federal courts: B-1234/2020, BB.2019.12, SK.2020.3.
  /^[A-F]-\d{1,5}\/\d{4}$/i,
  // Cantonal references: CAPH/38/2022, ATA/123/2021, ACJC/12/2024.
  /^[A-Z]{2,6}\/\d{1,5}\/\d{4}$/i,
  // VB.2021.00186, HE 2019 123, 720.2020.12, CPEN.2011.24.
  /^[A-Z]{1,5}[.\s]\d{4}[.\s-]\d{1,5}$/i,
  /^\d{3}[.\s]\d{2,4}[.\s]\d{1,5}$/,
  // ECtHR application numbers: 29553/08.
  /^\d{3,5}\/\d{2}$/,
];

/** The citation to look up, spaces tidied; null for anything else. */
export function decisionCitation(text: string): string | null {
  const tidy = text.replace(/\s+/g, " ").trim();
  return DECISION_FORMS.some((form) => form.test(tidy)) ? tidy : null;
}

const STATUTE =
  /^(?:art(?:icle|ikel|icolo)?\.?\s*)(\d{1,4}(?:\s?[a-z]|\s?(?:bis|ter|quater|quinquies))?)(?:\s+(?:al|abs|cpv|let|lit|lett|bst|ch|ziff|n)\.?\s*[\da-z]+)*\s+([A-Z][\p{L}.]{0,11})$/iu;

/** The act and article of a statute reference; null for anything else. */
export function statuteReference(
  text: string,
): { act: string; article: string } | null {
  const match = STATUTE.exec(text.replace(/\s+/g, " ").trim());
  if (!match) return null;
  return { act: match[2], article: match[1].replace(/\s/g, "").toLowerCase() };
}
