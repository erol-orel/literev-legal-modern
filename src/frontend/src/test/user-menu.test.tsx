import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { UserMenu } from "@/components/layout/user-menu";
import { __setAppContextForTests } from "@/lib/context";

describe("UserMenu", () => {
  beforeEach(() => {
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "lawyer@example.com" },
      urls: { accountSecurity: "/accounts/2fa/", logout: "/accounts/logout/" },
    });
    const meta = document.createElement("meta");
    meta.name = "csrf-token";
    meta.content = "csrf-123";
    document.head.append(meta);
  });

  afterEach(() => {
    __setAppContextForTests(null);
    document.head.querySelector('meta[name="csrf-token"]')?.remove();
  });

  it("shows who is signed in and links to the two-factor settings", async () => {
    render(<UserMenu />);

    await userEvent.click(screen.getByRole("button", { name: /account menu/i }));

    const menu = await screen.findByRole("menu");
    expect(within(menu).getByText("lawyer@example.com")).toBeInTheDocument();
    expect(
      screen.getByRole("menuitem", { name: /account security/i }),
    ).toHaveAttribute("href", "/accounts/2fa/");
  });

  it("signs out with a POST carrying the CSRF token", async () => {
    const submitted = vi.fn();
    const onSubmit = (event: SubmitEvent) => {
      event.preventDefault();
      const form = event.target as HTMLFormElement;
      submitted({
        method: form.method,
        action: form.getAttribute("action"),
        token: new FormData(form).get("csrfmiddlewaretoken"),
      });
    };
    document.addEventListener("submit", onSubmit);
    try {
      render(<UserMenu />);

      await userEvent.click(
        screen.getByRole("button", { name: /account menu/i }),
      );
      const signOut = await screen.findByRole("menuitem", {
        name: /sign out/i,
      });
      // Not a link to the confirmation page: the menu item posts the form.
      expect(signOut).not.toHaveAttribute("href");
      await userEvent.click(signOut);

      expect(submitted).toHaveBeenCalledWith({
        method: "post",
        action: "/accounts/logout/",
        token: "csrf-123",
      });
    } finally {
      document.removeEventListener("submit", onSubmit);
    }
  });
});
