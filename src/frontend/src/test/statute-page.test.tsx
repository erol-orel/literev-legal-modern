import { QueryClient } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/app/app";
import { locationTrail } from "@/components/layout/nav-items";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { parseStatutePath, routes } from "@/lib/routes";
import {
  statuteCitedByFixture,
  statuteCommentaryFixture,
  statuteFixture,
} from "@/test/fixtures/decision";
import { withProjectLists } from "@/test/fixtures/projects";
import { fetchCalls, mockFetch, type MockReply } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

function renderApp(path: string) {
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

/** The statute API (`statutes`, by URL), an empty dossier list besides. */
function backend(statutes: Record<string, MockReply>) {
  return mockFetch(
    withProjectLists((url) => {
      if (url in statutes) return statutes[url];
      if (url.startsWith("/api/project/research/?")) {
        return { body: { count: 0, next: null, active: 0, results: [] } };
      }
      return { status: 599, body: { detail: `Unexpected ${url}` } };
    }),
  );
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  __setAppContextForTests(null);
});

describe("statute page paths", () => {
  it("builds and reads the path of an article, slashes in the act included", () => {
    expect(routes.statute("CPP", "429", "fr")).toBe("/statute/CPP/429/?lang=fr");
    expect(routes.statute("LPA/GE", "4")).toBe("/statute/LPA%2FGE/4/");
    expect(routes.statute("E 5 10", "62")).toBe("/statute/E%205%2010/62/");
    expect(parseStatutePath("/statute/LPA%2FGE/4/")).toEqual({
      act: "LPA/GE",
      article: "4",
    });
    expect(parseStatutePath("/statute/LPA/GE/4/")).toEqual({
      act: "LPA/GE",
      article: "4",
    });
    expect(parseStatutePath("/statute/E%205%2010/62")).toEqual({
      act: "E 5 10",
      article: "62",
    });
    expect(parseStatutePath("/statute/CPP/")).toBeNull();
    expect(parseStatutePath("/decision/atf/1/")).toBeNull();
    expect(locationTrail("/statute/CPP/429/")).toEqual([
      "navDossiers",
      "trailStatute",
    ]);
  });
});

describe("StatutePage", () => {
  it("shows the article, its commentaries and the decisions applying it", async () => {
    const base = "/api/project/statutes/CPP/429/";
    const fetch = backend({
      [`${base}?lang=fr`]: {
        body: { ...statuteFixture, commentaries: [statuteCommentaryFixture] },
      },
      [`${base}cited-by/?lang=fr&page=1`]: { body: statuteCitedByFixture },
    });
    renderApp(routes.statute("CPP", "429", "fr"));

    const heading = await screen.findByRole("heading", { level: 1 });
    expect(heading).toHaveTextContent("Art. 429 CPP · Prétentions");
    expect(
      screen.getByRole("region", { name: "Texte de l’article" }),
    ).toHaveTextContent("il a droit à une indemnité");
    expect(screen.getByRole("link", { name: /Fedlex/ })).toHaveAttribute(
      "href",
      statuteFixture.url,
    );

    const commentaries = screen.getByRole("region", {
      name: "Commentaires (doctrine)",
    });
    expect(commentaries).toHaveTextContent("Anna Muster, Ben Beispiel");
    expect(
      within(commentaries).getByRole("link", { name: /Onlinekommentar\.ch/ }),
    ).toHaveAttribute("href", statuteCommentaryFixture.url);
    expect(
      within(commentaries).getByRole("link", { name: /CC BY 4\.0/ }),
    ).toHaveAttribute("href", "https://creativecommons.org/licenses/by/4.0/");

    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Décisions qui appliquent cet article",
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("link", { name: "CAPE 10 novembre 2026/725" }),
    ).toHaveAttribute("href", expect.stringMatching(/^\/decision\/vd_tc\//));
    expect(screen.getByRole("button", { name: "Suivant" })).toBeEnabled();

    // The article in German, same page.
    expect(
      within(
        screen.getByRole("navigation", { name: "Langue de l’article" }),
      ).getByRole("link", { name: "de" }),
    ).toHaveAttribute("href", "/statute/CPP/429/?lang=de");
    expect(fetchCalls(fetch)).toContain(`GET ${base}?lang=fr`);
  });

  it("says when the article is not indexed", async () => {
    backend({
      "/api/project/statutes/CPP/9999/?lang=fr": {
        status: 404,
        body: { detail: "Not found." },
      },
    });
    renderApp(routes.statute("CPP", "9999", "fr"));
    expect(
      await screen.findByText(
        "Cet article ne figure pas encore dans l’index des lois.",
      ),
    ).toBeInTheDocument();
  });

  it("lists no decisions for a Geneva article, and asks for none", async () => {
    const fetch = backend({
      "/api/project/statutes/E%205%2010/62/?lang=fr": {
        body: {
          ...statuteFixture,
          sr: "E 5 10",
          act_abbr: "LPA",
          article: "62",
          heading: "Délai de recours",
          canton: "GE",
        },
      },
    });
    renderApp(routes.statute("E 5 10", "62", "fr"));
    expect(
      await screen.findByRole("heading", { level: 1 }),
    ).toHaveTextContent("Art. 62 LPA");
    expect(screen.getByText(/rsGE E 5 10/)).toBeInTheDocument();
    expect(
      screen.getByText(/n’existe pas encore pour les lois cantonales/),
    ).toBeInTheDocument();
    expect(
      fetchCalls(fetch).some((call) => call.includes("/cited-by/")),
    ).toBe(false);
  });

  it("shows another canton's article by its number, in its languages", async () => {
    const url = "https://www.belex.sites.be.ch/app/fr/texts_of_law/161.1";
    const fetch = backend({
      "/api/project/statutes/BE%20161.1/2/?lang=fr": {
        body: {
          ...statuteFixture,
          sr: "BE 161.1",
          act_abbr: "LOJM",
          act_title: "Loi sur l'organisation des autorités judiciaires",
          article: "2",
          heading: "Autorités judiciaires",
          url,
          canton: "BE",
        },
      },
    });
    renderApp(routes.statute("BE 161.1", "2", "fr"));
    expect(
      await screen.findByRole("heading", { level: 1 }),
    ).toHaveTextContent("Art. 2 LOJM");
    expect(screen.getByText(/^BE 161\.1/)).toBeInTheDocument();
    expect(screen.queryByText(/RS BE 161\.1|rsGE/)).toBeNull();
    expect(
      screen.getByRole("link", { name: /belex\.sites\.be\.ch/ }),
    ).toHaveAttribute("href", url);
    // Bern publishes in German too: the article can be read in it.
    expect(
      within(
        screen.getByRole("navigation", { name: "Langue de l’article" }),
      ).getByRole("link", { name: "de" }),
    ).toHaveAttribute("href", "/statute/BE%20161.1/2/?lang=de");
    expect(
      screen.getByText(/n’existe pas encore pour les lois cantonales/),
    ).toBeInTheDocument();
    expect(
      fetchCalls(fetch).some((call) => call.includes("/cited-by/")),
    ).toBe(false);
  });
});
