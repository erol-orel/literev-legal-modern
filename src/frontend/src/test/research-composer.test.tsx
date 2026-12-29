import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { QuestionComposer } from "@/components/research/question-composer";
import { ApiError } from "@/lib/api-client";
import { __setAppContextForTests, type Source } from "@/lib/context";
import { formatNumber } from "@/lib/utils";
import {
  fetchBody,
  fetchCalls,
  mockFetch,
  type MockReply,
} from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

const SOURCES: Source[] = [
  {
    value: "bundesgericht",
    label: "Tribunal fédéral (Bundesgericht)",
    level: "federal",
    canton: "CH",
    languages: ["fr", "de", "it"],
    available: true,
  },
  {
    value: "atf",
    label: "Tribunal fédéral — arrêts principaux (ATF)",
    level: "federal",
    canton: "CH",
    languages: ["fr", "de", "it"],
    available: true,
  },
  {
    value: "chambre_penale",
    label: "Chambre Penale",
    level: "cantonal",
    canton: "GE",
    languages: ["fr"],
    available: true,
  },
  {
    value: "vd_tc",
    label: "Vaud — Tribunal cantonal",
    level: "cantonal",
    canton: "VD",
    languages: ["fr"],
    available: true,
  },
  {
    value: "echr",
    label: "Cour européenne des droits de l'homme",
    level: "international",
    canton: "",
    languages: ["fr"],
    available: true,
  },
];

