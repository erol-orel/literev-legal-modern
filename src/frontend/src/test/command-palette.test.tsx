import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/app/app";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { assignLocation } from "@/lib/navigation";
import { mockFetch } from "@/test/mock-fetch";
import { withProjectLists } from "@/test/fixtures/projects";
import { researchSummariesFixture } from "@/test/fixtures/research-memo";
import { TestProviders } from "@/test/research-test-utils";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/dossiers/",
}));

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

/** Lower case without accents, as the server compares. */
const fold = (text: string) =>
  text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

/** The research list endpoint, filtered by `?q=` like the server. */
function researchList() {
  return mockFetch(
    withProjectLists((url) => {
      const [path, search = ""] = url.split("?");
      if (path !== "/api/project/research/") {
        return { status: 599, body: { detail: `Unexpected ${url}` } };
      }
      const q = fold(new URLSearchParams(search).get("q") ?? "");
      const results = researchSummariesFixture.filter((entry) =>
        fold(`${entry.title} ${entry.question}`).includes(q),
      );
      return {
        body: { count: results.length, next: null, active: 0, results },
      };
    }),
  );
}

async function openPalette(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByRole("heading", { level: 1, name: "Dossiers" });
  await user.keyboard("{Control>}k{/Control}");
  const dialog = await screen.findByRole("dialog", {
    name: "Palette de commandes",
  });
  const input = within(dialog).getByRole("combobox", {
    name: "Rechercher des pages et des recherches, ou poser une question",
  });
  return { dialog, input };
}

/** The option the combobox points at. */
function activeOption(input: HTMLElement): HTMLElement {
  const id = input.getAttribute("aria-activedescendant");
  expect(id).toBeTruthy();
  return document.getElementById(id as string) as HTMLElement;
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
  vi.mocked(assignLocation).mockClear();
  document.documentElement.classList.remove("dark");
  try {
    window.localStorage.clear();
  } catch {
    // Storage unavailable: nothing to reset.
  }
});

afterEach(() => {
  vi.unstubAllGlobals();
  __setAppContextForTests(null);
});

