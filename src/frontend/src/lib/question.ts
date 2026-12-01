/*
 * Research questions are validated exactly like the backend does
 * (`literev.libs.research.service.normalize_question`): drop the control
 * characters the database rejects, collapse every run of whitespace to one
 * space, trim, then count characters (Unicode code points, as Python does).
 */

export const QUESTION_MIN_LENGTH = 10;
export const QUESTION_MAX_LENGTH = 2000;

// Python's `str.isspace()` set, which `\s` matches in `re` (JavaScript's `\s`
// differs: it adds U+FEFF and lacks U+001C–U+001F and U+0085).
/* eslint-disable no-control-regex -- these are exactly the characters to match */
const PY_WHITESPACE =
  /[\t\n\v\f\r \u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/g;
// `clean_text`: characters PostgreSQL / XML reject are removed; lone
// surrogates are removed too.
const INVALID = /[\u0000-\u0008\u000e-\u001b\u007f\ufffe\uffff]/g;
/* eslint-enable no-control-regex */
const LONE_SURROGATE =
  /[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/g;

/** The question as the backend stores it. */
export function normalizeQuestion(question: string): string {
  return question
    .replace(INVALID, "")
    .replace(LONE_SURROGATE, "")
    .replace(PY_WHITESPACE, " ")
    .trim();
}

/** The length the backend checks (code points of the normalized question). */
export function questionLength(question: string): number {
  return Array.from(normalizeQuestion(question)).length;
}

/** A user-facing problem with a research question, or null when it is fine. */
export function validateQuestion(question: string): string | null {
  const length = questionLength(question);
  if (length === 0) return "Type your legal question first.";
  if (length < QUESTION_MIN_LENGTH) {
    return `Describe the question in a few more words (at least ${QUESTION_MIN_LENGTH} characters).`;
  }
  if (length > QUESTION_MAX_LENGTH) {
    return `Keep the question to ${QUESTION_MAX_LENGTH.toLocaleString(
      "en-US",
    )} characters or fewer (currently ${length.toLocaleString("en-US")}).`;
  }
  return null;
}