function renderComposer(
  props: Partial<Parameters<typeof QuestionComposer>[0]> = {},
) {
  const onSubmit = vi.fn();
  render(
    <TestProviders>
      <QuestionComposer
        onSubmit={onSubmit}
        submitting={false}
        error={null}
        {...props}
      />
    </TestProviders>,
  );
  return { onSubmit, textbox: screen.getByLabelText("Votre question juridique") };
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
    search: { sources: SOURCES },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const KEY_QUESTIONS = [
  {
    question: "La procédure pénale a-t-elle abouti à un classement ?",
    why: "L’indemnité suppose un classement ou un acquittement.",
  },
  {
    question: "Quel était votre revenu mensuel ?",
    why: "Il chiffre le dommage économique.",
  },
  { question: "Avez-vous déjà demandé une indemnité ?", why: "" },
];

const OWN_LIMIT =
  "You already have 3 research jobs in progress. Wait for one to finish before starting another.";

const INTAKE = "POST /api/project/research/intake/";

/** Answers the intake endpoint; the filters' source counts get nothing. */
function intakeBackend(reply: MockReply) {
  return mockFetch((url) =>
    url === "/api/project/research/intake/" ? reply : { body: [] },
  );
}

/** The calls to the intake endpoint, as `METHOD url` strings. */
const intakeCalls = (fetch: ReturnType<typeof mockFetch>) =>
  fetchCalls(fetch).filter((call) => call === INTAKE);

describe("QuestionComposer", () => {
  it("offers clickable example questions, including the indemnisation one", async () => {
    const user = userEvent.setup();
    const { textbox } = renderComposer();
    const example = screen.getByRole("button", {
      name: /indemnisation d'une prostituée qui a fait 4,5 mois de détention préventive/,
    });
    expect(
      screen.getAllByRole("button", { name: /^(fr|de|it) / }),
    ).toHaveLength(4);
    await user.click(example);
    expect(textbox).toHaveValue(
      "Éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de détention préventive",
    );
    expect(textbox).toHaveFocus();
  });

  it("validates the question on submit", async () => {
    const user = userEvent.setup();
    const { onSubmit, textbox } = renderComposer();
    await user.click(screen.getByRole("button", { name: "Lancer la recherche" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Saisissez d’abord votre question juridique.",
    );
    expect(textbox).toHaveAttribute("aria-invalid", "true");
    expect(onSubmit).not.toHaveBeenCalled();

    await user.type(textbox, "Bail ?");
    await user.click(screen.getByRole("button", { name: "Lancer la recherche" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      /au moins 10 caractères/,
    );

    await user.type(textbox, " Résiliation anticipée");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("submits with Ctrl+Enter and sends no filters when everything is selected", async () => {
    const user = userEvent.setup();
    const { onSubmit, textbox } = renderComposer();
    await user.type(textbox, "  Le bailleur peut-il résilier le bail ?  ");
    fireEvent.keyDown(textbox, { key: "Enter", ctrlKey: true });
    expect(onSubmit).toHaveBeenCalledWith({
      question: "Le bailleur peut-il résilier le bail ?",
      sources: [],
      languages: [],
      facts: [],
    });
  });

  it("submits with Cmd+Enter too", async () => {
    const user = userEvent.setup();
    const { onSubmit, textbox } = renderComposer();
    await user.type(textbox, "Délai de recours contre un classement");
    fireEvent.keyDown(textbox, { key: "Enter", metaKey: true });
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("groups sources by level and sends the selected subset", async () => {
    const user = userEvent.setup();
    const { onSubmit, textbox } = renderComposer();
    const toggle = screen.getByRole("button", { name: /Filtres/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveTextContent("Toutes les sources — FR · DE · IT");
    await user.click(toggle);

    // The same grouped picker as the search page: federal, cantonal by
    // canton, international.
    expect(
      screen.getByRole("region", { name: "Tribunaux fédéraux" }),
    ).toBeInTheDocument();
    const cantonal = screen.getByRole("region", { name: "Tribunaux cantonaux" });
    expect(
      within(cantonal).getByRole("button", { name: /Vaud \(VD\)/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Tribunaux internationaux" }),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux fédéraux" }),
    );
    await user.click(screen.getByRole("checkbox", { name: "Allemand" }));
    expect(toggle).toHaveTextContent("3 sur 5 sources — FR · IT");

    await user.type(
      textbox,
      "Quelle indemnité pour une détention injustifiée ?",
    );
    await user.click(screen.getByRole("button", { name: "Lancer la recherche" }));
    expect(onSubmit).toHaveBeenCalledWith({
      question: "Quelle indemnité pour une détention injustifiée ?",
      sources: ["chambre_penale", "vd_tc", "echr"],
      languages: ["fr", "it"],
      facts: [],
    });
  });

  it("never selects or sends courts that are not imported", async () => {
    __setAppContextForTests({
      search: {
        sources: SOURCES.map((source) =>
          source.value === "chambre_penale"
            ? { ...source, available: false }
            : source,
        ),
      },
    });
    const user = userEvent.setup();
    const { onSubmit, textbox } = renderComposer();
    const toggle = screen.getByRole("button", { name: /Filtres/ });
    expect(toggle).toHaveTextContent("Toutes les sources — FR · DE · IT");
    await user.click(toggle);
    expect(
      screen.getByText(/4 sur 4 sources sélectionnées/),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux fédéraux" }),
    );
    expect(toggle).toHaveTextContent("2 sur 4 sources");

    await user.type(
      textbox,
      "Quelle indemnité pour une détention injustifiée ?",
    );
    await user.click(screen.getByRole("button", { name: "Lancer la recherche" }));
    expect(onSubmit).toHaveBeenCalledWith({
      question: "Quelle indemnité pour une détention injustifiée ?",
      sources: ["vd_tc", "echr"],
      languages: [],
      facts: [],
    });
  });

  it("refuses to search with no language selected", async () => {
    const user = userEvent.setup();
    const { onSubmit, textbox } = renderComposer();
    await user.click(screen.getByRole("button", { name: /Filtres/ }));
    for (const name of ["Français", "Allemand", "Italien"]) {
      await user.click(screen.getByRole("checkbox", { name }));
    }
    await user.type(
      textbox,
      "Quelle indemnité pour une détention injustifiée ?",
    );
    await user.click(screen.getByRole("button", { name: "Lancer la recherche" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Choisissez au moins une langue de recherche.",
    );
    expect(onSubmit).not.toHaveBeenCalled();
    await user.click(screen.getByRole("checkbox", { name: "Français" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("pre-fills the question and shows server errors", () => {
    renderComposer({
      initialQuestion: "Question reprise",
      error: new ApiError(
        429,
        [OWN_LIMIT],
        { detail: OWN_LIMIT },
      ),
    });
    expect(screen.getByLabelText("Votre question juridique")).toHaveValue(
      "Question reprise",
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Vous avez déjà 3 recherches en cours. Attendez que l’une se termine avant d’en lancer une autre.",
    );
  });

  it("never shows a raw HTML error page", () => {
    renderComposer({
      error: new ApiError(
        502,
        ["<html><body><h1>502 Bad Gateway</h1></body></html>"],
        "<html><body><h1>502 Bad Gateway</h1></body></html>",
      ),
    });
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(
      /serveur ne répond pas pour le moment \(erreur 502\)/,
    );
    expect(alert).not.toHaveTextContent("<h1>");
  });

  it("clears a server error as soon as the question changes", async () => {
    const user = userEvent.setup();
    const onEdit = vi.fn();
    const { textbox } = renderComposer({
      onEdit,
      error: new ApiError(400, ["Invalid."], { question: ["Invalid."] }),
    });
    await user.type(textbox, "a");
    expect(onEdit).toHaveBeenCalled();
  });

  it("counts characters like the server and blocks questions over 2,000", async () => {
    const user = userEvent.setup();
    const { onSubmit, textbox } = renderComposer();
    // Runs of spaces count once, as on the server.
    fireEvent.change(textbox, { target: { value: "Bail   à   loyer ?" } });
    expect(
      screen.getByText(`14 / ${formatNumber(2000)} caractères`),
    ).toBeInTheDocument();

    fireEvent.change(textbox, { target: { value: "x".repeat(2001) } });
    expect(
      screen.getByText(
        `${formatNumber(2001)} / ${formatNumber(2000)} caractères`,
      ),
    ).toHaveClass("text-destructive-text");
    await user.click(
      screen.getByRole("button", { name: "Lancer la recherche" }),
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      `Limitez la question à ${formatNumber(2000)} caractères (actuellement ${formatNumber(2001)}).`,
    );
    expect(onSubmit).not.toHaveBeenCalled();

    // 2,000 characters plus surrounding and repeated whitespace is accepted.
    fireEvent.change(textbox, {
      target: { value: `  ${"y".repeat(1000)}    ${"z".repeat(999)}  ` },
    });
    await user.click(screen.getByRole("button", { name: "Lancer la recherche" }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("disables the submit button while starting", () => {
    renderComposer({ submitting: true });
    expect(screen.getByRole("button", { name: /Lancement…/ })).toBeDisabled();
  });

  it("asks the key facts first and sends only the answers given", async () => {
    const user = userEvent.setup();
    const fetch = intakeBackend({ body: { questions: KEY_QUESTIONS } });
    const { onSubmit, textbox } = renderComposer();
    await user.type(textbox, "Indemnisation après 4,5 mois de détention ?");
    await user.click(
      screen.getByRole("button", { name: "Préciser les faits" }),
    );

    const first = await screen.findByLabelText(
      "1. La procédure pénale a-t-elle abouti à un classement ?",
    );
    expect(intakeCalls(fetch)).toEqual([INTAKE]);
    expect(fetchBody(fetch, fetchCalls(fetch).indexOf(INTAKE))).toEqual({
      question: "Indemnisation après 4,5 mois de détention ?",
    });
    await waitFor(() => expect(first).toHaveFocus());
    expect(first).toHaveAccessibleDescription(
      "L’indemnité suppose un classement ou un acquittement.",
    );
    expect(
      screen.getByRole("heading", { name: "Questions clés" }),
    ).toBeInTheDocument();

    // Enter moves on to the next answer; it never starts a paid research.
    await user.type(first, "Oui, classement en mars 2026{Enter}");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(
      screen.getByLabelText("2. Quel était votre revenu mensuel ?"),
    ).toHaveFocus();
    await user.type(
      screen.getByLabelText("3. Avez-vous déjà demandé une indemnité ?"),
      "  Non  ",
    );
    await user.click(
      screen.getByRole("button", {
        name: "Lancer la recherche avec ces faits",
      }),
    );
    expect(onSubmit).toHaveBeenCalledWith({
      question: "Indemnisation après 4,5 mois de détention ?",
      sources: [],
      languages: [],
      facts: [
        {
          question: "La procédure pénale a-t-elle abouti à un classement ?",
          answer: "Oui, classement en mars 2026",
        },
        {
          question: "Avez-vous déjà demandé une indemnité ?",
          answer: "Non",
        },
      ],
    });
  });

  it("still runs on the one sentence when the questions are removed", async () => {
    const user = userEvent.setup();
    intakeBackend({ body: { questions: KEY_QUESTIONS } });
    const { onSubmit, textbox } = renderComposer();
    await user.type(textbox, "Indemnisation après 4,5 mois de détention ?");
    await user.click(
      screen.getByRole("button", { name: "Préciser les faits" }),
    );
    await user.type(
      await screen.findByLabelText(
        "1. La procédure pénale a-t-elle abouti à un classement ?",
      ),
      "Oui",
    );
    await user.click(
      screen.getByRole("button", { name: "Retirer les questions" }),
    );
    expect(screen.queryByText("Questions clés")).not.toBeInTheDocument();
    expect(textbox).toHaveFocus();
    await user.click(
      screen.getByRole("button", { name: "Lancer la recherche" }),
    );
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ facts: [] }),
    );
  });

  it("checks the question before asking for key facts", async () => {
    const user = userEvent.setup();
    const fetch = intakeBackend({ body: { questions: KEY_QUESTIONS } });
    renderComposer();
    await user.click(
      screen.getByRole("button", { name: "Préciser les faits" }),
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Saisissez d’abord votre question juridique.",
    );
    expect(intakeCalls(fetch)).toEqual([]);
  });

  it("says when the key questions could not be prepared", async () => {
    const user = userEvent.setup();
    intakeBackend({ status: 502, body: { detail: "upstream" } });
    const { onSubmit, textbox } = renderComposer();
    await user.type(textbox, "Indemnisation après 4,5 mois de détention ?");
    await user.click(
      screen.getByRole("button", { name: "Préciser les faits" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Les questions clés n’ont pas pu être préparées.",
    );
    await user.type(textbox, " Genève");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Lancer la recherche" }),
    );
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });
});