describe("CommandPalette", () => {
  it("opens with Ctrl+K, lists pages, actions and recent research, and closes with Escape", async () => {
    const user = userEvent.setup();
    researchList();
    renderApp();
    const { dialog, input } = await openPalette(user);

    expect(input).toHaveFocus();
    expect(input).toHaveAttribute("aria-expanded", "true");
    const listbox = within(dialog).getByRole("listbox", { name: "Résultats" });
    expect(input).toHaveAttribute("aria-controls", listbox.id);
    for (const name of ["Aller à", "Actions"]) {
      expect(within(listbox).getByRole("group", { name })).toBeInTheDocument();
    }
    const pages = within(listbox).getByRole("group", { name: "Aller à" });
    expect(
      within(pages)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      expect.stringContaining("Dossiers"),
      expect.stringContaining("Nouveau dossier"),
      expect.stringContaining("Couverture des sources"),
      expect.stringContaining("Compte"),
    ]);
    const recent = await within(listbox).findByRole("group", {
      name: "Dossiers récents",
    });
    expect(
      within(recent).getByRole("option", {
        name: /Indemnisation pour 4,5 mois de détention provisoire/,
      }),
    ).toHaveTextContent("Terminée");
    expect(
      within(listbox).getByRole("option", { name: "Passer au thème sombre" }),
    ).toBeInTheDocument();

    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("opens from the top bar button too", async () => {
    const user = userEvent.setup();
    researchList();
    renderApp();
    await user.click(
      await screen.findByRole("button", { name: /^Rechercher un dossier/ }),
    );
    expect(
      await screen.findByRole("dialog", { name: "Palette de commandes" }),
    ).toBeInTheDocument();
  });

  it("filters as you type, ignoring accents, and moves with the arrow keys", async () => {
    const user = userEvent.setup();
    researchList();
    renderApp();
    const { dialog, input } = await openPalette(user);

    await user.type(input, "couverture");
    const listbox = within(dialog).getByRole("listbox");
    const options = within(listbox).getAllByRole("option");
    // The page, then "Ask: …" (always offered for typed text).
    expect(options.map((option) => option.textContent)).toEqual([
      expect.stringContaining("Couverture des sources"),
      expect.stringContaining("Demander : « couverture »"),
    ]);
    expect(activeOption(input)).toHaveTextContent("Couverture des sources");
    expect(activeOption(input)).toHaveAttribute("aria-selected", "true");

    await user.keyboard("{ArrowDown}");
    expect(activeOption(input)).toHaveTextContent("Demander : « couverture »");
    await user.keyboard("{ArrowDown}");
    // Wraps around to the first option.
    expect(activeOption(input)).toHaveTextContent("Couverture des sources");
    await user.keyboard("{ArrowUp}");
    expect(activeOption(input)).toHaveTextContent("Demander : « couverture »");
    await user.keyboard("{ArrowUp}");

    await user.keyboard("{Enter}");
    await waitFor(() => expect(location()).toBe("/coverage/"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("asks the typed question: the composer opens pre-filled", async () => {
    const user = userEvent.setup();
    researchList();
    renderApp();
    const { dialog, input } = await openPalette(user);
    // Typed with accents, matched without: nothing but "Ask" matches.
    await user.type(input, "Délai de résiliation du bail");
    const ask = within(dialog).getByRole("option", {
      name: /Demander : « Délai de résiliation du bail »/,
    });
    expect(activeOption(input)).toBe(ask);

    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(location()).toBe(
        `/dossiers/new/?${new URLSearchParams({
          q: "Délai de résiliation du bail",
        }).toString()}`,
      ),
    );
    // The new dossier page opens with the question in its composer.
    expect(
      await screen.findByLabelText("Votre question juridique"),
    ).toHaveValue("Délai de résiliation du bail");
  });

  it("opens a recent research and finds older ones through the server", async () => {
    const user = userEvent.setup();
    const fetch = researchList();
    renderApp();
    const { dialog, input } = await openPalette(user);

    await user.type(input, "conge");
    // Matched by its question, accents ignored; the server is asked too.
    expect(
      await within(dialog).findByRole("option", {
        name: /Délai pour contester un congé de bail à Genève/,
      }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        fetch.mock.calls.some(([url]) => String(url).includes("q=conge")),
      ).toBe(true),
    );
    await user.click(
      within(dialog).getByRole("option", { name: /Délai pour contester/ }),
    );
    // The memo page is a lazily loaded chunk: give it time to arrive.
    await waitFor(() => expect(location()).toBe("/dossiers/11/"), {
      timeout: 5000,
    });
  }, 15_000);

  it("switches the theme", async () => {
    const user = userEvent.setup();
    researchList();
    renderApp();
    const { input } = await openPalette(user);
    await user.type(input, "dark");
    expect(activeOption(input)).toHaveTextContent("Passer au thème sombre");
    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(document.documentElement).toHaveClass("dark"),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens the account page for two-factor authentication", async () => {
    const user = userEvent.setup();
    researchList();
    renderApp();
    const { input } = await openPalette(user);
    await user.type(input, "2fa");
    expect(activeOption(input)).toHaveTextContent("Compte");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(location()).toBe("/accounts/"));
    expect(assignLocation).not.toHaveBeenCalled();
  });

  it("opens the decision a citation names, before anything else", async () => {
    const user = userEvent.setup();
    const list = researchList();
    const asked: string[] = [];
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) => {
      if (!url.startsWith("/api/project/decisions/lookup/")) {
        return list(url, init);
      }
      asked.push(new URL(url, "http://x").searchParams.get("q") ?? "");
      return Promise.resolve(
        new Response(
          JSON.stringify({
            results: [
              {
                source: "atf",
                record_key: "CH_BGE_006_BGE-143-IV-339_2017",
                citation: "ATF 143 IV 339",
                court: "Tribunal fédéral",
                decision_date: "2017-09-01",
                title: "Détention injustifiée",
              },
            ],
          }),
        ),
      );
    });
    renderApp();
    const { input } = await openPalette(user);
    await user.type(input, "ATF 143 IV 339");
    await waitFor(() =>
      expect(activeOption(input)).toHaveTextContent(
        "Ouvrir ATF 143 IV 339 — Tribunal fédéral, 1er sept. 2017",
      ),
    );
    // Asked once typing pauses, not at each key.
    expect(asked.length).toBeLessThan(4);
    expect(asked.at(-1)).toBe("ATF 143 IV 339");
    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(location()).toBe("/decision/atf/CH_BGE_006_BGE-143-IV-339_2017/"),
    );
  });

  it("offers the statute page for an article, and asks no decision", async () => {
    const user = userEvent.setup();
    const list = researchList();
    renderApp();
    const { input } = await openPalette(user);
    await user.type(input, "art. 336a CO");
    expect(activeOption(input)).toHaveTextContent("Ouvrir l’art. 336a CO");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(location()).toBe("/statute/CO/336a/"));
    expect(
      list.mock.calls.some(([url]) => String(url).includes("/lookup/")),
    ).toBe(false);
  });
});
