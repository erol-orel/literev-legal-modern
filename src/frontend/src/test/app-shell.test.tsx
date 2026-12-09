import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/app/app";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { routes } from "@/lib/routes";
import { mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

function renderApp(path = "/research/") {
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
  await screen.findByRole("heading", { name: "Recherche juridique" });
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
  mockFetch(() => ({
    body: { count: 0, next: null, active: 0, results: [] },
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  __setAppContextForTests(null);
});

describe("App shell", () => {
  it("lists Research first, then the corpus-review pages and the coverage, and marks the current one", async () => {
    renderApp();
    const nav = await mainNav();
    const links = within(nav).getAllByRole("link");
    expect(
      links.map((link) => [
        link.textContent?.startsWith("Recherche")
          ? "Recherche"
          : link.textContent,
        link.getAttribute("href"),
      ]),
    ).toEqual([
      ["Recherche", routes.research],
      ["Nouveau projet", routes.newProject],
      ["En cours", routes.running],
      ["Projets", routes.projects],
      ["Couverture des sources", routes.coverage],
    ]);
    expect(links[0]).toHaveAttribute("aria-current", "page");
    expect(
      within(nav).getByRole("list", { name: "Analyse de corpus" }),
    ).toBeInTheDocument();
    // The top bar says where the page sits.
    const topbar = screen
      .getByRole("button", { name: "Ouvrir la palette de commandes" })
      .closest("header");
    expect(topbar).toHaveTextContent(/^Recherche/);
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
      within(nav).getByRole("link", { name: "Nouveau projet" }),
    ).toHaveAttribute("href", routes.newProject);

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
    await user.click(within(drawer).getByRole("link", { name: "En cours" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    await waitFor(() => expect(location()).toBe(routes.running), {
      timeout: 5000,
    });
  });

  it("offers a skip link to the page content", async () => {
    renderApp();
    await mainNav();
    const skip = screen.getByRole("link", { name: "Aller au contenu" });
    expect(skip).toHaveAttribute("href", "#main");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
  });
});
