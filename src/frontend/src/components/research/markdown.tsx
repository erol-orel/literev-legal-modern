import { Fragment, useMemo, type ReactNode } from "react";

import { CitationChip } from "@/components/research/citation-chip";
import { useMemoCitations } from "@/hooks/use-memo-citations";
import { parseMarkdown, type BlockNode, type InlineNode } from "@/lib/markdown";
import { citationIsRedundant, type CitationTarget } from "@/lib/research-memo";
import { cn } from "@/lib/utils";

/*
 * Renders the memo's Markdown fields as React elements. Nothing is injected
 * as HTML: the parser (lib/markdown) only yields a fixed set of node types,
 * links are restricted to safe protocols, and `[L1]` / `[S1]` markers become
 * interactive citation chips. Inside a memo the text is first put in a
 * lawyer's words (court names for source keys, « question 3 » for `I3`).
 */

/** What the inline renderer needs: the citations, and the text so far. */
interface InlineState {
  index: ReadonlyMap<string, CitationTarget>;
  /** Plain text of the paragraph before the current node. */
  before: string;
}

function renderInline(nodes: InlineNode[], state: InlineState): ReactNode[] {
  return nodes.map((node, index) => {
    switch (node.type) {
      case "text":
        state.before += node.value;
        return <Fragment key={index}>{node.value}</Fragment>;
      case "break":
        state.before += "\n";
        return <br key={index} />;
      case "strong":
        return (
          <strong key={index} className="font-semibold text-foreground">
            {renderInline(node.children, state)}
          </strong>
        );
      case "em":
        return <em key={index}>{renderInline(node.children, state)}</em>;
      case "del":
        return <del key={index}>{renderInline(node.children, state)}</del>;
      case "code":
        state.before += node.value;
        return (
          <code
            key={index}
            className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]"
          >
            {node.value}
          </code>
        );
      case "link": {
        const external =
          !node.href.startsWith("/") && !node.href.startsWith("#");
        return (
          <a
            key={index}
            href={node.href}
            {...(external
              ? { target: "_blank", rel: "noopener noreferrer" }
              : {})}
            className="text-primary-text underline underline-offset-2 hover:no-underline"
          >
            {renderInline(node.children, state)}
          </a>
        );
      }
      case "citation":
        return (
          <Fragment key={index}>
            {node.ids.map((id, idIndex) => {
              const target = state.index.get(id);
              // The sentence already names it (« ATF 142 IV 245 [S3] »):
              // a small icon, not the reference a second time.
              const compact = target
                ? citationIsRedundant(target, state.before)
                : false;
              return (
                <CitationChip
                  key={`${id}-${idIndex}`}
                  id={id}
                  compact={compact}
                />
              );
            })}
          </Fragment>
        );
    }
  });
}

const HEADING_CLASSES: Record<number, string> = {
  1: "text-base font-semibold",
  2: "text-base font-semibold",
  3: "text-sm font-semibold",
};

function renderBlocks(
  blocks: BlockNode[],
  index: ReadonlyMap<string, CitationTarget>,
  tight = false,
): ReactNode[] {
  const inline = (nodes: InlineNode[]) =>
    renderInline(nodes, { index, before: "" });
  return blocks.map((block, position) => {
    switch (block.type) {
      case "paragraph":
        // A tight list item's single paragraph renders without a wrapper so
        // the bullet and text sit on one line.
        return tight ? (
          <Fragment key={position}>{inline(block.children)}</Fragment>
        ) : (
          <p key={position}>{inline(block.children)}</p>
        );
      case "heading":
        return (
          <p
            key={position}
            className={cn(
              "text-foreground",
              HEADING_CLASSES[block.level] ?? "text-sm font-semibold",
            )}
          >
            {inline(block.children)}
          </p>
        );
      case "list": {
        const items = block.items.map((item, itemIndex) => {
          const single = item.length === 1 && item[0].type === "paragraph";
          return (
            <li key={itemIndex} className="pl-1">
              {single ? (
                renderBlocks(item, index, true)
              ) : (
                <div className="space-y-2">{renderBlocks(item, index)}</div>
              )}
            </li>
          );
        });
        return block.ordered ? (
          <ol
            key={position}
            start={block.start}
            className="list-decimal space-y-1 pl-5 marker:text-muted-foreground"
          >
            {items}
          </ol>
        ) : (
          <ul
            key={position}
            className="list-disc space-y-1 pl-5 marker:text-muted-foreground"
          >
            {items}
          </ul>
        );
      }
      case "blockquote":
        return (
          <blockquote
            key={position}
            className="space-y-2 border-l-2 border-primary/40 pl-3 italic text-muted-foreground"
          >
            {renderBlocks(block.children, index)}
          </blockquote>
        );
      case "code":
        return (
          <pre
            key={position}
            className="overflow-x-auto rounded-md bg-muted p-3 font-mono text-xs"
          >
            {block.value}
          </pre>
        );
      case "rule":
        return <hr key={position} className="border-border" />;
      case "table":
        return (
          <div key={position} className="overflow-x-auto rounded-md border">
            <table className="w-full border-collapse text-sm">
              <thead className="bg-muted/50">
                <tr>
                  {block.header.map((cell, cellIndex) => (
                    <th
                      key={cellIndex}
                      scope="col"
                      style={{ textAlign: block.align[cellIndex] ?? undefined }}
                      className="border-b px-3 py-2 text-left font-semibold"
                    >
                      {inline(cell)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {block.rows.map((row, rowIndex) => (
                  <tr key={rowIndex} className="border-b last:border-0">
                    {row.map((cell, cellIndex) => (
                      <td
                        key={cellIndex}
                        style={{
                          textAlign: block.align[cellIndex] ?? undefined,
                        }}
                        className="px-3 py-2 align-top"
                      >
                        {inline(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
    }
  });
}

/**
 * Markdown text from the memo. `inline` renders a single paragraph's content
 * without a block wrapper (for list items and table cells).
 */
export function Markdown({
  source,
  inline = false,
  className,
}: {
  source: string;
  inline?: boolean;
  className?: string;
}) {
  const { index, clean } = useMemoCitations();
  const blocks = useMemo(() => parseMarkdown(clean(source)), [source, clean]);
  if (blocks.length === 0) return null;

  if (inline && blocks.length === 1 && blocks[0].type === "paragraph") {
    return (
      <span className={className}>
        {renderInline(blocks[0].children, { index, before: "" })}
      </span>
    );
  }

  return (
    <div className={cn("space-y-3 leading-relaxed", className)}>
      {renderBlocks(blocks, index)}
    </div>
  );
}
