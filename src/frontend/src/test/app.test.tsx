import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/app/app";
import { Toaster } from "@/components/ui/toaster";
import { ThemeProvider } from "@/hooks/use-theme";
import { TooltipProvider } from "@/components/ui/tooltip";
import { __setAppContextForTests } from "@/lib/context";
import { routes } from "@/lib/routes";
import { withProjectLists } from "@/test/fixtures/projects";
import { mockFetch } from "@/test/mock-fetch";

function renderApp(initialPath: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[initialPath]}>
            <App />
          </MemoryRouter>
          <Toaster />
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

const SIGNED_IN = {
  user: { isAuthenticated: true, email: "lawyer@example.com" },
};

describe("App routing", () => {
  beforeEach(() => {
    __setAppContextForTests(null);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  // Pages are lazy-loaded (route-level code splitting), so each route resolves
  // its chunk asynchronously — assertions use `findBy*` to await the chunk.
  it("shows the landing page for anonymous visitors", async () => {
    __setAppContextForTests({ user: { isAuthenticated: false, email: "" } });
    renderApp("/");
    expect(
      await screen.findByRole("heading", {
        name: /posez une question juridique\. recevez un mémo de recherche vérifié\./i,
      }),
    ).toBeInTheDocument();
  });

  it("sends /search/, the keyword search of before, to a new dossier", async () => {
    __setAppContextForTests(SIGNED_IN);
    renderApp("/search/?q=bail");
    expect(
      await screen.findByRole("heading", { name: /Nouveau dossier/i, level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /question/i })).toHaveValue(
      "bail",
    );
  });

  it.each(["/projects/", "/running/", "/research/"])(
    "sends %s, a page of before the dossiers, to the dossier list",
    async (path) => {
      __setAppContextForTests(SIGNED_IN);
      mockFetch(
        withProjectLists(() => ({
          body: { count: 0, next: null, active: 0, results: [] },
        })),
      );
      renderApp(path);
      expect(
        await screen.findByRole("heading", { level: 1, name: "Dossiers" }),
      ).toBeInTheDocument();
    },
  );

  it("guards the selection route against malformed links", async () => {
    __setAppContextForTests(SIGNED_IN);
    // Ids that are not numbers: the page reports it without hitting the
    // network (the state query stays off).
    renderApp("/project/x/selection/y/");
    expect(
      await screen.findByRole("heading", { name: /Tableau des résultats/i }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Lien invalide/i)).toBeInTheDocument();
  });

  it("shows the messages Django queued as toasts", async () => {
    __setAppContextForTests({
      user: { isAuthenticated: false, email: "" },
      messages: [{ level: "success", text: "You have signed out." }],
    });
    renderApp(routes.home);
    expect(await screen.findByText("You have signed out.")).toBeInTheDocument();
  });
});
