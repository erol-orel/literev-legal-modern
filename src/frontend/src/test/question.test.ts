import { describe, expect, it } from "vitest";

import {
  normalizeQuestion,
  QUESTION_MAX_LENGTH,
  questionLength,
  validateQuestion,
} from "@/lib/question";

/*
 * Parity with `literev.libs.research.service.normalize_question`:
 * clean_text, then `re.sub(r"\s+", " ", …).strip()`, then `len()`.
 */
describe("question normalization (same as the backend)", () => {
  it("collapses every run of whitespace, as Python's \\s does", () => {
    expect(normalizeQuestion("  Bail \t à\n\n loyer\u00a0?\u2003 ")).toBe(
      "Bail à loyer ?",
    );
    // U+001C–U+001F and U+0085 are whitespace for Python, not for JS's \s.
    expect(normalizeQuestion("a\u001cb\u0085c")).toBe("a b c");
    // U+FEFF is whitespace for JS's \s but not for Python: it is kept.
    expect(normalizeQuestion("a\ufeffb")).toBe("a\ufeffb");
  });

  it("drops the control characters the database rejects", () => {
    expect(normalizeQuestion("a\u0000b\u0007c\u007fd")).toBe("abcd");
    expect(normalizeQuestion("lone \ud800 surrogate")).toBe("lone surrogate");
  });

  it("counts code points like Python's len()", () => {
    expect(questionLength("délai ⚖️ 😀")).toBe(
      Array.from("délai ⚖️ 😀").length,
    );
    expect(questionLength("😀")).toBe(1);
  });

  it("accepts 10 to 2,000 characters after normalization", () => {
    expect(validateQuestion("   ")).toMatch(/Saisissez d’abord votre question juridique\./);
    expect(validateQuestion("Bail   ?")).toMatch(/au moins 10 caractères/);
    expect(validateQuestion("Bail à loyer")).toBeNull();
    const longest = `${"a".repeat(1000)} ${"b".repeat(
      QUESTION_MAX_LENGTH - 1001,
    )}`;
    expect(questionLength(longest)).toBe(QUESTION_MAX_LENGTH);
    expect(
      validateQuestion(`   ${longest.replace(" ", "      ")}   `),
    ).toBeNull();
    expect(validateQuestion(`${longest}x`)).toMatch(
      /Limitez la question à 2.000 caractères/,
    );
  });
});
