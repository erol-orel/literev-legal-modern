import { describe, expect, it } from "vitest";

import {
  extractCitations,
  markdownToText,
  MAX_MARKDOWN_LENGTH,
  parseInline,
  parseMarkdown,
  safeHref,
} from "@/lib/markdown";

describe("parseInline", () => {
  it("parses emphasis, code and line breaks", () => {
    expect(parseInline("**gras** et *italique* et `code`\nsuite")).toEqual([
      { type: "strong", children: [{ type: "text", value: "gras" }] },
      { type: "text", value: " et " },
      { type: "em", children: [{ type: "text", value: "italique" }] },
      { type: "text", value: " et " },
      { type: "code", value: "code" },
      { type: "break" },
      { type: "text", value: "suite" },
    ]);
  });

  it("turns [L1] and [S1, S2] markers into citation nodes", () => {
    expect(
      parseInline("selon l'art. 429 CPP [L1] et la jurisprudence [S1, S2]."),
    ).toEqual([
      { type: "text", value: "selon l'art. 429 CPP " },
      { type: "citation", ids: ["L1"] },
      { type: "text", value: " et la jurisprudence " },
      { type: "citation", ids: ["S1", "S2"] },
      { type: "text", value: "." },
    ]);
    expect(parseInline("[S3; L2]")).toEqual([
      { type: "citation", ids: ["S3", "L2"] },
    ]);
  });

  it("never italicises docket numbers or snake_case", () => {
    const nodes = parseInline("arrêt 6B_1234/2020 et 1C_55/2019_bis");
    expect(nodes).toEqual([
      { type: "text", value: "arrêt 6B_1234/2020 et 1C_55/2019_bis" },
    ]);
  });

  it("keeps unmatched delimiters and arithmetic as text", () => {
    expect(parseInline("5 * 3 = 15 et **non fermé")).toEqual([
      { type: "text", value: "5 * 3 = 15 et **non fermé" },
    ]);
  });

  it("keeps safe links and writes any other as plain text", () => {
    expect(
      parseInline("[Fedlex](https://www.fedlex.admin.ch/x#art_429)"),
    ).toEqual([
      {
        type: "link",
        href: "https://www.fedlex.admin.ch/x#art_429",
        children: [{ type: "text", value: "Fedlex" }],
      },
    ]);
    expect(parseInline("[clic](javascript:alert(1))")).toEqual([
      { type: "text", value: "[clic](javascript:alert(1))" },
    ]);
  });

  it("keeps a placeholder followed by a parenthesis as written", () => {
    expect(
      parseInline("Réclamer [montant à chiffrer](art. 429 CPP) en sus."),
    ).toEqual([
      {
        type: "text",
        value: "Réclamer [montant à chiffrer](art. 429 CPP) en sus.",
      },
    ]);
  });

  it("renders raw HTML as text", () => {
    expect(parseInline('<img src=x onerror="alert(1)">')).toEqual([
      { type: "text", value: '<img src=x onerror="alert(1)">' },
    ]);
  });

  it("honours backslash escapes", () => {
    expect(parseInline("\\*pas d'italique\\*")).toEqual([
      { type: "text", value: "*pas d'italique*" },
    ]);
  });
});

describe("safeHref", () => {
  it("allows http(s), mailto, same-site paths and anchors only", () => {
    expect(safeHref("https://example.test")).toBe("https://example.test");
    expect(safeHref("mailto:a@b.ch")).toBe("mailto:a@b.ch");
    expect(safeHref("/decision/atf/147-IV-73/")).toBe(
      "/decision/atf/147-IV-73/",
    );
    expect(safeHref("#memo-issues")).toBe("#memo-issues");
    expect(safeHref("//evil.test")).toBeNull();
    expect(safeHref("/\\evil.example/phish")).toBeNull();
    expect(safeHref("/a\\b")).toBeNull();
    expect(safeHref(" JAVAscript:alert(1)")).toBeNull();
    expect(safeHref("https://ok.example/a\u0000b")).toBeNull();
    expect(safeHref("javascript:alert(1)")).toBeNull();
    expect(safeHref("data:text/html,x")).toBeNull();
  });
});

