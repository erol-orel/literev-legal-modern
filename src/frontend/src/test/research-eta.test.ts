import { describe, expect, it } from "vitest";

import { secondsLeft, STAGE_SECONDS } from "@/lib/research-eta";

const TOTAL = Object.values(STAGE_SECONDS).reduce((sum, [, , s]) => sum + s, 0);

describe("secondsLeft", () => {
  it("counts the stages still to come, at the usual pace", () => {
    expect(secondsLeft("planning", 0, 0)).toBe(TOTAL);
    // Half of the reading done, on time.
    const [, , planning] = STAGE_SECONDS.planning;
    const [, , statutes] = STAGE_SECONDS.statutes;
    const [, , caseLaw] = STAGE_SECONDS.case_law;
    const [, , reading] = STAGE_SECONDS.reading;
    const done = planning + statutes + caseLaw + reading / 2;
    expect(secondsLeft("reading", 67, done)).toBe(TOTAL - done);
    expect(secondsLeft("done", 100, 600)).toBe(0);
    expect(secondsLeft(null, 50, 100)).toBeNull();
  });

  it("scales what is left by the research's own pace, within bounds", () => {
    const before = ["planning", "statutes", "case_law", "reading"].reduce(
      (sum, stage) =>
        sum + STAGE_SECONDS[stage as keyof typeof STAGE_SECONDS][2],
      0,
    );
    const onTime = secondsLeft("writing", 80, before) ?? 0;
    // Twice as slow so far: twice as long left.
    expect(secondsLeft("writing", 80, before * 2)).toBe(onTime * 2);
    // Ten times as slow is capped at twice.
    expect(secondsLeft("writing", 80, before * 10)).toBe(onTime * 2);
    // Faster than usual: never below three quarters.
    expect(secondsLeft("writing", 80, 40)).toBe(Math.round(onTime * 0.75));
  });
});
