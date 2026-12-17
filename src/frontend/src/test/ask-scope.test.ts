import { describe, expect, it } from "vitest";

import { parseScope, scopeParam } from "@/lib/ask-scope";

describe("ask scope", () => {
  it("round-trips a theme and a decision's neighbours", () => {
    expect(parseScope(scopeParam({ kind: "theme", clusterId: 4 }))).toEqual({
      kind: "theme",
      clusterId: 4,
    });
    expect(parseScope("near:12")).toEqual({ kind: "near", documentId: 12 });
  });

  it("ignores anything else", () => {
    for (const raw of [null, "", "theme:", "near:x", "other:3", "theme:3;x"]) {
      expect(parseScope(raw)).toBeNull();
    }
  });
});
