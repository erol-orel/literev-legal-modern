import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useNavigate } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { __setAppContextForTests } from "@/lib/context";
import { LARGE_SELECTION, SearchPage } from "@/pages/search-page";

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
      search: { sources: SOURCES },
    });
  });

  afterEach(() => {
    __setAppContextForTests(null);
  });

  it("seeds the natural-language question from ?q=", () => {
    const question =
      "éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de détention préventive";
    renderPage(`/search/?q=${encodeURIComponent(question)}`);
    expect(screen.getByLabelText("Question en langage courant")).toHaveValue(
      question,
    );
  });

  it("leaves the question empty without ?q=", () => {
    renderPage("/search/?other=1");
    expect(screen.getByLabelText("Question en langage courant")).toHaveValue("");
  });

  it("never overwrites what the user typed afterwards", async () => {
    const user = userEvent.setup();
    renderPage("/search/?q=indemnisation");
    const field = screen.getByLabelText("Question en langage courant");
    await user.type(field, " pour détention");
    await user.click(screen.getByRole("button", { name: "navigate" }));
    expect(field).toHaveValue("indemnisation pour détention");
  });
});

describe("SearchPage sources", () => {
  beforeEach(() => {
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "lawyer@example.com" },
      search: { sources: SOURCES },
    });
  });

  afterEach(() => {
    __setAppContextForTests(null);
    vi.unstubAllGlobals();
  });

  it("lists the sources from the Django context, none selected", () => {
    renderPage();
    // Collapsed canton lists are rendered but hidden.
    expect(
      screen.getByRole("checkbox", {
        name: "Chambre Administrative",
        hidden: true,
      }),
    ).not.toBeChecked();
    expect(
      screen.getByRole("checkbox", {
        name: "Tribunal fédéral (Bundesgericht)",
      }),
    ).not.toBeChecked();
    expect(screen.getByText("0 sur 9 sources sélectionnées")).toBeInTheDocument();
  });

  it("sends every selected source to the preview", async () => {
    const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body ?? "{}"));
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

    await user.type(screen.getByLabelText("Nom du projet"), "Détention");
    await user.type(screen.getByLabelText("Requête booléenne"), '"429 CPP"');
    await user.click(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux fédéraux" }),
    );
    await user.click(screen.getByRole("button", { name: "Évaluer" }));

    const previews = fetchMock.mock.calls.filter(
      ([url]) => url === "/api/project/search/preview/",
    );
    expect(previews).toHaveLength(1);
    const [, init] = previews[0];
    expect(JSON.parse(String(init?.body)).selected_indices).toEqual([
      "bundesgericht",
      "atf",
    ]);
    const sourcesRow = (
      await screen.findByText("Sources", { selector: "dt" })
    ).closest("div");
    expect(sourcesRow).not.toBeNull();
    expect(
      within(sourcesRow as HTMLElement).getByText(
        "Tribunal fédéral (Bundesgericht), Tribunal fédéral — arrêts principaux (ATF)",
      ),
    ).toBeInTheDocument();
  });

  it("cannot evaluate without a source", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(screen.getByLabelText("Nom du projet"), "Détention");
    await user.type(screen.getByLabelText("Requête booléenne"), '"429 CPP"');
    expect(screen.getByRole("button", { name: "Évaluer" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /^Genève \(GE\)/ }));
    await user.click(
      screen.getByRole("checkbox", { name: "Chambre Administrative" }),
    );
    expect(screen.getByRole("button", { name: "Évaluer" })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Effacer" }));
    expect(screen.getByRole("button", { name: "Évaluer" })).toBeDisabled();
  });

  it.each([
    [LARGE_SELECTION + 1, true],
    [LARGE_SELECTION, false],
  ])(
    "warns before launching a project over %i decisions: %s",
    async (total, warned) => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async (_url: string, init?: RequestInit) => {
          const body = JSON.parse(String(init?.body ?? "{}"));
          return new Response(
            JSON.stringify({
              ...body,
              total_documents: total,
              clustering_min_documents: 20,
              can_cluster: true,
              can_continue: true,
            }),
            { status: 200 },
          );
        }),
      );
      const user = userEvent.setup();
      renderPage();
      await user.type(screen.getByLabelText("Nom du projet"), "Détention");
      await user.type(screen.getByLabelText("Requête booléenne"), '"429 CPP"');
      await user.click(
        screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux fédéraux" }),
      );
      await user.click(screen.getByRole("button", { name: "Créer le projet" }));
      const dialog = await screen.findByRole("dialog");
      expect(within(dialog).queryByText("Sélection très étendue") !== null).toBe(
        warned,
      );
      expect(screen.queryAllByText("Sélection très étendue").length).toBe(
        warned ? 2 : 0,
      );
    },
  );
});

