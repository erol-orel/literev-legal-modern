/*
 * A small Markdown parser for the research memo's text fields.
 *
 * It turns the subset an LLM writes in a legal memo — paragraphs, headings,
 * bullet and numbered lists (nested), block quotes, tables, emphasis, code,
 * links — plus the memo's `[L1]` / `[S1]` citation markers into a tiny syntax
 * tree. The tree is rendered as React elements (`components/research/markdown`)
 * and never as an HTML string, so model output cannot inject markup: raw HTML
 * is shown as text and only http(s), mailto and same-site links survive.
 *
 * The input is untrusted, so the parser is bounded: nesting stops at a fixed
 * depth, scanning is linear (no regex backtracking, no rescans after a failed
 * search), and oversized input is shown as plain text.
 */

import { httpUrl, sameSiteHref } from "@/lib/safe-url";

export type InlineNode =
  | { type: "text"; value: string }
  | { type: "strong"; children: InlineNode[] }
  | { type: "em"; children: InlineNode[] }
  | { type: "del"; children: InlineNode[] }
  | { type: "code"; value: string }
  | { type: "link"; href: string; children: InlineNode[] }
  | { type: "citation"; ids: string[] }
  | { type: "break" };

export type TableAlign = "left" | "center" | "right" | null;

export type BlockNode =
  | { type: "paragraph"; children: InlineNode[] }
  | { type: "heading"; level: number; children: InlineNode[] }
  | { type: "list"; ordered: boolean; start: number; items: BlockNode[][] }
  | { type: "blockquote"; children: BlockNode[] }
  | { type: "code"; value: string }
  | { type: "rule" }
  | {
      type: "table";
      align: TableAlign[];
      header: InlineNode[][];
      rows: InlineNode[][][];
    };

/** Longer input is shown as plain paragraphs, without Markdown parsing. */
export const MAX_MARKDOWN_LENGTH = 20_000;
/** Deepest nesting of quotes and lists; deeper content stays plain text. */
const MAX_BLOCK_DEPTH = 6;
/** Deepest nesting of emphasis and link labels. */
const MAX_INLINE_DEPTH = 6;

