import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/app/app";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { assignLocation } from "@/lib/navigation";
import { mockFetch } from "@/test/mock-fetch";
import { researchSummariesFixture } from "@/test/fixtures/research-memo";
import { TestProviders } from "@/test/research-test-utils";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/research/",
}));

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

/** Lower case without accents, as the server compares. */
const fold = (text: string) =>
  text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

/** The research list endpoint, filtered by `?q=` like the server. */
function researchList() {
  return mockFetch((url) => {
    const [path, search = ""] = url.split("?");
    if (path !== "/api/project/research/") {
      return { status: 599, body: { detail: `Unexpected ${url}` } };
    }
    const q = fold(new URLSearchParams(search).get("q") ?? "");
    const results = researchSummariesFixture.filter((entry) =>
      fold(`${entry.title} ${entry.question}`).includes(q),
    );
    return { body: { count: results.length, next: null, active: 0, results } };
  });
}

async function openPalette(user: ReturnType<typeof userEvent.setup>) {
  await screen.findByRole("heading", { name: "Legal research" });
  await user.keyboard("{Control>}k{/Control}");
  const dialog = await screen.findByRole("dialog", {
    name: "Command palette",
  });
  const input = within(dialog).getByRole("combobox", {
    name: "Search pages and research, or ask a question",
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
    const listbox = within(dialog).getByRole("listbox", { name: "Results" });
    expect(input).toHaveAttribute("aria-controls", listbox.id);
    for (const name of ["Go to", "Actions"]) {
      expect(within(listbox).getByRole("group", { name })).toBeInTheDocument();
    }
    const pages = within(listbox).getByRole("group", { name: "Go to" });
    expect(
      within(pages)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      expect.stringContaining("Research"),
      expect.stringContaining("New project"),
      expect.stringContaining("Running"),
      expect.stringContaining("Projects"),
      expect.stringContaining("Source coverage"),
      expect.stringContaining("Account"),
    ]);
    const recent = await within(listbox).findByRole("group", {
      name: "Recent research",
    });
    expect(
      within(recent).getByRole("option", {
        name: /Indemnisation pour 4,5 mois de détention provisoire/,
      }),
    ).toHaveTextContent("Completed");
    expect(
      within(listbox).getByRole("option", { name: "Switch to dark theme" }),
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
      await screen.findByRole("button", { name: "Open the command palette" }),
    );
    expect(
      await screen.findByRole("dialog", { name: "Command palette" }),
    ).toBeInTheDocument();
  });

  it("filters as you type, ignoring accents, and moves with the arrow keys", async () => {
    const user = userEvent.setup();
    researchList();
    renderApp();
    const { dialog, input } = await openPalette(user);

    await user.type(input, "runn");
    const listbox = within(dialog).getByRole("listbox");
    const options = within(listbox).getAllByRole("option");
    // The page, then "Ask: …" (always offered for typed text).
    expect(options.map((option) => option.textContent)).toEqual([
      expect.stringContaining("Running"),
      expect.stringContaining("Ask: “runn”"),
    ]);
    expect(activeOption(input)).toHaveTextContent("Running");
    expect(activeOption(input)).toHaveAttribute("aria-selected", "true");

    await user.keyboard("{ArrowDown}");
    expect(activeOption(input)).toHaveTextContent("Ask: “runn”");
    await user.keyboard("{ArrowDown}");
    // Wraps around to the first option.
    expect(activeOption(input)).toHaveTextContent("Running");
    await user.keyboard("{ArrowUp}");
    expect(activeOption(input)).toHaveTextContent("Ask: “runn”");
    await user.keyboard("{ArrowUp}");

    await user.keyboard("{Enter}");
    await waitFor(() => expect(location()).toBe("/running/"));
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
      name: /Ask: “Délai de résiliation du bail”/,
    });
    expect(activeOption(input)).toBe(ask);

    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(location()).toBe(
        `/research/?${new URLSearchParams({
          q: "Délai de résiliation du bail",
        }).toString()}`,
      ),
    );
    // Already on the research page: the composer takes the new question.
    expect(
      await screen.findByLabelText("Your legal question"),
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
    await waitFor(() => expect(location()).toBe("/research/11/"), {
      timeout: 5000,
    });
  }, 15_000);

  it("switches the theme", async () => {
    const user = userEvent.setup();
    researchList();
    renderApp();
    const { input } = await openPalette(user);
    await user.type(input, "dark");
    expect(activeOption(input)).toHaveTextContent("Switch to dark theme");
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
    expect(activeOption(input)).toHaveTextContent("Account");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(location()).toBe("/accounts/"));
    expect(assignLocation).not.toHaveBeenCalled();
  });
});
