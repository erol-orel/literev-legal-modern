import { Fragment, useMemo, type ReactNode } from "react";

import { CitationChip } from "@/components/research/citation-chip";
import { parseMarkdown, type BlockNode, type InlineNode } from "@/lib/markdown";
import { cn } from "@/lib/utils";

/*
 * Renders the memo's Markdown fields as React elements. Nothing is injected
 * as HTML: the parser (lib/markdown) only yields a fixed set of node types,
 * links are restricted to safe protocols, and `[L1]` / `[S1]` markers become
 * interactive citation chips.
 */

function renderInline(nodes: InlineNode[]): ReactNode[] {
  return nodes.map((node, index) => {
    switch (node.type) {
      case "text":
        return <Fragment key={index}>{node.value}</Fragment>;
      case "break":
        return <br key={index} />;
      case "strong":
        return (
          <strong key={index} className="font-semibold text-foreground">
            {renderInline(node.children)}
          </strong>
        );
      case "em":
        return <em key={index}>{renderInline(node.children)}</em>;
      case "del":
        return <del key={index}>{renderInline(node.children)}</del>;
      case "code":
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
            {renderInline(node.children)}
          </a>
        );
      }
      case "citation":
        return (
          <Fragment key={index}>
            {node.ids.map((id, idIndex) => (
              <CitationChip key={`${id}-${idIndex}`} id={id} />
            ))}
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

function renderBlocks(blocks: BlockNode[], tight = false): ReactNode[] {
  return blocks.map((block, index) => {
    switch (block.type) {
      case "paragraph":
        // A tight list item's single paragraph renders without a wrapper so
        // the bullet and text sit on one line.
        return tight ? (
          <Fragment key={index}>{renderInline(block.children)}</Fragment>
        ) : (
          <p key={index}>{renderInline(block.children)}</p>
        );
      case "heading":
        return (
          <p
            key={index}
            className={cn(
              "text-foreground",
              HEADING_CLASSES[block.level] ?? "text-sm font-semibold",
            )}
          >
            {renderInline(block.children)}
          </p>
        );
      case "list": {
        const items = block.items.map((item, itemIndex) => {
          const single = item.length === 1 && item[0].type === "paragraph";
          return (
            <li key={itemIndex} className="pl-1">
              {single ? (
                renderBlocks(item, true)
              ) : (
                <div className="space-y-2">{renderBlocks(item)}</div>
              )}
            </li>
          );
        });
        return block.ordered ? (
          <ol
            key={index}
            start={block.start}
            className="list-decimal space-y-1 pl-5 marker:text-muted-foreground"
          >
            {items}
          </ol>
        ) : (
          <ul
            key={index}
            className="list-disc space-y-1 pl-5 marker:text-muted-foreground"
          >
            {items}
          </ul>
        );
      }
      case "blockquote":
        return (
          <blockquote
            key={index}
            className="space-y-2 border-l-2 border-primary/40 pl-3 italic text-muted-foreground"
          >
            {renderBlocks(block.children)}
          </blockquote>
        );
      case "code":
        return (
          <pre
            key={index}
            className="overflow-x-auto rounded-md bg-muted p-3 font-mono text-xs"
          >
            {block.value}
          </pre>
        );
      case "rule":
        return <hr key={index} className="border-border" />;
      case "table":
        return (
          <div key={index} className="overflow-x-auto rounded-md border">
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
                      {renderInline(cell)}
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
                        {renderInline(cell)}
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
  const blocks = useMemo(() => parseMarkdown(source), [source]);
  if (blocks.length === 0) return null;

  if (inline && blocks.length === 1 && blocks[0].type === "paragraph") {
    return (
      <span className={className}>{renderInline(blocks[0].children)}</span>
    );
  }

  return (
    <div className={cn("space-y-3 leading-relaxed", className)}>
      {renderBlocks(blocks)}
    </div>
  );
}