// Sticky (`y`) so it is tested at one position without slicing the text.
const CITATION_MARKER = /\[\s*([LS]\d+(?:\s*[,;]\s*[LS]\d+)*)\s*\](?!\()/y;
const CITATION_MARKERS = /\[\s*([LS]\d+(?:\s*[,;]\s*[LS]\d+)*)\s*\](?!\()/g;
const LIST_ITEM = /^( *)([-*+]|\d{1,9}[.)])(?: +(.*)|$)/;
const RULE = /^ {0,3}([-*_])(?: *\1){2,} *$/;
const FENCE = /^ {0,3}(`{3,}|~{3,})/;
const BLOCKQUOTE = /^ {0,3}> ?/;
const ESCAPABLE = /[\\`*_{}[\]()#+\-.!|>~]/;

function isBlank(line: string): boolean {
  return line.trim() === "";
}

function indentOf(line: string): number {
  return line.length - line.trimStart().length;
}

/** `## Title ##` → level 2, "Title"; null when the line is not a heading. */
function parseHeading(line: string): { level: number; text: string } | null {
  let i = 0;
  while (i < 3 && line[i] === " ") i += 1;
  let level = 0;
  while (line[i + level] === "#") level += 1;
  if (level < 1 || level > 6) return null;
  const after = line[i + level];
  if (after !== undefined && after !== " ") return null;
  let text = line.slice(i + level).trim();
  // Optional closing sequence: " ##".
  let end = text.length;
  while (end > 0 && text[end - 1] === "#") end -= 1;
  if (end === 0 || text[end - 1] === " ") text = text.slice(0, end).trim();
  return { level, text };
}

/** `| --- | :-: |` (linear check, no regex backtracking). */
function isTableDivider(line: string): boolean {
  let row = line.trim();
  if (!row.includes("-")) return false;
  if (row.startsWith("|")) row = row.slice(1);
  if (row.endsWith("|")) row = row.slice(0, -1);
  return row.split("|").every((cell) => /^:?-+:?$/.test(cell.trim()));
}

function startsBlock(line: string): boolean {
  return (
    parseHeading(line) !== null ||
    FENCE.test(line) ||
    BLOCKQUOTE.test(line) ||
    RULE.test(line) ||
    LIST_ITEM.test(line)
  );
}

/**
 * Whether `line` interrupts a running paragraph. As in CommonMark, a numbered
 * line only starts a list when it is numbered 1, so a sentence that happens
 * to begin with "2021. " stays in its paragraph.
 */
function interruptsParagraph(line: string): boolean {
  const item = LIST_ITEM.exec(line);
  if (item && item[3] !== undefined && item[3].trim() !== "") {
    return !/\d/.test(item[2]) || Number.parseInt(item[2], 10) === 1;
  }
  return (
    parseHeading(line) !== null ||
    FENCE.test(line) ||
    BLOCKQUOTE.test(line) ||
    RULE.test(line)
  );
}

function splitTableRow(line: string): string[] {
  let row = line.trim();
  if (row.startsWith("|")) row = row.slice(1);
  if (row.endsWith("|") && !row.endsWith("\\|")) row = row.slice(0, -1);
  const cells: string[] = [];
  let current = "";
  for (let i = 0; i < row.length; i += 1) {
    if (row[i] === "\\" && row[i + 1] === "|") {
      current += "|";
      i += 1;
    } else if (row[i] === "|") {
      cells.push(current.trim());
      current = "";
    } else {
      current += row[i];
    }
  }
  cells.push(current.trim());
  return cells;
}

function tableAlign(cell: string): TableAlign {
  const left = cell.startsWith(":");
  const right = cell.endsWith(":");
  if (left && right) return "center";
  if (right) return "right";
  if (left) return "left";
  return null;
}

/** Oversized or too deeply nested content: paragraphs of plain text. */
function plainParagraphs(text: string): BlockNode[] {
  return text
    .split(/\n\s*\n/)
    .map((paragraph) => paragraph.trim())
    .filter(Boolean)
    .map((paragraph) => ({
      type: "paragraph" as const,
      children: [{ type: "text" as const, value: paragraph }],
    }));
}

/** Parse a Markdown document into block nodes. */
export function parseMarkdown(source: string): BlockNode[] {
  const text = (source ?? "").replace(/\r\n?/g, "\n");
  if (text.length > MAX_MARKDOWN_LENGTH) return plainParagraphs(text);
  return parseBlocks(text.replace(/\t/g, "    ").split("\n"), 0);
}

function parseBlocks(lines: string[], depth: number): BlockNode[] {
  if (depth > MAX_BLOCK_DEPTH) return plainParagraphs(lines.join("\n"));
  const blocks: BlockNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (isBlank(line)) {
      i += 1;
      continue;
    }

    const fence = FENCE.exec(line);
    if (fence) {
      const marker = fence[1];
      const body: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trimStart().startsWith(marker)) {
        body.push(lines[i]);
        i += 1;
      }
      i += 1; // closing fence (or end of input)
      blocks.push({ type: "code", value: body.join("\n") });
      continue;
    }

    const heading = parseHeading(line);
    if (heading) {
      blocks.push({
        type: "heading",
        level: heading.level,
        children: parseInline(heading.text),
      });
      i += 1;
      continue;
    }

    if (RULE.test(line)) {
      blocks.push({ type: "rule" });
      i += 1;
      continue;
    }

    if (BLOCKQUOTE.test(line)) {
      const body: string[] = [];
      while (i < lines.length && BLOCKQUOTE.test(lines[i])) {
        body.push(lines[i].replace(BLOCKQUOTE, ""));
        i += 1;
      }
      blocks.push({
        type: "blockquote",
        children: parseBlocks(body, depth + 1),
      });
      continue;
    }

    if (
      line.includes("|") &&
      i + 1 < lines.length &&
      isTableDivider(lines[i + 1])
    ) {
      const header = splitTableRow(line);
      const align = splitTableRow(lines[i + 1]).map(tableAlign);
      const rows: InlineNode[][][] = [];
      i += 2;
      while (i < lines.length && !isBlank(lines[i]) && lines[i].includes("|")) {
        const cells = splitTableRow(lines[i]);
        rows.push(header.map((_, index) => parseInline(cells[index] ?? "")));
        i += 1;
      }
      blocks.push({
        type: "table",
        align: header.map((_, index) => align[index] ?? null),
        header: header.map((cell) => parseInline(cell)),
        rows,
      });
      continue;
    }

    if (LIST_ITEM.test(line)) {
      const parsed = parseList(lines, i, depth);
      blocks.push(parsed.node);
      i = parsed.next;
      continue;
    }

    // Paragraph: consecutive lines until a blank line or another block.
    const body: string[] = [line.trim()];
    i += 1;
    while (
      i < lines.length &&
      !isBlank(lines[i]) &&
      !interruptsParagraph(lines[i])
    ) {
      body.push(lines[i].trim());
      i += 1;
    }
    blocks.push({ type: "paragraph", children: parseInline(body.join("\n")) });
  }

  return blocks;
}

