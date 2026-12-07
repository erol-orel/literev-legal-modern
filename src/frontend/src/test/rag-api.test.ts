import { describe, expect, it } from "vitest";

import { isProcessing, runningRagId } from "@/api/rag";
import { ApiError } from "@/lib/api-client";

describe("runningRagId", () => {
  it("returns the running question's id from a 409", () => {
    const error = new ApiError(409, ["A question is already running."], {
      error: "A question is already running.",
      rag_id: 42,
    });
    expect(runningRagId(error)).toBe(42);
  });

  it("ignores other statuses and malformed bodies", () => {
    expect(runningRagId(new ApiError(400, ["Bad"], { rag_id: 42 }))).toBeNull();
    expect(
      runningRagId(new ApiError(409, ["Busy"], { rag_id: "42" })),
    ).toBeNull();
    expect(runningRagId(new ApiError(409, ["Busy"], null))).toBeNull();
    expect(runningRagId(new Error("network"))).toBeNull();
  });
});

describe("isProcessing", () => {
  it("is true until a terminal status", () => {
    expect(isProcessing("questioning_documents")).toBe(true);
    expect(isProcessing("completed")).toBe(false);
    expect(isProcessing("failed")).toBe(false);
    expect(isProcessing(undefined)).toBe(false);
  });
});
