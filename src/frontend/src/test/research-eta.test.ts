import { describe, expect, it } from "vitest";

import { secondsLeft, STAGE_SECONDS } from "@/lib/research-eta";

const TOTAL = Object.values(STAGE_SECONDS).reduce((sum, [, , s]) => sum + s, 0);

describe("secondsLeft", () => {
  it("counts the stages still to come and the share of the current one", () => {
    expect(secondsLeft("planning", 0)).toBe(TOTAL);
    const [, , reading] = STAGE_SECONDS.reading;
    const [, , writing] = STAGE_SECONDS.writing;
    const [, , verifying] = STAGE_SECONDS.verifying;
    // Half of the reading done.
    expect(secondsLeft("reading", 67)).toBe(
      Math.round(reading / 2 + writing + verifying),
    );
    expect(secondsLeft("done", 100)).toBe(0);
    expect(secondsLeft(null, 50)).toBeNull();
  });

  it("matches a measured research at the start of reading", () => {
    // Research 214: reading began after 173 s, the memo came at 495 s.
    const left = secondsLeft("reading", 55) ?? 0;
    expect(Math.abs(left - (495 - 173))).toBeLessThan(30);
  });
});
