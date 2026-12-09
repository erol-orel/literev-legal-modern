import { describe, expect, it } from "vitest";

import type { RagDocumentAnswer } from "@/api/rag";
import { buildAnswerCitation } from "@/lib/citation";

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
});
