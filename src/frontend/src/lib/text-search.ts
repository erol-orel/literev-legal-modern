/*
 * Accent-, case- and whitespace-insensitive search inside a decision's text,
 * so "detention" finds "détention" and a quote copied across a line break
 * still matches. Matches are reported as ranges in the original text.
 */

export interface FoldedText {
  /** Lower-cased text without diacritics, whitespace runs collapsed to " ". */
  folded: string;
  /** For each folded character, the [start, end) range in the original text. */
  starts: number[];
  ends: number[];
}

const QUOTE_FOLDS: Record<string, string> = {
  "\u2018": "'",
  "\u2019": "'",
  "\u02bc": "'",
  "\u201c": '"',
  "\u201d": '"',
  "\u00ab": '"',
  "\u00bb": '"',
  "\u2013": "-",
  "\u2014": "-",
  // Ligatures are spelt out: "oeuvre" finds "œuvre".
  "\u0153": "oe",
  "\u0152": "oe",
  "\u00e6": "ae",
  "\u00c6": "ae",
  "\u00df": "ss",
  "\ufb01": "fi",
  "\ufb02": "fl",
  // Invisible characters are dropped: soft hyphens (PDF line breaks inside
  // words), zero-width spaces and joiners, byte-order marks.
  "\u00ad": "",
  "\u200b": "",
  "\u200c": "",
  "\u200d": "",
  "\u2060": "",
  "\ufeff": "",
};

function foldChar(char: string): string {
  const code = char.charCodeAt(0);
  if (code < 128) {
    // ASCII fast path: decisions are long, and most characters are ASCII.
    return code >= 65 && code <= 90 ? String.fromCharCode(code + 32) : char;
  }
  const special = QUOTE_FOLDS[char];
  if (special !== undefined) return special;
  return char.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

function isWhitespace(char: string): boolean {
  const code = char.charCodeAt(0);
  if (code < 128) return code === 32 || (code >= 9 && code <= 13);
  return /\s/.test(char);
}

/** Fold a text for matching while remembering where each character came from. */
export function foldText(text: string): FoldedText {
  let folded = "";
  const starts: number[] = [];
  const ends: number[] = [];
  let offset = 0;
  let previousSpace = true;

  for (const char of text) {
    const length = char.length;
    if (isWhitespace(char)) {
      if (!previousSpace) {
        folded += " ";
        starts.push(offset);
        ends.push(offset + length);
        previousSpace = true;
      }
    } else {
      const parts = foldChar(char);
      for (const part of parts) {
        folded += part;
        starts.push(offset);
        ends.push(offset + length);
      }
      // Dropped characters (soft hyphens…) leave the spacing state alone.
      if (parts) previousSpace = false;
    }
    offset += length;
  }

  return { folded, starts, ends };
}

/** Fold a search term the same way (trimmed). */
export function foldQuery(query: string): string {
  return foldText(query).folded.trim();
}

export interface TextMatch {
  start: number;
  end: number;
}

/** Every non-overlapping match of `query` in the folded text, capped at `limit`. */
export function findMatches(
  haystack: FoldedText,
  query: string,
  limit = 1000,
): TextMatch[] {
  const needle = foldQuery(query);
  if (needle.length < 2) return [];
  const matches: TextMatch[] = [];
  let from = 0;
  while (matches.length < limit) {
    const index = haystack.folded.indexOf(needle, from);
    if (index === -1) break;
    matches.push({
      start: haystack.starts[index],
      end: haystack.ends[index + needle.length - 1],
    });
    from = index + needle.length;
  }
  return matches;
}

/**
 * The search term to use for a quote: the whole quote when it occurs in the
 * text, otherwise its first words (a verified quote may differ slightly from
 * the decision, e.g. in punctuation), otherwise the quote unchanged.
 */
export function bestQuoteQuery(
  haystack: FoldedText,
  quote: string,
  words = 8,
): string {
  const trimmed = quote.trim();
  if (!trimmed || findMatches(haystack, trimmed, 1).length > 0) return trimmed;
  const prefix = trimmed.split(/\s+/).slice(0, words).join(" ");
  if (prefix !== trimmed && findMatches(haystack, prefix, 1).length > 0) {
    return prefix;
  }
  return trimmed;
}

export type TextSegment =
  | { type: "text"; value: string }
  | { type: "match"; value: string; index: number };

/** Split `text` into plain and matched segments for rendering. */
export function segmentText(text: string, matches: TextMatch[]): TextSegment[] {
  const segments: TextSegment[] = [];
  let cursor = 0;
  matches.forEach((match, index) => {
    if (match.start > cursor) {
      segments.push({ type: "text", value: text.slice(cursor, match.start) });
    }
    segments.push({
      type: "match",
      value: text.slice(match.start, match.end),
      index,
    });
    cursor = match.end;
  });
  if (cursor < text.length) {
    segments.push({ type: "text", value: text.slice(cursor) });
  }
  return segments;
}
