/*
 * Pieces of a decision's text for rendering: the find-in-text matches, the
 * links to cited decisions and statutes, and the anchors of its sections,
 * merged into one flat list so none of them breaks the others.
 */

import {
  SECTION_KEYS,
  type CitingDecision,
  type DecisionLink,
  type DecisionSections,
  type SectionKey,
} from "@/api/decisions";
import type { TextMatch } from "@/lib/text-search";

/**
 * Convert Unicode code-point offsets (how the server counts) into UTF-16
 * offsets (how JavaScript strings count). They differ only after a
 * character outside the Basic Multilingual Plane (rare in decisions:
 * mathematical letters, emoji in an OCR layer).
 */
export function codePointToUtf16(text: string): (offset: number) => number {
  if (!/[\uD800-\uDBFF][\uDC00-\uDFFF]/.test(text)) {
    return (offset) => Math.min(offset, text.length);
  }
  const offsets: number[] = [];
  let utf16 = 0;
  for (const char of text) {
    offsets.push(utf16);
    utf16 += char.length;
  }
  offsets.push(utf16);
  return (offset) => offsets[Math.min(offset, offsets.length - 1)];
}

/**
 * The text of the citation in a citing decision's first passage, to find
 * it once the decision opens.
 */
export function citedText(item: Pick<CitingDecision, "passages">): string {
  const passage = item.passages[0];
  const span = passage?.highlights[0];
  if (!passage || !span) return "";
  const toUtf16 = codePointToUtf16(passage.text);
  return passage.text.slice(toUtf16(span[0]), toUtf16(span[1]));
}

/** A range of the text that links somewhere (UTF-16 offsets). */
export interface TextLink<T> {
  start: number;
  end: number;
  target: T;
}

/** A point of the text where an anchor (a section start) is placed. */
export interface TextAnchor<K> {
  offset: number;
  key: K;
}

export interface TextPiece<T, K> {
  start: number;
  end: number;
  value: string;
  /** Index of the find-in-text match the piece belongs to, if any. */
  match: number | null;
  /** Index (in `links`) of the link the piece belongs to, if any. */
  link: number | null;
  /** Anchors placed right before the piece. */
  anchors: K[];
  target: T | null;
}

/**
 * Split `text` at every match, link and anchor boundary. Matches and links
 * may overlap (a search for "143 IV" inside "ATF 143 IV 339"): a piece then
 * belongs to both. Links must not overlap each other.
 */
export function textPieces<T, K>(
  text: string,
  matches: TextMatch[],
  links: TextLink<T>[],
  anchors: TextAnchor<K>[] = [],
): TextPiece<T, K>[] {
  const cuts = new Set<number>([0, text.length]);
  for (const range of [...matches, ...links]) {
    cuts.add(range.start);
    cuts.add(range.end);
  }
  for (const anchor of anchors) cuts.add(anchor.offset);
  const points = [...cuts]
    .filter((point) => point >= 0 && point <= text.length)
    .sort((a, b) => a - b);

  const pieces: TextPiece<T, K>[] = [];
  let matchIndex = 0;
  let linkIndex = 0;
  let anchorIndex = 0;
  const sortedAnchors = [...anchors].sort((a, b) => a.offset - b.offset);
  for (let i = 0; i < points.length - 1; i += 1) {
    const start = points[i];
    const end = points[i + 1];
    while (matchIndex < matches.length && matches[matchIndex].end <= start) {
      matchIndex += 1;
    }
    while (linkIndex < links.length && links[linkIndex].end <= start) {
      linkIndex += 1;
    }
    const placed: K[] = [];
    while (
      anchorIndex < sortedAnchors.length &&
      sortedAnchors[anchorIndex].offset <= start
    ) {
      placed.push(sortedAnchors[anchorIndex].key);
      anchorIndex += 1;
    }
    const match =
      matchIndex < matches.length && matches[matchIndex].start <= start
        ? matchIndex
        : null;
    const link =
      linkIndex < links.length && links[linkIndex].start <= start
        ? linkIndex
        : null;
    pieces.push({
      start,
      end,
      value: text.slice(start, end),
      match,
      link,
      anchors: placed,
      target: link === null ? null : links[link].target,
    });
  }
  // Anchors at the very end of the text (an empty last part).
  const rest = sortedAnchors.slice(anchorIndex).map((anchor) => anchor.key);
  if (rest.length) {
    pieces.push({
      start: text.length,
      end: text.length,
      value: "",
      match: null,
      link: null,
      anchors: rest,
      target: null,
    });
  }
  return pieces;
}

/** Consecutive pieces grouped by the link they belong to (or none). */
export function groupByLink<T, K>(
  pieces: TextPiece<T, K>[],
): { link: number | null; target: T | null; pieces: TextPiece<T, K>[] }[] {
  const groups: {
    link: number | null;
    target: T | null;
    pieces: TextPiece<T, K>[];
  }[] = [];
  for (const piece of pieces) {
    const last = groups[groups.length - 1];
    if (last && last.link === piece.link) {
      last.pieces.push(piece);
    } else {
      groups.push({ link: piece.link, target: piece.target, pieces: [piece] });
    }
  }
  return groups;
}

/** The links and section anchors of a decision's text, in UTF-16 offsets. */
export function textMarkers(
  text: string,
  links: DecisionLink[],
  sections: DecisionSections | null,
): {
  links: TextLink<DecisionLink>[];
  anchors: TextAnchor<SectionKey>[];
} {
  const toUtf16 = codePointToUtf16(text);
  return {
    links: links
      .map((link) => ({
        start: toUtf16(link.start),
        end: toUtf16(link.end),
        target: link,
      }))
      .filter((link) => link.end > link.start),
    anchors: SECTION_KEYS.flatMap((key) => {
      const span = sections?.[key];
      return span ? [{ offset: toUtf16(span[0]), key }] : [];
    }),
  };
}
