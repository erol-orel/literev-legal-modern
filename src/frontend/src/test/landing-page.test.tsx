import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { LandingPage } from "@/pages/landing-page";

function renderLanding() {
  return render(
    <MemoryRouter>
      <ThemeProvider>
        <TooltipProvider>
          <LandingPage />
        </TooltipProvider>
      </ThemeProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: false, email: "" },
  });
});

afterEach(() => {
  __setAppContextForTests(null);
});

describe("LandingPage", () => {
  it("leads with the research assistant and its promise", () => {
    renderLanding();
    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Ask a legal question. Get a verified research memo.",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Swiss legal research")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Federal statutes from Fedlex, federal and cantonal case law in French, German and Italian, and ECtHR judgments — every citation, quote and figure checked against the source.",
      ),
    ).toBeInTheDocument();
  });

  it("sends every sign-in button to the login page", () => {
    renderLanding();
    const signIns = screen.getAllByRole("link", { name: /^Sign in/ });
    expect(signIns.length).toBeGreaterThanOrEqual(2);
    for (const link of signIns) {
      expect(link).toHaveAttribute("href", "/accounts/login/");
    }
  });

  it("explains the product, with corpus review as a secondary tool", () => {
    renderLanding();
    const sections = screen.getByRole("navigation", { name: "Sections" });
    expect(
      within(sections)
        .getAllByRole("link")
        .map((link) => link.getAttribute("href")),
    ).toEqual(["#how-it-works", "#verification", "#practice", "#corpus-review"]);
    for (const [name, id] of [
      ["Statutes and case law, together", "how-it-works"],
      ["Every citation verified", "verification"],
      ["Built for practice", "practice"],
      ["Corpus review", "corpus-review"],
    ]) {
      const section = screen.getByRole("region", { name });
      expect(section).toHaveAttribute("id", id);
    }
    const practice = screen.getByRole("region", { name: "Built for practice" });
    for (const feature of [
      "Scenarios",
      "Procedure and deadlines",
      "Comparable awards",
      "Court preparation",
      "Word export",
    ]) {
      expect(within(practice).getByText(feature)).toBeInTheDocument();
    }
  });

  it("makes no claim about a team, partners or customers", () => {
    renderLanding();
    const text = document.body.textContent ?? "";
    expect(text).not.toMatch(/\b(team|partners?|testimonials?|customers?)\b/i);
    // The illustrations are decorative and hidden from assistive technology.
    expect(
      screen.queryByRole("heading", { name: /Réponse courte/ }),
    ).not.toBeInTheDocument();
  });
});
