/* What the composer keeps: facts, courts, languages, and what it refuses. */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/app/app";
import { QuestionComposer } from "@/components/research/question-composer";
import { ThemeProvider } from "@/hooks/use-theme";
import { readDraft } from "@/lib/composer-draft";
import { __setAppContextForTests } from "@/lib/context";
import { assignLocation } from "@/lib/navigation";
import { createQueryClient } from "@/lib/query";
import { withProjectLists } from "@/test/fixtures/projects";
import {
  researchFixture,
  researchSummariesFixture,
} from "@/test/fixtures/research-memo";
import { SOURCES } from "@/test/fixtures/sources";
import {
  fetchBody,
  fetchCalls,
  mockFetch,
  type MockReply,
} from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/dossiers/new/",
}));

const QUESTION = "Licenciement abusif, quelle indemnité ?";
const CREATE = "POST /api/project/research/";

const renderApp = (path: string) =>
  render(
    <ThemeProvider>
      <TestProviders initialEntry={path} client={createQueryClient()}>
        <App />
      </TestProviders>
    </ThemeProvider>,
  );

/** A failed research 12, and `created` for the next one. */
const backend = (created: MockReply, active = 0) =>
  withProjectLists((url, init) => {
    if (init?.method === "POST") return created;
    if (url === "/api/project/research/12/") {
      return {
        body: researchFixture({
          question: QUESTION,
          status: "failed",
          result: null,
          parent: 9,
          facts: [{ question: "Durée du contrat ?", answer: "11 ans" }],
          options: {
            sources: [SOURCES[0].value],
            languages: ["fr"],
            read: [],
            exclude: [],
          },
        }),
      };
    }
    if (url.startsWith("/api/project/research/?")) {
      return {
        body: {
          count: 1,
          next: null,
          active,
          results: active
            ? [{ ...researchSummariesFixture[0], id: 77, status: "running" }]
            : [],
        },
      };
    }
    return { body: researchFixture({ id: 13 }) };
  });

beforeEach(() => {
  window.sessionStorage.clear();
  vi.mocked(assignLocation).mockClear();
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
    search: { sources: SOURCES } as never,
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("editing the question of a research", () => {
  it("keeps its facts, courts, languages and parent", async () => {
    const user = userEvent.setup();
    const fetch = mockFetch(
      backend({
        status: 201,
        body: researchFixture({ id: 13, status: "pending", result: null }),
      }),
    );
    renderApp("/dossiers/12/");
    await user.click(
      (await screen.findAllByRole("link", { name: /Modifier la question/ }))[0],
    );
    expect(await screen.findByLabelText("1. Durée du contrat ?")).toHaveValue(
      "11 ans",
    );
    expect(screen.getByText(/Cette question fait suite à/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Lancer la recherche" }));
    await waitFor(() => expect(fetchCalls(fetch)).toContain(CREATE));
    expect(fetchBody(fetch, fetchCalls(fetch).indexOf(CREATE))).toEqual({
      question: QUESTION,
      facts: [{ question: "Durée du contrat ?", answer: "11 ans" }],
      sources: [SOURCES[0].value],
      languages: ["fr"],
      parent: 9,
    });
  });

  it("comes back with them after signing in again", async () => {
    const user = userEvent.setup();
    mockFetch(backend({ status: 403, body: { detail: "Not signed in." } }));
    renderApp("/dossiers/12/");
    await user.click(
      (await screen.findAllByRole("link", { name: /Modifier la question/ }))[0],
    );
    await user.click(
      await screen.findByRole("button", { name: "Lancer la recherche" }),
    );
    await waitFor(() => expect(assignLocation).toHaveBeenCalled());
    expect(readDraft(QUESTION, null)).toMatchObject({
      facts: [{ answer: "11 ans" }],
      parent: 9,
    });
    // Another question starts from nothing.
    expect(readDraft("Autre question juridique ?", null)).toBeNull();
  });
});

describe("the key questions", () => {
  const setup = (questions: unknown[], intake: MockReply = { body: { questions } }) => {
    mockFetch((url) => (url.endsWith("/intake/") ? intake : { body: [] }));
    const onSubmit = vi.fn();
    render(
      <TestProviders>
        <QuestionComposer
          initialQuestion={QUESTION}
          onSubmit={onSubmit}
          submitting={false}
          error={null}
        />
      </TestProviders>,
    );
    return { onSubmit, user: userEvent.setup() };
  };
  const clarify = { name: "Préciser les faits" };

  it("keep the answers given when they are asked again", async () => {
    const { user } = setup([
      { question: "Salaire mensuel ?", why: "" },
      { question: "Date du congé ?", why: "" },
    ]);
    await user.click(screen.getByRole("button", clarify));
    await user.type(
      await screen.findByLabelText("2. Date du congé ?"),
      "2 mars 2026",
    );
    await user.click(screen.getByRole("button", clarify));
    expect(await screen.findByLabelText("1. Date du congé ?")).toHaveValue(
      "2 mars 2026",
    );
    expect(screen.getByLabelText("2. Salaire mensuel ?")).toHaveValue("");
  });

  it("go when an example replaces the question", async () => {
    const { user, onSubmit } = setup([
      { question: "Salaire mensuel ?", why: "" },
    ]);
    await user.click(screen.getByRole("button", clarify));
    await user.type(await screen.findByLabelText("1. Salaire mensuel ?"), "7500");
    await user.click(screen.getByRole("button", { name: /locataire genevois/ }));
    await user.click(screen.getByRole("button", { name: "Lancer la recherche" }));
    expect(onSubmit.mock.calls[0][0].facts).toEqual([]);
  });

  it("are flagged once the question they were asked for has changed", async () => {
    const { user } = setup([{ question: "Salaire mensuel ?", why: "" }]);
    await user.click(screen.getByRole("button", clarify));
    await screen.findByLabelText("1. Salaire mensuel ?");
    const flag = /Votre question a changé depuis/;
    expect(screen.queryByText(flag)).toBeNull();
    await user.type(screen.getByLabelText("Votre question juridique"), " Et ?");
    expect(screen.getByText(flag)).toBeInTheDocument();
  });

  it("leave no alert behind once the research is started", async () => {
    const { user } = setup([], { status: 502, body: {} });
    await user.click(screen.getByRole("button", clarify));
    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: "Lancer la recherche" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });
});

describe("a research that does not start", () => {
  it("says so in French, with a link to the one already running", async () => {
    const user = userEvent.setup();
    mockFetch(
      backend(
        {
          status: 429,
          body: {
            detail:
              "You already have 1 research job in progress. Wait for one to finish before starting another.",
          },
        },
        1,
      ),
    );
    renderApp(`/dossiers/new/?q=${encodeURIComponent(QUESTION)}`);
    await user.click(
      await screen.findByRole("button", { name: "Lancer la recherche" }),
    );
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Vous avez déjà 1 recherche en cours.");
    expect(alert).not.toHaveTextContent("already");
    expect(
      await screen.findByRole("link", { name: "Ouvrir la recherche en cours" }),
    ).toHaveAttribute("href", "/dossiers/77/");
  });

  it("fails at once when offline, instead of waiting in silence", () => {
    expect(createQueryClient().getDefaultOptions().mutations?.networkMode).toBe(
      "always",
    );
  });
});