function parseList(
  lines: string[],
  startIndex: number,
  depth: number,
): { node: BlockNode; next: number } {
  const first = LIST_ITEM.exec(lines[startIndex]) as RegExpExecArray;
  const indent = first[1].length;
  const ordered = /\d/.test(first[2]);
  const start = ordered ? Number.parseInt(first[2], 10) : 1;
  const items: BlockNode[][] = [];
  let i = startIndex;

  while (i < lines.length) {
    const match = LIST_ITEM.exec(lines[i]);
    if (
      !match ||
      match[1].length !== indent ||
      /\d/.test(match[2]) !== ordered
    ) {
      break;
    }
    const contentIndent = indent + match[2].length + 1;
    const body: string[] = [match[3] ?? ""];
    i += 1;

    while (i < lines.length) {
      const line = lines[i];
      if (isBlank(line)) {
        // After a blank line the item goes on only if the next content is
        // indented under it; a sibling item continues the list; anything
        // else ends the list.
        let next = i + 1;
        while (next < lines.length && isBlank(lines[next])) next += 1;
        if (next < lines.length && indentOf(lines[next]) >= contentIndent) {
          body.push("");
          i = next;
          continue;
        }
        const sibling =
          next < lines.length ? LIST_ITEM.exec(lines[next]) : null;
        const continuesList =
          sibling !== null &&
          sibling[1].length === indent &&
          /\d/.test(sibling[2]) === ordered;
        i = next;
        if (!continuesList) {
          items.push(parseBlocks(body, depth + 1));
          return { node: { type: "list", ordered, start, items }, next: i };
        }
        break;
      }

      const nested = LIST_ITEM.exec(line);
      if (nested && nested[1].length <= indent) break;
      if (!nested && indentOf(line) <= indent && startsBlock(line)) break;

      if (indentOf(line) > indent) {
        body.push(line.slice(Math.min(contentIndent, indentOf(line))));
      } else {
        // Lazy continuation of the item's paragraph.
        body.push(line.trim());
      }
      i += 1;
    }

    items.push(parseBlocks(body, depth + 1));
  }

  return { node: { type: "list", ordered, start, items }, next: i };
}

/**
 * Only links a lawyer can safely follow: absolute http(s) URLs, mailto, and
 * paths that stay on this site (no `//host`, no `/\host`).
 */
