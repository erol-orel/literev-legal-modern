import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useProjectOverview } from "@/hooks/use-project-overview";
import { __setAppContextForTests } from "@/lib/context";
import { assignLocation } from "@/lib/navigation";
import { createQueryClient } from "@/lib/query";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/dossiers/corpus/7/",
}));

const OVERVIEW = "GET /api/project/projects/7/overview/";
const SESSION = "GET /_allauth/browser/v1/auth/session";

function Overview() {
  const overview = useProjectOverview(7);
  return <p>{overview.isError ? "failed" : "loading"}</p>;
}

function renderOverview() {
  return render(
    <TestProviders client={createQueryClient()}>
      <Overview />
    </TestProviders>,
  );
}

beforeEach(() => {
  __setAppContextForTests({});
  vi.mocked(assignLocation).mockClear();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("session expiry on the corpus pages", () => {
  // The refused-but-signed-in case first: once leaving, no check runs.
  it("stays on the page when a signed-in user is refused, and stops polling", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetch = mockFetch((url) =>
      url.endsWith("auth/session")
        ? { body: { status: 200, data: { user: { display: "A" } } } }
        : { status: 403, body: { detail: "Not allowed." } },
    );

    renderOverview();

    expect(await screen.findByText("failed")).toBeInTheDocument();
    await waitFor(() => expect(fetchCalls(fetch)).toContain(SESSION));
    // No 403 every 8 s once the overview failed.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(fetchCalls(fetch).filter((call) => call === OVERVIEW)).toHaveLength(
      1,
    );
    expect(assignLocation).not.toHaveBeenCalled();
  });

  it("leaves for the sign-in page once allauth says the session ended", async () => {
    const fetch = mockFetch((url) =>
      url.endsWith("auth/session")
        ? {
            status: 401,
            body: { status: 401, meta: { is_authenticated: false } },
          }
        : {
            status: 403,
            body: { detail: "Authentication credentials were not provided." },
          },
    );

    renderOverview();

    await waitFor(() =>
      expect(assignLocation).toHaveBeenCalledWith(
        "/accounts/login/?next=%2Fdossiers%2Fcorpus%2F7%2F",
      ),
    );
    expect(fetchCalls(fetch)).toEqual([OVERVIEW, SESSION]);
  });
});
