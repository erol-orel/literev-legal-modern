import { describe, expect, it } from "vitest";

import {
  bestQuoteQuery,
  findMatches,
  foldText,
  segmentText,
} from "@/lib/text-search";

describe("text search", () => {
  const text =
    "La DÉTENTION provisoire.\nLa détention\n  injustifiée — « longue ».";

  it("ignores case and accents", () => {
    const matches = findMatches(foldText(text), "detention");
    expect(matches).toHaveLength(2);
    expect(text.slice(matches[0].start, matches[0].end)).toBe("DÉTENTION");
  });

  it("matches across line breaks and repeated spaces", () => {
    const [match] = findMatches(foldText(text), "détention injustifiée");
    expect(text.slice(match.start, match.end)).toBe("détention\n  injustifiée");
  });

  it("folds typographic apostrophes and dashes", () => {
    const decision = "Vu l\u2019arrêt — publié";
    expect(findMatches(foldText(decision), "l'arret - publie")).toHaveLength(1);
  });

  it("needs at least two characters", () => {
    expect(findMatches(foldText(text), "d")).toEqual([]);
  });

  it("caps the number of matches", () => {
    expect(findMatches(foldText("aa ".repeat(50)), "aa", 10)).toHaveLength(10);
  });

  it("falls back to the first words of a quote that does not match exactly", () => {
    const folded = foldText(
      "le Tribunal retient un montant de 200 francs par jour en cas de détention",
    );
    expect(bestQuoteQuery(folded, "un montant de 200 francs")).toBe(
      "un montant de 200 francs",
    );
    expect(
      bestQuoteQuery(
        folded,
        "retient un montant de 200 francs par jour en cas de détention injustifiée",
        6,
      ),
    ).toBe("retient un montant de 200 francs");
  });

  it("segments text around matches", () => {
    const source = "abc def abc";
    const segments = segmentText(source, findMatches(foldText(source), "abc"));
    expect(segments).toEqual([
      { type: "match", value: "abc", index: 0 },
      { type: "text", value: " def " },
      { type: "match", value: "abc", index: 1 },
    ]);
  });
});

describe("text search folding", () => {
  it("spells out ligatures and ignores soft hyphens", () => {
    const decision = "L’œuvre du législa\u00adteur ; Straße";
    const folded = foldText(decision);
    const [oeuvre] = findMatches(folded, "oeuvre");
    expect(decision.slice(oeuvre.start, oeuvre.end)).toBe("œuvre");
    const [legislateur] = findMatches(folded, "legislateur");
    expect(decision.slice(legislateur.start, legislateur.end)).toBe(
      "législa\u00adteur",
    );
    expect(findMatches(folded, "strasse")).toHaveLength(1);
  });

  it("keeps a single space around dropped characters", () => {
    expect(foldText("a \u00ad b").folded).toBe("a b");
  });
});