export function safeHref(raw: string): string | null {
  const href = raw.trim();
  if (/^https?:/i.test(href)) return httpUrl(href) || null;
  if (/^mailto:[^\s\\<>"]+$/i.test(href)) return href;
  return sameSiteHref(href);
}

function isWordChar(char: string | undefined): boolean {
  return char !== undefined && /[\p{L}\p{N}]/u.test(char);
}

function isSpace(char: string | undefined): boolean {
  return char === undefined || /\s/.test(char);
}

/**
 * For every opening character at index i, the index of its balanced closing
 * character (or -1), honouring backslash escapes. One linear pass.
 */
function matchPairs(text: string, open: string, close: string): Int32Array {
  const match = new Int32Array(text.length).fill(-1);
  const stack: number[] = [];
  for (let i = 0; i < text.length; i += 1) {
    const char = text[i];
    if (char === "\\") {
      i += 1;
    } else if (char === open) {
      stack.push(i);
    } else if (char === close && stack.length > 0) {
      match[stack.pop() as number] = i;
    }
  }
  return match;
}

/** Inline parsing state for one text: lazily built indexes and failed searches. */
class InlineScanner {
  private brackets: Int32Array | null = null;
  private parens: Int32Array | null = null;
  // Searches that failed from a position fail from any later position too.
  private readonly failedCloser = new Map<string, number>();
  private readonly failedCode = new Map<number, number>();

  constructor(readonly text: string) {}

  linkEnd(open: number): number {
    this.brackets ??= matchPairs(this.text, "[", "]");
    return this.brackets[open];
  }

  parenEnd(open: number): number {
    this.parens ??= matchPairs(this.text, "(", ")");
    return this.parens[open];
  }

  codeEnd(run: number, from: number): number {
    const failed = this.failedCode.get(run);
    if (failed !== undefined && from >= failed) return -1;
    const marker = "`".repeat(run);
    let index = this.text.indexOf(marker, from);
    // A longer run of backticks does not close a shorter one.
    while (index !== -1 && this.text[index + run] === "`") {
      let end = index + run;
      while (this.text[end] === "`") end += 1;
      index = this.text.indexOf(marker, end);
    }
    if (index === -1) this.failedCode.set(run, Math.min(failed ?? from, from));
    return index;
  }

  /**
   * The closing delimiter for emphasis opened just before `from`. A closer
   * must not follow whitespace; `_` closers must not be followed by a letter
   * or digit so identifiers such as `6B_1234/2020` never turn italic.
   */
  closer(delimiter: string, from: number): number {
    const failed = this.failedCloser.get(delimiter);
    if (failed !== undefined && from >= failed) return -1;
    const text = this.text;
    let index = from;
    while (index < text.length) {
      const found = text.indexOf(delimiter, index);
      if (found === -1) break;
      if (text[found - 1] === "\\") {
        index = found + 1;
        continue;
      }
      // `*` must not match half of a `**` pair.
      if (
        delimiter.length === 1 &&
        (text[found + 1] === delimiter || text[found - 1] === delimiter)
      ) {
        index = found + 2;
        continue;
      }
      const validBefore = found > from && !isSpace(text[found - 1]);
      const validAfter =
        delimiter[0] !== "_" || !isWordChar(text[found + delimiter.length]);
      if (validBefore && validAfter) return found;
      index = found + 1;
    }
    this.failedCloser.set(delimiter, Math.min(failed ?? from, from));
    return -1;
  }
}

/** Parse inline Markdown (one paragraph's text) into inline nodes. */
export function parseInline(text: string, depth = 0): InlineNode[] {
  if (depth > MAX_INLINE_DEPTH)
    return text ? [{ type: "text", value: text }] : [];
  const scanner = new InlineScanner(text);
  const nodes: InlineNode[] = [];
  let buffer = "";

  const flush = () => {
    if (buffer) {
      const last = nodes[nodes.length - 1];
      if (last?.type === "text") {
        last.value += buffer;
      } else {
        nodes.push({ type: "text", value: buffer });
      }
      buffer = "";
    }
  };
  const push = (node: InlineNode) => {
    flush();
    nodes.push(node);
  };
  const inner = (from: number, to: number) =>
    parseInline(text.slice(from, to), depth + 1);

  let i = 0;
  while (i < text.length) {
    const char = text[i];

    if (char === "\\" && i + 1 < text.length && ESCAPABLE.test(text[i + 1])) {
      buffer += text[i + 1];
      i += 2;
      continue;
    }

    if (char === "\n") {
      push({ type: "break" });
      i += 1;
      continue;
    }

    if (char === "`") {
      let run = 1;
      while (text[i + run] === "`") run += 1;
      const close = scanner.codeEnd(run, i + run);
      if (close !== -1) {
        push({ type: "code", value: text.slice(i + run, close).trim() });
        i = close + run;
        continue;
      }
      buffer += text.slice(i, i + run);
      i += run;
      continue;
    }

    if (char === "[") {
      CITATION_MARKER.lastIndex = i;
      const citation = CITATION_MARKER.exec(text);
      if (citation) {
        push({
          type: "citation",
          ids: citation[1].split(/\s*[,;]\s*/).map((id) => id.trim()),
        });
        i += citation[0].length;
        continue;
      }
      const end = scanner.linkEnd(i);
      if (end !== -1 && text[end + 1] === "(") {
        const close = scanner.parenEnd(end + 1);
        if (close !== -1) {
          const target =
            text
              .slice(end + 2, close)
              .trim()
              .split(/\s+/)[0] ?? "";
          const href = safeHref(target.replace(/^<|>$/g, ""));
          if (href) {
            push({ type: "link", href, children: inner(i + 1, end) });
            i = close + 1;
            continue;
          }
          // Not a link anyone can follow (« [montant à chiffrer](art. 429
          // CPP) »): the text stays as written, brackets included.
        }
      }
    }

    if (text.startsWith("***", i) && !isSpace(text[i + 3])) {
      const close = scanner.closer("***", i + 3);
      if (close !== -1) {
        push({
          type: "strong",
          children: [{ type: "em", children: inner(i + 3, close) }],
        });
        i = close + 3;
        continue;
      }
    }

    if (
      text.startsWith("**", i) ||
      text.startsWith("__", i) ||
      text.startsWith("~~", i)
    ) {
      const delimiter = text.slice(i, i + 2);
      const opensWord = delimiter !== "__" || !isWordChar(text[i - 1]);
      if (opensWord && !isSpace(text[i + 2])) {
        const close = scanner.closer(delimiter, i + 2);
        if (close !== -1) {
          push({
            type: delimiter === "~~" ? "del" : "strong",
            children: inner(i + 2, close),
          });
          i = close + 2;
          continue;
        }
      }
      buffer += delimiter;
      i += 2;
      continue;
    }

    if (char === "*" || char === "_") {
      const opensWord = char !== "_" || !isWordChar(text[i - 1]);
      if (opensWord && !isSpace(text[i + 1])) {
        const close = scanner.closer(char, i + 1);
        if (close !== -1) {
          push({ type: "em", children: inner(i + 1, close) });
          i = close + 1;
          continue;
        }
      }
    }

    buffer += char;
    i += 1;
  }

  flush();
  return nodes;
}

/**
 * Split citation markers out of a short text: the text without them, and the
 * cited ids in order (used where a marker cannot be a button, e.g. inside a
 * checkbox label).
 */
export function extractCitations(source: string): {
  text: string;
  ids: string[];
} {
  const ids: string[] = [];
  const text = source
    .replace(CITATION_MARKERS, (_match, group: string) => {
      ids.push(...group.split(/\s*[,;]\s*/).map((id) => id.trim()));
      return "";
    })
    .replace(/[ \t]+([.,;:!?])/g, "$1")
    .replace(/[ \t]{2,}/g, " ")
    .trim();
  return { text, ids: [...new Set(ids)] };
}

/** Resolve a citation id to the text used in plain-text exports. */
export type CitationResolver = (id: string) => string | null;

/**
 * Write a citation marker in plain text, knowing the text before it in the
 * same paragraph (to leave out a reference the sentence already spells).
 */
export type CitationFormatter = (ids: string[], before: string) => string;

function inlineToText(
  nodes: InlineNode[],
  resolve: CitationResolver,
  format?: CitationFormatter,
  prefix = "",
): string {
  let out = "";
  for (const node of nodes) {
    switch (node.type) {
      case "text":
      case "code":
        out += node.value;
        break;
      case "break":
        out += "\n";
        break;
      case "strong":
      case "em":
      case "del":
        out += inlineToText(node.children, resolve, format, prefix + out);
        break;
      case "link": {
        const label = inlineToText(
          node.children,
          resolve,
          format,
          prefix + out,
        );
        out += label === node.href ? label : `${label} (${node.href})`;
        break;
      }
      case "citation":
        out += format
          ? format(node.ids, prefix + out)
          : `[${node.ids.map((id) => resolve(id) ?? id).join("; ")}]`;
        break;
    }
  }
  return out;
}

function blocksToText(
  blocks: BlockNode[],
  resolve: CitationResolver,
  indent = "",
  format?: CitationFormatter,
): string {
  return blocks
    .map((block) => {
      switch (block.type) {
        case "paragraph":
        case "heading":
          return (
            indent +
            inlineToText(block.children, resolve, format).replace(
              /\n/g,
              `\n${indent}`,
            )
          );
        case "code":
          return block.value
            .split("\n")
            .map((line) => indent + line)
            .join("\n");
        case "rule":
          return `${indent}———`;
        case "blockquote":
          return blocksToText(block.children, resolve, `${indent}> `, format);
        case "table":
          return [block.header, ...block.rows]
            .map(
              (row) =>
                indent +
                row
                  .map((cell) => inlineToText(cell, resolve, format))
                  .join(" | "),
            )
            .join("\n");
        case "list":
          return block.items
            .map((item, index) => {
              const bullet = block.ordered ? `${block.start + index}. ` : "- ";
              const body = blocksToText(
                item,
                resolve,
                " ".repeat(bullet.length),
                format,
              );
              return indent + bullet + body.trimStart();
            })
            .join("\n");
      }
    })
    .join("\n\n");
}

/** Markdown → readable plain text; citation markers become `[label]`. */
export function markdownToText(
  source: string,
  resolve: CitationResolver = () => null,
  format?: CitationFormatter,
): string {
  return blocksToText(parseMarkdown(source), resolve, "", format).trim();
}
