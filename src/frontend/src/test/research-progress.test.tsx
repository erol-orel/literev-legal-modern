import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RESEARCH_STAGES, type ResearchStage } from "@/api/research";
import { ResearchProgress } from "@/components/research/research-progress";
import { researchFixture } from "@/test/fixtures/research-memo";

const STAGE_LABELS = [
  "Planning",
  "Statutes",
  "Case law",
  "Reading",
  "Writing",
  "Verifying",
];

function renderProgress(
  stage: ResearchStage,
  progress: number,
  message: string,
) {
  render(
    <ResearchProgress
      research={researchFixture({
        status: "running",
        stage,
        progress,
        message,
        result: null,
      })}
    />,
  );
  return screen.getByRole("list", { name: "Research stages" });
}

describe("ResearchProgress", () => {
  it.each(RESEARCH_STAGES.map((stage, index) => [stage, index] as const))(
    "marks %s as the current stage",
    (stage, index) => {
      const list = renderProgress(stage, 10 + index * 15, `Étape ${stage}…`);
      const steps = within(list).getAllByRole("listitem");
      expect(steps).toHaveLength(6);
      steps.forEach((step, position) => {
        const expected =
          position < index
            ? "done"
            : position === index
            ? "current"
            : "upcoming";
        expect(step).toHaveAttribute("data-state", expected);
      });
      expect(steps[index]).toHaveAttribute("aria-current", "step");
      expect(steps[index]).toHaveTextContent(STAGE_LABELS[index]);
      expect(screen.getByRole("status")).toHaveTextContent(`Étape ${stage}…`);
      expect(screen.getByText(`${10 + index * 15}%`)).toBeInTheDocument();
    },
  );

  it("shows a queued state before the engine starts", () => {
    render(
      <ResearchProgress
        research={researchFixture({
          status: "pending",
          stage: "planning",
          progress: 0,
          message: "",
          result: null,
        })}
      />,
    );
    const steps = within(
      screen.getByRole("list", { name: "Research stages" }),
    ).getAllByRole("listitem");
    expect(
      steps.every((step) => step.getAttribute("data-state") === "upcoming"),
    ).toBe(true);
    expect(screen.getByRole("status")).toHaveTextContent(/Queued/);
  });

  it("clamps the progress value", () => {
    renderProgress("verifying", 140, "Vérification…");
    expect(screen.getByText("100%")).toBeInTheDocument();
  });
});
