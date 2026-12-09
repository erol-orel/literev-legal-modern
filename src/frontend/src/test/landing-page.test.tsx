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
        name: "Posez une question juridique. Recevez un mémo de recherche vérifié.",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("Recherche juridique suisse")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Les lois fédérales de Fedlex, la jurisprudence fédérale et cantonale en français, en allemand et en italien, et les arrêts de la CourEDH — chaque référence, citation et chiffre vérifié à la source.",
      ),
    ).toBeInTheDocument();
  });

  it("sends every sign-in button to the login page", () => {
    renderLanding();
    const signIns = screen.getAllByRole("link", { name: /^Se connecter/ });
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
      ["Lois et jurisprudence, réunies", "how-it-works"],
      ["Chaque référence vérifiée", "verification"],
      ["Conçu pour la pratique", "practice"],
      ["Analyse de corpus", "corpus-review"],
    ]) {
      const section = screen.getByRole("region", { name });
      expect(section).toHaveAttribute("id", id);
    }
    const practice = screen.getByRole("region", { name: "Conçu pour la pratique" });
    for (const feature of [
      "Scénarios",
      "Procédure et délais",
      "Montants comparables",
      "Préparation de l’audience",
      "Export Word",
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
