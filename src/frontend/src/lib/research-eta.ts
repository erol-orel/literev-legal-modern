import type { ResearchPipelineStage } from "@/api/research";

/**
 * The time a research has left, from its stage and progress. Each stage
 * covers a range of the progress the engine reports
 * (`lr_research.pipeline`) and takes about the seconds below, measured on
 * production (docs/legal-research.md, « Waiting for the memo »). The
 * research's pace so far is not used: planning and the search vary from one
 * question to the next, and say nothing of how long reading and writing take.
 */
export const STAGE_SECONDS: Record<
  ResearchPipelineStage,
  [number, number, number]
> = {
  // [first percent, last percent, seconds]
  planning: [0, 14, 70],
  statutes: [15, 29, 10],
  case_law: [30, 54, 35],
  reading: [55, 79, 180],
  writing: [80, 94, 130],
  verifying: [95, 100, 15],
};

const ORDER: ResearchPipelineStage[] = [
  "planning",
  "statutes",
  "case_law",
  "reading",
  "writing",
  "verifying",
];

/**
 * Seconds left for a research at `stage` and `percent`; null for an unknown
 * stage.
 */
export function secondsLeft(
  stage: ResearchPipelineStage | "done" | null,
  percent: number,
): number | null {
  if (stage === "done") return 0;
  const index = stage ? ORDER.indexOf(stage) : -1;
  if (index < 0) return null;
  let after = 0;
  ORDER.forEach((name, at) => {
    const [first, last, seconds] = STAGE_SECONDS[name];
    if (at > index) after += seconds;
    else if (at === index) {
      const share = Math.min(
        1,
        Math.max(0, (percent - first) / Math.max(1, last - first)),
      );
      after += seconds * (1 - share);
    }
  });
  return Math.round(after);
}
