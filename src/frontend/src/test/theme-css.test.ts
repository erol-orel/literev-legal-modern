import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

// Vitest runs with `css: false` from src/frontend: read the sheet from disk.
const css = readFileSync(resolve(process.cwd(), "src/index.css"), "utf8");

describe("theme stylesheet", () => {
  it("keeps secondary surfaces light although the shell loads Bootstrap", () => {
    // generic.html loads Bootstrap before this sheet; its `.bg-secondary`
    // is `!important` dark teal, which made "Open decision" unreadable.
    expect(css).toMatch(
      /\.bg-secondary\s*\{\s*background-color:\s*hsl\(var\(--secondary\)\)\s*!important;\s*\}/,
    );
  });
});
