import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { useDecisionChoices } from "@/hooks/use-decision-choices";

const INHERITED = {
  read: [{ source: "atf", record_key: "k", citation: "ATF 143 IV 339" }],
  exclude: [],
};

beforeEach(() => {
  window.localStorage.clear();
});

describe("useDecisionChoices", () => {
  it("remembers that an inherited choice was removed", () => {
    const first = renderHook(() => useDecisionChoices(12, INHERITED));
    act(() => first.result.current.toggle(INHERITED.read[0], "read"));
    first.unmount();
    const again = renderHook(() => useDecisionChoices(12, INHERITED));
    expect(again.result.current.choiceOf("atf", "k")).toBeUndefined();
    expect(again.result.current.changed).toBe(true);
  });

  it("goes back to the inherited selection when cleared", () => {
    const { result } = renderHook(() => useDecisionChoices(12, INHERITED));
    act(() => result.current.toggle(INHERITED.read[0], "exclude"));
    expect(result.current.changed).toBe(true);
    act(() => result.current.clear());
    expect(result.current.changed).toBe(false);
    expect(result.current.choiceOf("atf", "k")).toBe("read");
  });
});
