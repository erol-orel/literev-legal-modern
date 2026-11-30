import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DecisionPage } from "@/pages/decision-page";
import { __setAppContextForTests } from "@/lib/context";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";
import { decisionFixture } from "@/test/fixtures/research-memo";
import { TestProviders } from "@/test/research-test-utils";

function renderDecision(entry: string) {
  return render(
    <TestProviders initialEntry={entry} path="/decision/:source/*">
      <DecisionPage />
    </TestProviders>,
  );
}

const marks = () => Array.from(document.querySelectorAll("article mark"));

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DecisionPage", () => {
  it("shows the decision header, text and actions", async () => {
    const fetch = mockFetch(() => ({ body: decisionFixture }));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");

    expect(
      await screen.findByRole("heading", { name: "6B_1234/2020" }),
    ).toBeInTheDocument();
    expect(fetchCalls(fetch)).toEqual([
      "GET /api/project/decisions/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/",
    ]);
    expect(screen.getByText("Federal")).toBeInTheDocument();
    expect(screen.getByText("FR")).toBeInTheDocument();
    expect(
      screen.getByText("Tribunal fédéral · 1 mars 2021"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/La détention a duré 137 jours/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Original/ })).toHaveAttribute(
      "href",
      decisionFixture.url,
    );
    expect(
      screen.getByRole("button", { name: /Copy citation/ }),
    ).toBeInTheDocument();
  });

  it("highlights the quote passed in ?q= and jumps to it", async () => {
    mockFetch(() => ({ body: decisionFixture }));
    renderDecision(
      `/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/?q=${encodeURIComponent(
        "un montant de 200 francs par jour en cas de détention injustifiée de courte durée",
      )}`,
    );
    await screen.findByRole("heading", { name: "6B_1234/2020" });
    await waitFor(() => expect(marks()).toHaveLength(1));
    expect(marks()[0]).toHaveTextContent(
      "un montant de 200 francs par jour en cas de détention injustifiée de courte durée",
    );
    expect(marks()[0]).toHaveAttribute("aria-current", "true");
    expect(screen.getByText("1 of 1")).toBeInTheDocument();
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  it("searches the text ignoring accents and steps through matches", async () => {
    const user = userEvent.setup();
    mockFetch(() => ({ body: decisionFixture }));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");
    const input = await screen.findByLabelText("Find in text");

    await user.type(input, "detention");
    await waitFor(() => expect(marks()).toHaveLength(4));
    expect(screen.getByText("1 of 4")).toBeInTheDocument();

    await user.keyboard("{Enter}");
    expect(screen.getByText("2 of 4")).toBeInTheDocument();
    expect(marks()[1]).toHaveAttribute("aria-current", "true");

    await user.keyboard("{Shift>}{Enter}{/Shift}");
    await user.keyboard("{Shift>}{Enter}{/Shift}");
    expect(screen.getByText("4 of 4")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Next match" }));
    expect(screen.getByText("1 of 4")).toBeInTheDocument();

    await user.clear(input);
    await user.type(input, "xyz introuvable");
    await waitFor(() =>
      expect(screen.getByText("No matches")).toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: "Next match" })).toBeDisabled();

    await user.keyboard("{Escape}");
    expect(input).toHaveValue("");
    expect(marks()).toHaveLength(0);
  });

  it("supports record keys that contain slashes", async () => {
    const fetch = mockFetch(() => ({
      body: {
        ...decisionFixture,
        source: "echr",
        record_key: "001-12345/fr",
        level: "international",
        canton: "",
      },
    }));
    renderDecision("/decision/echr/001-12345/fr/");
    await screen.findByRole("heading", { name: "6B_1234/2020" });
    expect(fetchCalls(fetch)).toEqual([
      "GET /api/project/decisions/echr/001-12345/fr/",
    ]);
    expect(screen.getByText("International")).toBeInTheDocument();
  });

  it("explains when the decision is not in the index", async () => {
    mockFetch(() => ({ status: 404, body: { detail: "Not found." } }));
    renderDecision("/decision/atf/147-IV-73/");
    expect(await screen.findByText("Decision not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Research/ })).toHaveAttribute(
      "href",
      "/research/",
    );
  });

  it("falls back to the original when no text is indexed", async () => {
    mockFetch(() => ({ body: { ...decisionFixture, text: "" } }));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");
    expect(await screen.findByText("No text available")).toBeInTheDocument();
    expect(screen.queryByLabelText("Find in text")).not.toBeInTheDocument();
  });
});
