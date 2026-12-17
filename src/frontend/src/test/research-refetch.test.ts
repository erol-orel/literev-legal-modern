import type { Query } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import {
  type Research,
  researchRefetchInterval,
  THEMES_START_WINDOW_MS,
} from "@/api/research";

function query(research: Partial<Research>) {
  return {
    state: { status: "success", data: research as Research },
  } as unknown as Query<Research, Error, Research, readonly unknown[]>;
}

const ago = (ms: number) => new Date(Date.now() - ms).toISOString();

describe("researchRefetchInterval", () => {
  it("polls a running research", () => {
    expect(researchRefetchInterval(query({ status: "running" }))).not.toBe(
      false,
    );
  });

  it("keeps polling a memo just stored until its themes start", () => {
    expect(
      researchRefetchInterval(
        query({ status: "completed", analysis: null, updated_at: ago(5_000) }),
      ),
    ).not.toBe(false);
  });

  it("stops once the themes exist or the window has passed", () => {
    expect(
      researchRefetchInterval(
        query({
          status: "completed",
          analysis: {} as Research["analysis"],
          updated_at: ago(5_000),
        }),
      ),
    ).toBe(false);
    expect(
      researchRefetchInterval(
        query({
          status: "completed",
          analysis: null,
          updated_at: ago(THEMES_START_WINDOW_MS + 1_000),
        }),
      ),
    ).toBe(false);
  });
});
