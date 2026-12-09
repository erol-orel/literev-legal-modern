import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "@/components/common/error-boundary";

let shouldThrow = true;

function Fragile() {
  if (shouldThrow) throw new Error("boom");
  return <p>Recovered content</p>;
}

function Harness() {
  const [route, setRoute] = useState("/research/12/");
  return (
    <>
      <button type="button" onClick={() => setRoute("/research/")}>
        Navigate
      </button>
      <ErrorBoundary resetKey={route}>
        <Fragile />
      </ErrorBoundary>
    </>
  );
}

describe("ErrorBoundary", () => {
  beforeEach(() => {
    shouldThrow = true;
    // React logs caught errors; keep the test output readable.
    vi.spyOn(console, "error").mockImplementation(() => undefined);
  });
  afterEach(() => vi.restoreAllMocks());

  it("shows a recoverable message and retries on demand", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Une erreur s’est produite sur cette page",
    );
    shouldThrow = false;
    await user.click(screen.getByRole("button", { name: /Réessayer/ }));
    expect(screen.getByText("Recovered content")).toBeInTheDocument();
  });

  it("clears the error when the route changes", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    shouldThrow = false;
    await user.click(screen.getByRole("button", { name: "Navigate" }));
    expect(screen.getByText("Recovered content")).toBeInTheDocument();
  });
});
