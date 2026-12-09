import { describe, expect, it } from "vitest";

import type { RagDocumentAnswer } from "@/api/rag";
import { setLocale } from "@/i18n/locale";
import { buildAnswerCitation, decisionLocale } from "@/lib/citation";
import { formatDate } from "@/lib/utils";

const makeAnswer = (over: Partial<RagDocumentAnswer> = {}): RagDocumentAnswer => ({
  id: 1,
  project_rag: 1,
  citation: "Le bail peut être résilié.",
  answer: JSON.stringify({
    Faits: "Le locataire conteste.",
    Subsomption: "Art. 271 CO s'applique.",
    Conclusion: "Résiliation valable.",
  }),
  confidence_score: 0.82,
  document: {
    id: 7,
    procedure_type: "Bail",
    decision_type: "Arrêt",
    decision_date: "2023-05-12",
    result: "Admis",
    standards: "",
    language: "fr",
    procedure_year: "2023",
    url_document: "/document/7/?answer=1",
    ...over.document,
  },
  ...over,
});

describe("buildAnswerCitation", () => {
  it("renders header, labelled sections and the verbatim quote", () => {
    const text = buildAnswerCitation(makeAnswer());
    expect(text).toContain("Bail · Arrêt · Admis");
    expect(text).toContain("12 mai 2023");
    expect(text).toContain("Faits : Le locataire conteste.");
    expect(text).toContain("Subsomption : Art. 271 CO s'applique.");
    expect(text).toContain("Conclusion : Résiliation valable.");
    expect(text).toContain("« Le bail peut être résilié. »");
  });

  it("falls back to the raw answer for non-section text", () => {
    const text = buildAnswerCitation(
      makeAnswer({ answer: "Plain narrative answer.", citation: "" }),
    );
    expect(text).toContain("Plain narrative answer.");
  });

  it("omits an empty section without leaving a dangling label", () => {
    const text = buildAnswerCitation(
      makeAnswer({
        answer: JSON.stringify({ Faits: "Only facts here." }),
      }),
    );
    expect(text).toContain("Faits : Only facts here.");
    expect(text).not.toContain("Subsomption");
    expect(text).not.toContain("Conclusion");
  });

  it("writes the labels, date and quote marks in the decision's language", () => {
    setLocale("en");
    const base = makeAnswer();
    const text = buildAnswerCitation({
      ...base,
      citation: "Die Kündigung ist gültig.",
      answer: JSON.stringify({
        Faits: "Der Mieter bestreitet die Kündigung.",
        Subsomption: "Art. 271 OR ist anwendbar.",
        Conclusion: "Die Kündigung ist gültig.",
      }),
      document: { ...base.document, language: "de" },
    });
    expect(text).toContain("Sachverhalt: Der Mieter bestreitet die Kündigung.");
    expect(text).toContain("Subsumtion: Art. 271 OR ist anwendbar.");
    expect(text).toContain("Schlussfolgerung: Die Kündigung ist gültig.");
    expect(text).toContain("«Die Kündigung ist gültig.»");
    expect(text).toContain(formatDate("2023-05-12", "de"));
    expect(text).not.toMatch(/Facts|“/);
  });

  it("keeps the interface language when the decision's is not one it speaks", () => {
    setLocale("en");
    const base = makeAnswer();
    const text = buildAnswerCitation({
      ...base,
      document: { ...base.document, language: "rm" },
    });
    expect(text).toContain("Facts: Le locataire conteste.");
    expect(text).toContain("“Le bail peut être résilié.”");
  });
});

describe("decisionLocale", () => {
  it("maps a decision's language onto an interface language", () => {
    expect(decisionLocale("it")).toBe("it");
    expect(decisionLocale("DE-CH")).toBe("de");
    expect(decisionLocale("rm")).toBeUndefined();
    expect(decisionLocale("")).toBeUndefined();
    expect(decisionLocale(undefined)).toBeUndefined();
  });
});
