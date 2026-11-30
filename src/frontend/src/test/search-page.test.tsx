import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { __setAppContextForTests } from "@/lib/context";
import { SearchPage } from "@/pages/search-page";

import { SOURCES } from "./fixtures/sources";

/** Navigates within the router, like a later link to `/search/?q=…`. */
function NavigateButton({ to }: { to: string }) {
  const navigate = useNavigate();
  return (
    <button type="button" onClick={() => navigate(to)}>
      navigate
    </button>
  );
}

function renderPage(initialPath = "/search/") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialPath]}>
        <SearchPage />
        <NavigateButton to="/search/?q=another%20question" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("SearchPage question from the URL", () => {
  beforeEach(() => {
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "lawyer@example.com" },
      search: { clusteringMinDocuments: 20, sources: SOURCES },
    });
  });

  afterEach(() => {
    __setAppContextForTests(null);
  });

  it("seeds the natural-language question from ?q=", () => {
    const question =
      "éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de détention préventive";
    renderPage(`/search/?q=${encodeURIComponent(question)}`);
    expect(screen.getByLabelText("Natural-language question")).toHaveValue(
      question,
    );
  });

  it("leaves the question empty without ?q=", () => {
    renderPage("/search/?other=1");
    expect(screen.getByLabelText("Natural-language question")).toHaveValue("");
  });

  it("never overwrites what the user typed afterwards", async () => {
    const user = userEvent.setup();
    renderPage("/search/?q=indemnisation");
    const field = screen.getByLabelText("Natural-language question");
    await user.type(field, " pour détention");
    await user.click(screen.getByRole("button", { name: "navigate" }));
    expect(field).toHaveValue("indemnisation pour détention");
  });
});

describe("SearchPage sources", () => {
  beforeEach(() => {
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "lawyer@example.com" },
      search: { clusteringMinDocuments: 20, sources: SOURCES },
    });
  });

  afterEach(() => {
    __setAppContextForTests(null);
    vi.unstubAllGlobals();
  });

  it("lists the sources from the Django context, first one selected", () => {
    renderPage();
    expect(
      screen.getByRole("checkbox", { name: "Chambre Administrative" }),
    ).toBeChecked();
    expect(
      screen.getByRole("checkbox", {
        name: "Tribunal fédéral (Bundesgericht)",
      }),
    ).not.toBeChecked();
    expect(screen.getByText("1 of 9 sources selected")).toBeInTheDocument();
  });

  it("sends every selected source to the preview", async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body));
      return new Response(
        JSON.stringify({
          ...body,
          total_documents: 42,
          clustering_min_documents: 20,
          can_cluster: true,
          can_continue: true,
        }),
        { status: 200 },
      );
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();

    await user.type(screen.getByLabelText("Project name"), "Détention");
    await user.type(screen.getByLabelText("Boolean query"), '"429 CPP"');
    await user.click(
      screen.getByRole("checkbox", { name: "Select all federal courts" }),
    );
    await user.click(screen.getByRole("button", { name: "Evaluate" }));

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/project/search/preview/");
    expect(JSON.parse(String(init?.body)).selected_indices).toEqual([
      "chambre_administrative",
      "bundesgericht",
      "atf",
    ]);
    const sourcesRow = (
      await screen.findByText("Sources", { selector: "dt" })
    ).closest("div");
    expect(sourcesRow).not.toBeNull();
    expect(
      within(sourcesRow as HTMLElement).getByText(
        "Chambre Administrative, Tribunal fédéral (Bundesgericht), Tribunal fédéral — arrêts principaux (ATF)",
      ),
    ).toBeInTheDocument();
  });

  it("cannot evaluate without a source", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(screen.getByLabelText("Project name"), "Détention");
    await user.type(screen.getByLabelText("Boolean query"), '"429 CPP"');
    expect(screen.getByRole("button", { name: "Evaluate" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.getByRole("button", { name: "Evaluate" })).toBeDisabled();
  });
});
