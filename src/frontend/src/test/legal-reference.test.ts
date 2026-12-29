import { describe, expect, it } from "vitest";

import { decisionCitation, statuteReference } from "@/lib/legal-reference";

describe("decisionCitation", () => {
  it.each([
    "ATF 143 IV 339",
    "BGE 146 IV 231",
    "dtf 140 III 264",
    "6B_123/2020",
    "CAPH/38/2022",
    "VB.2021.00186",
    "CPEN.2011.24",
    "B-1234/2020",
    "29553/08",
  ])("takes %s", (text) => {
    expect(decisionCitation(`  ${text} `)).toBe(text);
  });

  it.each([
    "",
    "bail",
    "Que dit l'ATF 143 IV 339 ?",
    "art. 336a CO",
    "2020",
    "137 jours",
  ])("leaves « %s »", (text) => {
    expect(decisionCitation(text)).toBeNull();
  });
});

describe("statuteReference", () => {
  it.each([
    ["art. 336a CO", "CO", "336a"],
    ["Art. 429 al. 1 let. c CPP", "CPP", "429"],
    ["Art. 28 Abs. 2 ZGB", "ZGB", "28"],
    ["article 6 CEDH", "CEDH", "6"],
  ])("reads « %s »", (text, act, article) => {
    expect(statuteReference(text)).toEqual({ act, article });
  });

  it("leaves a question that cites an article", () => {
    expect(statuteReference("art. 336a CO indemnité maximale ?")).toBeNull();
    expect(statuteReference("336a CO")).toBeNull();
  });
});
