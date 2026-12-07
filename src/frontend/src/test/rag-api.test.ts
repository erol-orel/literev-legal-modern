import { describe, expect, it } from "vitest";

import { activeRagId } from "@/api/rag";
import { ApiError } from "@/lib/api-client";

describe("activeRagId", () => {
  it("returns the run named by a 409 answer", () => {
    const error = new ApiError(409, ["busy"], { active_rag_id: 42 });

    expect(activeRagId(error)).toBe(42);
  });

  it("ignores other errors", () => {
    expect(
      activeRagId(new ApiError(400, ["bad"], { active_rag_id: 42 })),
    ).toBeNull();
    expect(activeRagId(new ApiError(409, ["busy"], null))).toBeNull();
    expect(
      activeRagId(new ApiError(409, ["busy"], { active_rag_id: "42" })),
    ).toBeNull();
    expect(activeRagId(new Error("network"))).toBeNull();
  });
});
