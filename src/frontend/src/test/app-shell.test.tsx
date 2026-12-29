import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/app/app";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { routes } from "@/lib/routes";
import { withProjectLists } from "@/test/fixtures/projects";
import { mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

function renderApp(path = "/dossiers/") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <ThemeProvider>
      <TestProviders initialEntry={path} client={client}>
        <App />
      </TestProviders>
    </ThemeProvider>,
  );
}

const location = () => screen.getByTestId("location").textContent;

/** The rail's navigation (the drawer's is in a dialog). */
async function mainNav(): Promise<HTMLElement> {
  await screen.findByRole("heading", { level: 1, name: "Dossiers" });
  return screen.getByRole("navigation", { name: "Navigation principale" });
}

beforeEach(() => {
  __setAppContextForTests({
    appVersion: "2.14.0",
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
  try {
    window.localStorage.clear();
  } catch {
    // Storage unavailable: nothing to reset.
  }
  mockFetch(
    withProjectLists(() => ({
      body: { count: 0, next: null, active: 0, results: [] },
    })),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  __setAppContextForTests(null);
});

describe("App shell", () => {
  it("has three entries, Dossiers, New dossier and Coverage, and marks the current one", async () => {
    renderApp();
    const nav = await mainNav();
    const links = within(nav).getAllByRole("link");
    expect(
      links.map((link) => [link.textContent, link.getAttribute("href")]),
    ).toEqual([
      ["Dossiers", routes.dossiers],
      ["Nouveau dossier", routes.newDossier()],
      ["Couverture des sources", routes.coverage],
    ]);
    expect(links[0]).toHaveAttribute("aria-current", "page");
    expect(links[1]).not.toHaveAttribute("aria-current");
    // The top bar says where the page sits.
    const topbar = screen
      .getByRole("button", { name: /^Rechercher un dossier/ })
      .closest("header");
    expect(topbar).toHaveTextContent(/^Dossiers/);
  });

  it("marks New dossier, not Dossiers, on the new dossier page", async () => {
    renderApp(routes.newDossier());
    await screen.findByRole("heading", { level: 1, name: "Nouveau dossier" });
    const nav = screen.getByRole("navigation", { name: "Navigation principale" });
    expect(
      within(nav).getByRole("link", { name: "Nouveau dossier" }),
    ).toHaveAttribute("aria-current", "page");
    expect(
      within(nav).getByRole("link", { name: "Dossiers" }),
    ).not.toHaveAttribute("aria-current");
  });

  it("keeps Dossiers current on a corpus analysis of a dossier", async () => {
    renderApp("/project/x/selection/y/");
    const nav = await screen.findByRole("navigation", {
      name: "Navigation principale",
    });
    expect(
      within(nav).getByRole("link", { name: "Dossiers" }),
    ).toHaveAttribute("aria-current", "page");
  });

  it("collapses the rail to icons and remembers it", async () => {
    const user = userEvent.setup();
    const { unmount } = renderApp();
    await mainNav();
    const toggle = screen.getByRole("button", { name: "Réduire la navigation" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.click(toggle);

    const expand = screen.getByRole("button", { name: "Déployer la navigation" });
    expect(expand).toHaveAttribute("aria-expanded", "false");
    expect(window.localStorage.getItem("literev-sidebar-collapsed")).toBe("1");
    // Icons only, but every link keeps its name.
    const nav = screen.getByRole("navigation", { name: "Navigation principale" });
    expect(
      within(nav).getByRole("link", { name: "Nouveau dossier" }),
    ).toHaveAttribute("href", routes.newDossier());

    unmount();
    renderApp();
    expect(
      await screen.findByRole("button", { name: "Déployer la navigation" }),
    ).toBeInTheDocument();
  });

  it("opens the navigation as a drawer on small screens and closes it on navigation", async () => {
    const user = userEvent.setup();
    renderApp();
    await mainNav();
    await user.click(screen.getByRole("button", { name: "Ouvrir la navigation" }));
    const drawer = await screen.findByRole("dialog", { name: "Navigation" });
    await user.click(
      within(drawer).getByRole("link", { name: "Nouveau dossier" }),
    );
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    await waitFor(() => expect(location()).toBe(routes.newDossier()), {
      timeout: 5000,
    });
  });

  it("lists the five most recent dossiers under the navigation, not when collapsed", async () => {
    const results = Array.from({ length: 7 }, (_, index) => ({
      id: 20 - index,
      question: `Question ${20 - index}`,
      title: index === 0 ? "Bail commercial : congé anticipé" : "",
      status: index === 0 ? "running" : "completed",
      stage: null,
      progress: index === 0 ? 40 : 100,
      created_at: `2026-11-${String(20 - index).padStart(2, "0")}T10:00:00Z`,
      parent: null,
    }));
    mockFetch(
      withProjectLists(() => ({
        body: { count: 7, next: null, active: 1, results },
      })),
    );
    const user = userEvent.setup();
    renderApp();
    await mainNav();
    const recent = await screen.findByRole("region", { name: "Récents" });
    const links = within(recent).getAllByRole("link");
    expect(links).toHaveLength(5);
    expect(links[0]).toHaveTextContent("Bail commercial : congé anticipé");
    expect(links[0]).toHaveAttribute("href", routes.dossier(20));
    expect(links[0]).toHaveAttribute("title", "Bail commercial : congé anticipé");
    expect(links[4]).toHaveAttribute("href", routes.dossier(16));

    await user.click(
      screen.getByRole("button", { name: "Réduire la navigation" }),
    );
    expect(screen.queryByRole("region", { name: "Récents" })).toBeNull();
  });

  it("offers a skip link to the page content", async () => {
    renderApp();
    await mainNav();
    const skip = screen.getByRole("link", { name: "Aller au contenu" });
    expect(skip).toHaveAttribute("href", "#main");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
  });
});