describe("parseMarkdown", () => {
  it("splits paragraphs on blank lines", () => {
    const blocks = parseMarkdown("Premier.\n\nSecond.");
    expect(blocks.map((block) => block.type)).toEqual([
      "paragraph",
      "paragraph",
    ]);
  });

  it("parses bullet and numbered lists, including nested ones", () => {
    const [list] = parseMarkdown("- a\n- b\n  1. b1\n  2. b2\n- c");
    expect(list.type).toBe("list");
    if (list.type !== "list") return;
    expect(list.ordered).toBe(false);
    expect(list.items).toHaveLength(3);
    const nested = list.items[1][1];
    expect(nested.type).toBe("list");
    if (nested.type === "list") {
      expect(nested.ordered).toBe(true);
      expect(nested.items).toHaveLength(2);
    }
  });

  it("starts a list right after a paragraph line, but not for '2021. …'", () => {
    expect(
      parseMarkdown("Conditions :\n1. une\n2. deux").map((b) => b.type),
    ).toEqual(["paragraph", "list"]);
    expect(
      parseMarkdown("Le recours est rejeté.\n2021. Une date").map(
        (b) => b.type,
      ),
    ).toEqual(["paragraph"]);
  });

  it("parses headings, quotes, rules and tables", () => {
    const blocks = parseMarkdown(
      "## Titre\n\n> citation\n\n---\n\n| Poste | Montant |\n|---|--:|\n| Tort moral | CHF 200 |",
    );
    expect(blocks.map((block) => block.type)).toEqual([
      "heading",
      "blockquote",
      "rule",
      "table",
    ]);
    const table = blocks[3];
    if (table.type === "table") {
      expect(table.align).toEqual([null, "right"]);
      expect(table.rows).toHaveLength(1);
    }
  });

  it("handles empty input", () => {
    expect(parseMarkdown("")).toEqual([]);
    expect(parseMarkdown("   \n\n ")).toEqual([]);
  });
});

describe("markdownToText", () => {
  it("strips syntax and resolves citations", () => {
    const text = markdownToText(
      "**Oui**, selon [L1].\n\n- premier [S1]\n- second",
      (id) => ({ L1: "Art. 429 CPP", S1: "6B_1234/2020" })[id] ?? null,
    );
    expect(text).toBe(
      "Oui, selon [Art. 429 CPP].\n\n- premier [6B_1234/2020]\n- second",
    );
  });
});

describe("hostile input", () => {
  it("renders a backslash link as text", () => {
    expect(parseInline("[this](/\\evil.example/phish)")).toEqual([
      { type: "text", value: "[this](/\\evil.example/phish)" },
    ]);
  });

  it.each([
    ["5,000 nested quotes", ">".repeat(5000) + " deep"],
    ["20,000 opening brackets", "[".repeat(20_000)],
    ["7,000 underscored words", "_a ".repeat(7000)],
    ["7,000 starred words", "*a ".repeat(7000)],
    ["unclosed code spans", "`` ` ".repeat(5000)],
    ["deep emphasis", "**a ".repeat(3000) + "b" + " a**".repeat(3000)],
    [
      "nested lists",
      Array.from({ length: 500 }, (_, i) => `${"  ".repeat(i)}- x`).join("\n"),
    ],
    ["a heading of spaces", "# " + " ".repeat(15_000) + "x"],
    ["a table divider of spaces", "a | b\n" + " ".repeat(15_000) + "x"],
  ])("parses %s quickly without overflowing the stack", (_name, source) => {
    const started = performance.now();
    expect(() => markdownToText(source)).not.toThrow();
    expect(performance.now() - started).toBeLessThan(1500);
  });

  it("shows oversized input as plain text", () => {
    const source = `**${"x".repeat(MAX_MARKDOWN_LENGTH)}**`;
    expect(parseMarkdown(source)).toEqual([
      { type: "paragraph", children: [{ type: "text", value: source }] },
    ]);
  });
});

describe("extractCitations", () => {
  it("splits markers from the text", () => {
    expect(extractCitations("Calculer la durée [S1] [L1; S2].")).toEqual({
      text: "Calculer la durée.",
      ids: ["S1", "L1", "S2"],
    });
  });
});
