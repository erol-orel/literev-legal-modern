/// <reference types="node" />

import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

// Vitest runs with `css: false` from src/frontend: read the sheet from disk.
const css = readFileSync(resolve(process.cwd(), "src/index.css"), "utf8");

type Tokens = Record<string, string>;

/** The custom properties declared in the first block opened by `opener`. */
function tokens(opener: string): Tokens {
  const start = css.indexOf(opener);
  expect(start, `${opener} block`).toBeGreaterThanOrEqual(0);
  const body = css.slice(start + opener.length, css.indexOf("}", start));
  const found: Tokens = {};
  for (const match of body.matchAll(/(--[\w-]+):\s*([^;]+);/g)) {
    found[match[1]] = match[2].trim();
  }
  return found;
}

/** WCAG relative luminance of an `H S% L%` token. */
function luminance(token: string): number {
  const [h, s, l] = token.replace(/%/g, "").split(/\s+/).map(Number);
  const sat = s / 100;
  const light = l / 100;
  const chroma = (1 - Math.abs(2 * light - 1)) * sat;
  const x = chroma * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = light - chroma / 2;
  const sector = Math.floor(h / 60) % 6;
  const [r, g, b] = [
    [chroma, x, 0],
    [x, chroma, 0],
    [0, chroma, x],
    [0, x, chroma],
    [x, 0, chroma],
    [chroma, 0, x],
  ][sector].map((v) => v + m);
  const linear = (v: number) =>
    v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b);
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const BRAND_GOLD = "42 91% 61%"; // #F6C142, the legacy Bootstrap primary

const light = tokens(":root {");
const dark = { ...light, ...tokens(".dark {") };
const print = { ...light, ...tokens("@media print {\n  :root,\n  .dark {") };

describe("theme stylesheet", () => {
  it.each([
    ["light", light],
    ["dark", dark],
    ["print", print],
  ])("keeps the gold brand primary in the %s palette", (_name, palette) => {
    expect(palette["--primary"]).toBe(BRAND_GOLD);
  });

  it.each([
    ["light", light],
    ["dark", dark],
    ["print", print],
  ])(
    "keeps primary text and buttons readable in the %s palette",
    (_name, palette) => {
      // Text on gold buttons, and gold text on the page and on cards (AA).
      expect(
        contrast(palette["--primary-foreground"], palette["--primary"]),
      ).toBeGreaterThanOrEqual(4.5);
      expect(
        contrast(palette["--primary-text"], palette["--background"]),
      ).toBeGreaterThanOrEqual(4.5);
      expect(
        contrast(palette["--primary-text"], palette["--card"]),
      ).toBeGreaterThanOrEqual(4.5);
      // Focus rings are non-text indicators (3:1).
      expect(
        contrast(palette["--ring"], palette["--background"]),
      ).toBeGreaterThanOrEqual(3);
    },
  );

  it.each([
    ["light", light],
    ["dark", dark],
    ["print", print],
  ])(
    "keeps error, muted and navigation text readable in the %s palette",
    (_name, palette) => {
      // Red text (errors, "Sign out", a failed status) is AA on the page
      // and on cards; the red fill stays for buttons and borders.
      for (const surface of ["--background", "--card", "--popover"]) {
        expect(
          contrast(palette["--destructive-text"], palette[surface]),
        ).toBeGreaterThanOrEqual(4.5);
      }
      expect(
        contrast(palette["--muted-foreground"], palette["--background"]),
      ).toBeGreaterThanOrEqual(4.5);
      expect(
        contrast(palette["--muted-foreground"], palette["--muted"]),
      ).toBeGreaterThanOrEqual(4.5);
      // Sidebar labels and the active item.
      expect(
        contrast(palette["--sidebar-foreground"], palette["--sidebar"]),
      ).toBeGreaterThanOrEqual(4.5);
      expect(
        contrast(palette["--sidebar-muted"], palette["--sidebar"]),
      ).toBeGreaterThanOrEqual(4.5);
      expect(
        contrast(
          palette["--sidebar-accent-foreground"],
          palette["--sidebar-accent"],
        ),
      ).toBeGreaterThanOrEqual(4.5);
    },
  );

  it("needs no overrides of the legacy Bootstrap utilities", () => {
    // The React shell no longer loads Bootstrap, so nothing here has to win
    // over its `!important` utilities.
    expect(css).not.toMatch(/!important/);
  });

  it("styles the keyword marks the backend injects into excerpts", () => {
    expect(css).toMatch(/\.query-keywords-highlight\s*\{[^}]*background-color/);
  });
});
