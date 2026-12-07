import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { UserMenu } from "@/components/layout/user-menu";
import { __setAppContextForTests } from "@/lib/context";

describe("UserMenu", () => {
  afterEach(() => {
    __setAppContextForTests(null);
  });

  it("links to the two-factor settings and to sign-out", async () => {
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "lawyer@example.com" },
      urls: { accountSecurity: "/accounts/2fa/", logout: "/accounts/logout/" },
    });
    render(<UserMenu />);

    await userEvent.click(screen.getByRole("button", { name: /account menu/i }));

    expect(
      await screen.findByRole("menuitem", {
        name: /two-factor authentication/i,
      }),
    ).toHaveAttribute("href", "/accounts/2fa/");
    expect(screen.getByRole("menuitem", { name: /sign out/i })).toHaveAttribute(
      "href",
      "/accounts/logout/",
    );
  });
});
