import type { ResearchPipelineStage } from "@/api/research";

/**
 * The time a research has left, from its stage and progress. Each stage
 * covers a range of the progress the engine reports
 * (`lr_research.pipeline`) and takes about the seconds below, measured on
 * production (docs/legal-research.md, « Waiting for the memo »); the
 * research's own pace so far scales what is left.
 */
export const STAGE_SECONDS: Record<ResearchPipelineStage, [number, number, number]> = {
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

/** Below this, the pace measured so far says too little to scale by. */
const PACE_AFTER_S = 30;
const PACE_MIN = 0.75;
const PACE_MAX = 2;

/**
 * Seconds left for a research at `stage` and `percent`, `elapsedS` seconds
 * after it was asked; null for an unknown stage.
 */
export function secondsLeft(
  stage: ResearchPipelineStage | "done" | null,
  percent: number,
  elapsedS: number,
): number | null {
  if (stage === "done") return 0;
  const index = stage ? ORDER.indexOf(stage) : -1;
  if (index < 0) return null;
  let before = 0;
  let after = 0;
  ORDER.forEach((name, at) => {
    const [first, last, seconds] = STAGE_SECONDS[name];
    if (at < index) before += seconds;
    else if (at > index) after += seconds;
    else {
      const share = Math.min(
        1,
        Math.max(0, (percent - first) / Math.max(1, last - first)),
      );
      before += seconds * share;
      after += seconds * (1 - share);
    }
  });
  const pace =
    elapsedS > PACE_AFTER_S && before > 0
      ? Math.min(PACE_MAX, Math.max(PACE_MIN, elapsedS / before))
      : 1;
  return Math.max(0, Math.round(after * pace));
}
