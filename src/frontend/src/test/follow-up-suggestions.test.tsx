import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  answersLanguage,
  type CurrentRag,
  type RagDocumentAnswer,
} from "@/api/rag";
import { FollowUpSuggestions } from "@/components/rag/follow-up-suggestions";

function answer(id: number, language: string): RagDocumentAnswer {
  return {
    id,
    project_rag: 1,
    citation: "",
    answer: "",
    confidence_score: null,
    document: {
      id,
      procedure_type: "",
      decision_type: "",
      decision_date: null,
      result: "",
      standards: "",
      language,
      procedure_year: null,
      url_document: `/document/${id}/?answer=${id}`,
    },
  };
}

const CURRENT = {
  query: "Kündigung",
  show_closed_stats: false,
  counts: { oui: 0, non: 0, peut_etre: 0, mixte: 0 },
} as CurrentRag;

describe("FollowUpSuggestions", () => {
  it("speaks the language of most answered decisions", () => {
    expect(
      answersLanguage([answer(1, "de"), answer(2, "de"), answer(3, "fr")]),
    ).toBe("de");
    expect(answersLanguage([answer(1, "it")])).toBe("it");
    expect(answersLanguage([answer(1, ""), answer(2, "en")])).toBeNull();
  });

  it("suggests in that language", () => {
    render(
      <FollowUpSuggestions
        current={CURRENT}
        answers={[answer(1, "de")]}
        onPick={() => {}}
      />,
    );

    expect(screen.getByText("Gibt es Ausnahmen?")).toBeInTheDocument();
    expect(screen.queryByText("Y a-t-il des exceptions ?")).toBeNull();
  });

  it("suggests nothing when the language is unknown", () => {
    const { container } = render(
      <FollowUpSuggestions current={CURRENT} answers={[]} onPick={() => {}} />,
    );

    expect(container).toBeEmptyDOMElement();
  });
});
