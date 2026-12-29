import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it } from "vitest";

import { NotFoundPage } from "@/pages/not-found-page";

it("says the page does not exist and leads back to the start", () => {
  render(
    <MemoryRouter>
      <NotFoundPage />
    </MemoryRouter>,
  );
  expect(
    screen.getByRole("heading", { level: 1, name: "Page introuvable" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: "Aller à l’accueil" }),
  ).toHaveAttribute("href", "/");
});
