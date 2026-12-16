import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { UserMenu } from "@/components/layout/user-menu";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { assignLocation } from "@/lib/navigation";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/dossiers/",
}));

function renderMenu() {
  return render(
    <ThemeProvider>
      <MemoryRouter>
        <UserMenu />
      </MemoryRouter>
    </ThemeProvider>,
  );
}

describe("UserMenu", () => {
  beforeEach(() => {
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "lawyer@example.com" },
    });
    const meta = document.createElement("meta");
    meta.name = "csrf-token";
    meta.content = "csrf-123";
    document.head.append(meta);
    vi.mocked(assignLocation).mockClear();
  });

  afterEach(() => {
    __setAppContextForTests(null);
    document.head.querySelector('meta[name="csrf-token"]')?.remove();
    vi.unstubAllGlobals();
  });

  it("shows who is signed in and links to the account page", async () => {
    renderMenu();

    await userEvent.click(screen.getByRole("button", { name: /Menu du compte/i }));

    const menu = await screen.findByRole("menu");
    expect(within(menu).getByText("lawyer@example.com")).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /^compte/i })).toHaveAttribute(
      "href",
      "/accounts/",
    );
  });

  it("signs out through allauth's API with the CSRF token, then goes home", async () => {
    const fetchMock = mockFetch(() => ({
      status: 401,
      body: { status: 401, data: { flows: [] }, meta: { is_authenticated: false } },
    }));
    renderMenu();

    await userEvent.click(screen.getByRole("button", { name: /Menu du compte/i }));
    await userEvent.click(
      await screen.findByRole("menuitem", { name: /Se déconnecter/i }),
    );

    await waitFor(() => expect(assignLocation).toHaveBeenCalledWith("/"));
    expect(fetchCalls(fetchMock)).toEqual([
      "DELETE /_allauth/browser/v1/auth/session",
    ]);
    const headers = fetchMock.mock.calls[0]?.[1]?.headers as Record<string, string>;
    expect(headers["X-CSRFToken"]).toBe("csrf-123");
  });

  it("stays signed in and says so when signing out fails", async () => {
    mockFetch(() => ({ status: 500, body: {} }));
    renderMenu();

    await userEvent.click(screen.getByRole("button", { name: /Menu du compte/i }));
    await userEvent.click(
      await screen.findByRole("menuitem", { name: /Se déconnecter/i }),
    );

    await waitFor(() =>
      expect(screen.queryByRole("menu")).not.toBeInTheDocument(),
    );
    expect(assignLocation).not.toHaveBeenCalled();
  });
});
