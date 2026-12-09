import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { DocumentPayload } from "@/api/documents";
import { __setAppContextForTests } from "@/lib/context";
import { DocumentPage } from "@/pages/document-page";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

function payload(overrides: Partial<DocumentPayload["content"]> = {}): DocumentPayload {
  return {
    document: {
      id: 41,
      procedure_type: "ACJC/12/2024",
      decision_type: "Arrêt",
      decision_date: "2024-02-01",
      result: "Rejeté",
      standards: "CO.271",
      language: "fr",
    },
    content: {
      html_text: "<p>Le bailleur a résilié le bail. Le recours est rejeté.</p>",
      raw_text: "Le bailleur a résilié le bail. Le recours est rejeté.",
      ...overrides,
    },
  };
}

function renderDocument(entry: string) {
  return render(
    <TestProviders initialEntry={entry} path="/document/:documentId/">
      <DocumentPage />
    </TestProviders>,
  );
}

beforeEach(() => {
  __setAppContextForTests({
    user: { isAuthenticated: true, email: "avocate@example.ch" },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DocumentPage", () => {
  it("shows the decision's text", async () => {
    const fetchMock = mockFetch(() => ({ body: payload() }));

    renderDocument("/document/41/");

    expect(
      await screen.findByRole("heading", { name: "ACJC/12/2024" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Le recours est rejeté/)).toBeInTheDocument();
    expect(fetchCalls(fetchMock)).toEqual(["GET /api/project/documents/41/"]);
    expect(document.title).toBe("ACJC/12/2024 · LiteRev Legal");
  });

  it("highlights the passages an answer cited, before the HTML text", async () => {
    const fetchMock = mockFetch(() => ({
      body: payload({
        highlighted_text:
          "Le bailleur a résilié le bail. <mark>Le recours est rejeté.</mark>",
      }),
    }));

    renderDocument("/document/41/?answer=7");

    const mark = await screen.findByText("Le recours est rejeté.");
    expect(mark.tagName).toBe("MARK");
    expect(
      screen.getByText("Les passages cités par la réponse sont surlignés."),
    ).toBeInTheDocument();
    expect(fetchCalls(fetchMock)).toEqual([
      "GET /api/project/documents/rag/7/highlighted/",
    ]);
  });

  it("says so when the cited passages are not in the text", async () => {
    mockFetch(() => ({
      body: payload({ highlighted_text: "Le bailleur a résilié le bail." }),
    }));

    renderDocument("/document/41/?answer=7");

    expect(
      await screen.findByText(
        "Les passages cités par la réponse n’ont pas été retrouvés dans le texte.",
      ),
    ).toBeInTheDocument();
    expect(document.querySelector("mark")).toBeNull();
  });

  it("links to the decision an answer is about", async () => {
    mockFetch(() => ({ body: payload() }));

    renderDocument("/document/40/?answer=7");

    expect(
      await screen.findByRole("link", { name: "Ouvrir ACJC/12/2024" }),
    ).toHaveAttribute("href", "/document/41/?answer=7");
  });
});
