import { describe, expect, it } from "vitest";

import { articleNumber } from "@/api/statutes";

describe("articleNumber", () => {
  it("names an annex in the article's language", () => {
    expect(articleNumber("5 annexe I", "fr")).toBe("5 annexe I");
    expect(articleNumber("5 annexe I", "de")).toBe("5 Anhang I");
    expect(articleNumber("5 annexe I", "it")).toBe("5 allegato I");
    expect(articleNumber("429", "de")).toBe("429");
  });
});
