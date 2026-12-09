import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { __setAppContextForTests } from "@/lib/context";
import { RunningPage } from "@/pages/running-page";
import { mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

function renderRunning() {
  return render(
    <TestProviders initialEntry="/running/" path="/running/">
      <RunningPage />
    </TestProviders>,
  );
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("RunningPage", () => {
  it("reports a failed load instead of claiming nothing is running", async () => {
    mockFetch(() => ({ status: 500, body: { detail: "Server error." } }));

    renderRunning();

    expect(
      await screen.findByText("Impossible de charger les projets en cours"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Rien en cours")).not.toBeInTheDocument();
  });

  it("shows the empty state when no project is running", async () => {
    mockFetch(() => ({ body: { projects: [] } }));

    renderRunning();

    expect(await screen.findByText("Rien en cours")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Nouveau projet" })).toHaveAttribute(
      "href",
      "/search/",
    );
    expect(document.title).toBe("Projets en cours · LiteRev Legal");
  });
});
