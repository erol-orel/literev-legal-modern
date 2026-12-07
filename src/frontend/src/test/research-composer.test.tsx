import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { QuestionComposer } from "@/components/research/question-composer";
import { ApiError } from "@/lib/api-client";
import { __setAppContextForTests, type Source } from "@/lib/context";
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
  return { onSubmit, textbox: screen.getByLabelText("Your legal question") };
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
    search: { clusteringMinDocuments: 20, sources: SOURCES },
  });
});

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
    await user.click(screen.getByRole("button", { name: "Start research" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Type your legal question first.",
    );
    expect(textbox).toHaveAttribute("aria-invalid", "true");
    expect(onSubmit).not.toHaveBeenCalled();

    await user.type(textbox, "Bail ?");
    await user.click(screen.getByRole("button", { name: "Start research" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      /at least 10 characters/,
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
    const toggle = screen.getByRole("button", { name: /Filters/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveTextContent("All sources — FR · DE · IT");
    await user.click(toggle);

    // The same grouped picker as the search page: federal, cantonal by
    // canton, international.
    expect(
      screen.getByRole("region", { name: "Federal courts" }),
    ).toBeInTheDocument();
    const cantonal = screen.getByRole("region", { name: "Cantonal courts" });
    expect(
      within(cantonal).getByRole("button", { name: /Vaud \(VD\)/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "International courts" }),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("checkbox", { name: "Select all federal courts" }),
    );
    await user.click(screen.getByRole("checkbox", { name: "German" }));
    expect(toggle).toHaveTextContent("3 of 5 sources — FR · IT");

    await user.type(
      textbox,
      "Quelle indemnité pour une détention injustifiée ?",
    );
    await user.click(screen.getByRole("button", { name: "Start research" }));
    expect(onSubmit).toHaveBeenCalledWith({
      question: "Quelle indemnité pour une détention injustifiée ?",
      sources: ["chambre_penale", "vd_tc", "echr"],
      languages: ["fr", "it"],
    });
  });

  it("never selects or sends courts that are not imported", async () => {
    __setAppContextForTests({
      search: {
        clusteringMinDocuments: 20,
        sources: SOURCES.map((source) =>
          source.value === "chambre_penale"
            ? { ...source, available: false }
            : source,
        ),
      },
    });
    const user = userEvent.setup();
    const { onSubmit, textbox } = renderComposer();
    const toggle = screen.getByRole("button", { name: /Filters/ });
    expect(toggle).toHaveTextContent("All sources — FR · DE · IT");
    await user.click(toggle);
    expect(screen.getByText(/4 of 4 sources selected/)).toBeInTheDocument();

    await user.click(
      screen.getByRole("checkbox", { name: "Select all federal courts" }),
    );
    expect(toggle).toHaveTextContent("2 of 4 sources");

    await user.type(
      textbox,
      "Quelle indemnité pour une détention injustifiée ?",
    );
    await user.click(screen.getByRole("button", { name: "Start research" }));
    expect(onSubmit).toHaveBeenCalledWith({
      question: "Quelle indemnité pour une détention injustifiée ?",
      sources: ["vd_tc", "echr"],
      languages: [],
    });
  });

  it("refuses to search with no language selected", async () => {
    const user = userEvent.setup();
    const { onSubmit, textbox } = renderComposer();
    await user.click(screen.getByRole("button", { name: /Filters/ }));
    for (const name of ["French", "German", "Italian"]) {
      await user.click(screen.getByRole("checkbox", { name }));
    }
    await user.type(
      textbox,
      "Quelle indemnité pour une détention injustifiée ?",
    );
    await user.click(screen.getByRole("button", { name: "Start research" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Choose at least one search language.",
    );
    expect(onSubmit).not.toHaveBeenCalled();
    await user.click(screen.getByRole("checkbox", { name: "French" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("pre-fills the question and shows server errors", () => {
    renderComposer({
      initialQuestion: "Question reprise",
      error: new ApiError(
        429,
        ["You already have 3 research jobs in progress."],
        { detail: "You already have 3 research jobs in progress." },
      ),
    });
    expect(screen.getByLabelText("Your legal question")).toHaveValue(
      "Question reprise",
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "You already have 3 research jobs in progress.",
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
      /server is not responding right now \(error 502\)/,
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
    expect(screen.getByText("14 / 2,000 characters")).toBeInTheDocument();

    fireEvent.change(textbox, { target: { value: "x".repeat(2001) } });
    expect(screen.getByText("2,001 / 2,000 characters")).toHaveClass(
      "text-destructive-text",
    );
    await user.click(screen.getByRole("button", { name: "Start research" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Keep the question to 2,000 characters or fewer (currently 2,001).",
    );
    expect(onSubmit).not.toHaveBeenCalled();

    // 2,000 characters plus surrounding and repeated whitespace is accepted.
    fireEvent.change(textbox, {
      target: { value: `  ${"y".repeat(1000)}    ${"z".repeat(999)}  ` },
    });
    await user.click(screen.getByRole("button", { name: "Start research" }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("disables the submit button while starting", () => {
    renderComposer({ submitting: true });
    expect(screen.getByRole("button", { name: /Starting/ })).toBeDisabled();
  });
});