describe("SearchPage Boolean query generation", () => {
  beforeEach(() => {
    __setAppContextForTests({
      user: { isAuthenticated: true, email: "lawyer@example.com" },
      search: { sources: SOURCES },
    });
  });

  afterEach(() => {
    __setAppContextForTests(null);
    vi.unstubAllGlobals();
  });

  function stubConversion(languages: string[]) {
    const fetchMock = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response(
          JSON.stringify({
            query: "(indemnisation OR Entschädigung) AND Untersuchungshaft",
            languages,
          }),
          { status: 200 },
        ),
    );
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  async function selectGenevaChamber(
    user: ReturnType<typeof userEvent.setup>,
  ) {
    await user.click(screen.getByRole("button", { name: /^Genève \(GE\)/ }));
    await user.click(screen.getByRole("checkbox", { name: "Chambre Penale" }));
  }

  it("asks for the sources before generating", async () => {
    const user = userEvent.setup();
    renderPage("/search/?q=indemnisation");
    const generate = screen.getByRole("button", {
      name: "Générer la requête booléenne",
    });
    expect(generate).toBeDisabled();
    expect(screen.getByText(/Choisissez d’abord les sources : la requête booléenne est rédigée dans les langues de leurs décisions\./)).toBeInTheDocument();
    await selectGenevaChamber(user);
    expect(generate).toBeEnabled();
  });

  it("sends the selected sources and names the query's languages", async () => {
    const fetchMock = stubConversion(["fr", "de", "it"]);
    const user = userEvent.setup();
    renderPage("/search/?q=indemnisation");
    await user.click(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux fédéraux" }),
    );
    await user.click(
      screen.getByRole("button", { name: "Générer la requête booléenne" }),
    );

    expect(
      await screen.findByText(
        "Termes en français, allemand et italien, les langues des sources sélectionnées.",
      ),
    ).toBeInTheDocument();
    // The source picker asks for the sources' freshness on its own.
    const conversion = fetchMock.mock.calls.find(
      ([url]) => String(url) === "/api/project/search/convert-query/",
    );
    expect(conversion).toBeDefined();
    const [, init] = conversion ?? [];
    expect(JSON.parse(String(init?.body))).toEqual({
      natural_language_query: "indemnisation",
      selected_indices: ["bundesgericht", "atf"],
    });
    expect(screen.getByLabelText("Requête booléenne")).toHaveValue(
      "(indemnisation OR Entschädigung) AND Untersuchungshaft",
    );
  });

  it("flags languages of sources added after generating", async () => {
    stubConversion(["fr"]);
    const user = userEvent.setup();
    renderPage("/search/?q=indemnisation");
    await selectGenevaChamber(user);
    await user.click(
      screen.getByRole("button", { name: "Générer la requête booléenne" }),
    );
    expect(
      await screen.findByText(
        "Termes en français, les langues des sources sélectionnées.",
      ),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux fédéraux" }),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Les sources sélectionnées rendent aussi des décisions en allemand et italien. Générez à nouveau la requête pour ajouter des termes en allemand et italien.",
    );
  });

  it("drops the language note after a manual edit or without sources", async () => {
    stubConversion(["fr"]);
    const user = userEvent.setup();
    renderPage("/search/?q=indemnisation");
    await selectGenevaChamber(user);
    await user.click(
      screen.getByRole("button", { name: "Générer la requête booléenne" }),
    );
    const note = "Termes en français, les langues des sources sélectionnées.";
    expect(await screen.findByText(note)).toBeInTheDocument();

    // Deselecting every source hides it.
    await user.click(screen.getByRole("checkbox", { name: "Chambre Penale" }));
    expect(screen.queryByText(note)).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Chambre Penale" }));
    expect(screen.getByText(note)).toBeInTheDocument();

    // Editing the query by hand hides it for good.
    await user.type(screen.getByLabelText("Requête booléenne"), " AND bail");
    expect(screen.queryByText(note)).not.toBeInTheDocument();
  });
});
