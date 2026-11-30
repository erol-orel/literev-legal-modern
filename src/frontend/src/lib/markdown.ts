/*
 * A small Markdown parser for the research memo's text fields.
 *
 * It turns the subset an LLM writes in a legal memo — paragraphs, headings,
 * bullet and numbered lists (nested), block quotes, tables, emphasis, code,
 * links — plus the memo's `[L1]` / `[S1]` citation markers into a tiny syntax
 * tree. The tree is rendered as React elements (`components/research/markdown`)
 * and never as an HTML string, so model output cannot inject markup: raw HTML
 * is shown as text and only http(s), mailto and same-site links survive.
 */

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

const CITATION_MARKER = /^\[\s*([LS]\d+(?:\s*[,;]\s*[LS]\d+)*)\s*\](?!\()/;
const LIST_ITEM = /^( *)([-*+]|\d{1,9}[.)])(?: +(.*)|$)/;
const HEADING = /^ {0,3}(#{1,6})(?: +(.*?))?(?: +#+)? *$/;
const RULE = /^ {0,3}([-*_])(?: *\1){2,} *$/;
const FENCE = /^ {0,3}(`{3,}|~{3,})/;
const BLOCKQUOTE = /^ {0,3}> ?/;
const TABLE_DIVIDER = /^ *\|? *:?-+:? *(?:\| *:?-+:? *)*\|? *$/;
const ESCAPABLE = /[\\`*_{}[\]()#+\-.!|>~]/;

function isBlank(line: string): boolean {
  return line.trim() === "";
}

function indentOf(line: string): number {
  return line.length - line.trimStart().length;
}

function startsBlock(line: string): boolean {
  return (
    HEADING.test(line) ||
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
    HEADING.test(line) ||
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

/** Parse a Markdown document into block nodes. */
export function parseMarkdown(source: string): BlockNode[] {
  const lines = (source ?? "")
    .replace(/\r\n?/g, "\n")
    .replace(/\t/g, "    ")
    .split("\n");
  return parseBlocks(lines);
}

function parseBlocks(lines: string[]): BlockNode[] {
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

    const heading = HEADING.exec(line);
    if (heading) {
      blocks.push({
        type: "heading",
        level: heading[1].length,
        children: parseInline(heading[2] ?? ""),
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
      blocks.push({ type: "blockquote", children: parseBlocks(body) });
      continue;
    }

    if (
      line.includes("|") &&
      i + 1 < lines.length &&
      TABLE_DIVIDER.test(lines[i + 1]) &&
      lines[i + 1].includes("-")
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

    const item = LIST_ITEM.exec(line);
    if (item) {
      const parsed = parseList(lines, i);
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
          items.push(parseBlocks(body));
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

    items.push(parseBlocks(body));
  }

  return { node: { type: "list", ordered, start, items }, next: i };
}

/** Only links a lawyer can safely follow: http(s), mailto and same-site paths. */
export function safeHref(raw: string): string | null {
  const href = raw.trim();
  if (/^(https?:|mailto:)/i.test(href)) return href;
  if (href.startsWith("/") && !href.startsWith("//")) return href;
  if (href.startsWith("#")) return href;
  return null;
}

function isWordChar(char: string | undefined): boolean {
  return char !== undefined && /[\p{L}\p{N}]/u.test(char);
}

function isSpace(char: string | undefined): boolean {
  return char === undefined || /\s/.test(char);
}

/**
 * Find the closing delimiter for emphasis opened at `from`. A closer must not
 * follow whitespace; `_` closers must not be followed by a letter or digit so
 * identifiers such as `6B_1234/2020` never turn italic.
 */
function findCloser(text: string, delimiter: string, from: number): number {
  let index = from;
  while (index < text.length) {
    const found = text.indexOf(delimiter, index);
    if (found === -1) return -1;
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
    const before = text[found - 1];
    const after = text[found + delimiter.length];
    const validBefore = found > from && !isSpace(before);
    const validAfter = delimiter[0] !== "_" || !isWordChar(after);
    if (validBefore && validAfter) return found;
    index = found + 1;
  }
  return -1;
}

/** Index of the `)` closing the `(` at `open`, allowing balanced parentheses. */
function findParenEnd(text: string, open: number): number {
  let depth = 0;
  for (let i = open; i < text.length; i += 1) {
    const char = text[i];
    if (char === "\\") {
      i += 1;
    } else if (char === "(") {
      depth += 1;
    } else if (char === ")") {
      depth -= 1;
      if (depth === 0) return i;
    }
  }
  return -1;
}

function findLinkEnd(text: string, open: number): number {
  let depth = 0;
  for (let i = open; i < text.length; i += 1) {
    const char = text[i];
    if (char === "\\") {
      i += 1;
    } else if (char === "[") {
      depth += 1;
    } else if (char === "]") {
      depth -= 1;
      if (depth === 0) return i;
    }
  }
  return -1;
}

/** Parse inline Markdown (one paragraph's text) into inline nodes. */
export function parseInline(text: string): InlineNode[] {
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

  let i = 0;
  while (i < text.length) {
    const char = text[i];
    const rest = text.slice(i);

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
      const run = /^`+/.exec(rest)?.[0] ?? "`";
      const close = text.indexOf(run, i + run.length);
      if (close !== -1) {
        push({ type: "code", value: text.slice(i + run.length, close).trim() });
        i = close + run.length;
        continue;
      }
      buffer += run;
      i += run.length;
      continue;
    }

    if (char === "[") {
      const citation = CITATION_MARKER.exec(rest);
      if (citation) {
        push({
          type: "citation",
          ids: citation[1].split(/\s*[,;]\s*/).map((id) => id.trim()),
        });
        i += citation[0].length;
        continue;
      }
      const end = findLinkEnd(text, i);
      if (end !== -1 && text[end + 1] === "(") {
        const close = findParenEnd(text, end + 1);
        if (close !== -1) {
          const target =
            text
              .slice(end + 2, close)
              .trim()
              .split(/\s+/)[0] ?? "";
          const label = parseInline(text.slice(i + 1, end));
          const href = safeHref(target.replace(/^<|>$/g, ""));
          if (href) {
            push({ type: "link", href, children: label });
          } else {
            flush();
            nodes.push(...label);
          }
          i = close + 1;
          continue;
        }
      }
    }

    if (rest.startsWith("***") && !isSpace(text[i + 3])) {
      const close = findCloser(text, "***", i + 3);
      if (close !== -1) {
        push({
          type: "strong",
          children: [
            { type: "em", children: parseInline(text.slice(i + 3, close)) },
          ],
        });
        i = close + 3;
        continue;
      }
    }

    if (
      rest.startsWith("**") ||
      rest.startsWith("__") ||
      rest.startsWith("~~")
    ) {
      const delimiter = rest.slice(0, 2);
      const opensWord = delimiter !== "__" || !isWordChar(text[i - 1]);
      if (opensWord && !isSpace(text[i + 2])) {
        const close = findCloser(text, delimiter, i + 2);
        if (close !== -1) {
          const children = parseInline(text.slice(i + 2, close));
          push({ type: delimiter === "~~" ? "del" : "strong", children });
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
        const close = findCloser(text, char, i + 1);
        if (close !== -1) {
          push({ type: "em", children: parseInline(text.slice(i + 1, close)) });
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

/** Resolve a citation id to the text used in plain-text exports. */
export type CitationResolver = (id: string) => string | null;

function inlineToText(nodes: InlineNode[], resolve: CitationResolver): string {
  return nodes
    .map((node) => {
      switch (node.type) {
        case "text":
        case "code":
          return node.value;
        case "break":
          return "\n";
        case "strong":
        case "em":
        case "del":
          return inlineToText(node.children, resolve);
        case "link": {
          const label = inlineToText(node.children, resolve);
          return label === node.href ? label : `${label} (${node.href})`;
        }
        case "citation":
          return `[${node.ids.map((id) => resolve(id) ?? id).join("; ")}]`;
      }
    })
    .join("");
}

function blocksToText(
  blocks: BlockNode[],
  resolve: CitationResolver,
  indent = "",
): string {
  return blocks
    .map((block) => {
      switch (block.type) {
        case "paragraph":
        case "heading":
          return (
            indent +
            inlineToText(block.children, resolve).replace(/\n/g, `\n${indent}`)
          );
        case "code":
          return block.value
            .split("\n")
            .map((line) => indent + line)
            .join("\n");
        case "rule":
          return `${indent}———`;
        case "blockquote":
          return blocksToText(block.children, resolve, `${indent}> `);
        case "table":
          return [block.header, ...block.rows]
            .map(
              (row) =>
                indent +
                row.map((cell) => inlineToText(cell, resolve)).join(" | "),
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
): string {
  return blocksToText(parseMarkdown(source), resolve).trim();
}
