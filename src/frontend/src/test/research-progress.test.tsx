import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RESEARCH_STAGES, type ResearchStage } from "@/api/research";
import { ResearchProgress } from "@/components/research/research-progress";
import { researchFixture } from "@/test/fixtures/research-memo";

const STAGE_LABELS = [
  "Planification",
  "Lois",
  "Jurisprudence",
  "Lecture",
  "Rédaction",
  "Vérification",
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
  return screen.getByRole("list", { name: "Étapes de la recherche" });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ResearchProgress", () => {
  it("says about how long is left", () => {
    render(
      <ResearchProgress
        research={researchFixture({
          status: "running",
          stage: "planning",
          progress: 0,
          created_at: new Date().toISOString(),
          result: null,
        })}
      />,
    );
    expect(screen.getByText(/^environ \d+ min restantes$/)).toBeInTheDocument();
  });

  it("asks once to notify the lawyer at the end", async () => {
    const requestPermission = vi.fn().mockResolvedValue("granted");
    vi.stubGlobal(
      "Notification",
      Object.assign(vi.fn(), { permission: "default", requestPermission }),
    );
    renderProgress("reading", 60, "Lecture…");
    fireEvent.click(screen.getByRole("button", { name: /Me prévenir à la fin/ }));
    await waitFor(() =>
      expect(
        screen.getByText("Une notification vous préviendra à la fin."),
      ).toBeInTheDocument(),
    );
    expect(requestPermission).toHaveBeenCalledOnce();
  });


  it("says the lawyer can leave while the research goes on", () => {
    renderProgress("reading", 50, "Lecture…");
    expect(
      screen.getByText(
        "Vous pouvez quitter cette page : la recherche continue et le dossier vous attend dans « Dossiers ».",
      ),
    ).toBeInTheDocument();
  });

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
      screen.getByRole("list", { name: "Étapes de la recherche" }),
    ).getAllByRole("listitem");
    expect(
      steps.every((step) => step.getAttribute("data-state") === "upcoming"),
    ).toBe(true);
    expect(screen.getByRole("status")).toHaveTextContent(/En file d’attente/);
  });

  it("clamps the progress value", () => {
    renderProgress("verifying", 140, "Vérification…");
    expect(screen.getByText("100%")).toBeInTheDocument();
  });

  it("exposes the percentage to assistive technology", () => {
    renderProgress("reading", 55, "Lecture…");
    const bar = screen.getByRole("progressbar", { name: "Avancement de la recherche" });
    expect(bar).toHaveAttribute("aria-valuenow", "55");
    expect(bar).toHaveAttribute("data-state", "loading");
  });
});

describe("ResearchProgress with an unknown stage", () => {
  it("keeps the last known stage instead of jumping back to step 1", () => {
    const running = researchFixture({
      status: "running",
      stage: "reading",
      progress: 60,
      message: "Lecture…",
      result: null,
    });
    const { rerender } = render(<ResearchProgress research={running} />);
    const current = () =>
      within(screen.getByRole("list", { name: "Étapes de la recherche" }))
        .getAllByRole("listitem")
        .findIndex((step) => step.getAttribute("aria-current") === "step");
    expect(current()).toBe(3);
    rerender(
      <ResearchProgress research={{ ...running, stage: null, progress: 10 }} />,
    );
    expect(current()).toBe(3);
  });

  it("uses the progress when no stage was ever known", () => {
    render(
      <ResearchProgress
        research={researchFixture({
          status: "running",
          stage: null,
          progress: 85,
          result: null,
        })}
      />,
    );
    const steps = within(
      screen.getByRole("list", { name: "Étapes de la recherche" }),
    ).getAllByRole("listitem");
    expect(steps[4]).toHaveAttribute("aria-current", "step");
  });
});
