import { act, render, screen, waitFor } from "@testing-library/react";
import { Route, Routes } from "react-router";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { decisionPath } from "@/api/research";
import { DecisionPage } from "@/pages/decision-page";
import { __setAppContextForTests } from "@/lib/context";
import { fetchCalls, mockFetch } from "@/test/mock-fetch";
import { decisionBackend } from "@/test/fixtures/decision";
import {
  decisionFixture,
  echrDecisionFixture,
} from "@/test/fixtures/research-memo";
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
    const fetch = mockFetch(decisionBackend(decisionFixture));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");

    expect(
      await screen.findByRole("heading", { name: "6B_1234/2020" }),
    ).toBeInTheDocument();
    // Then its history, whose count the « Cited by » tab shows; the citing
    // decisions wait until the tab is opened.
    await waitFor(() =>
      expect(fetchCalls(fetch)).toEqual([
        "GET /api/project/decisions/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/",
        "GET /api/project/decisions/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/history/",
      ]),
    );
    expect(screen.getByText("Fédéral")).toBeInTheDocument();
    expect(screen.getByText("FR")).toBeInTheDocument();
    expect(
      screen.getByText("Tribunal fédéral · 1er mars 2021"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/La détention a duré 137 jours/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Original/ })).toHaveAttribute(
      "href",
      decisionFixture.url,
    );
    expect(
      screen.getByRole("button", { name: /Copier la référence/ }),
    ).toBeInTheDocument();
  });

  it("highlights the quote passed in ?q= and jumps to it", async () => {
    mockFetch(decisionBackend(decisionFixture));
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
    expect(screen.getByText("1 sur 1")).toBeInTheDocument();
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  it("searches the text ignoring accents and steps through matches", async () => {
    const user = userEvent.setup();
    mockFetch(decisionBackend(decisionFixture));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");
    const input = await screen.findByLabelText("Rechercher dans le texte");

    await user.type(input, "detention");
    await waitFor(() => expect(marks()).toHaveLength(4));
    expect(screen.getByText("1 sur 4")).toBeInTheDocument();

    await user.keyboard("{Enter}");
    expect(screen.getByText("2 sur 4")).toBeInTheDocument();
    expect(marks()[1]).toHaveAttribute("aria-current", "true");

    await user.keyboard("{Shift>}{Enter}{/Shift}");
    await user.keyboard("{Shift>}{Enter}{/Shift}");
    expect(screen.getByText("4 sur 4")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Résultat suivant" }));
    expect(screen.getByText("1 sur 4")).toBeInTheDocument();

    await user.clear(input);
    await user.type(input, "xyz introuvable");
    await waitFor(() =>
      expect(screen.getByText("Aucun résultat")).toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: "Résultat suivant" })).toBeDisabled();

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
    await waitFor(() =>
      expect(fetchCalls(fetch)).toEqual([
        "GET /api/project/decisions/echr/001-12345%2Ffr/",
        "GET /api/project/decisions/echr/001-12345%2Ffr/history/",
      ]),
    );
    expect(screen.getByText("International")).toBeInTheDocument();
  });

  it("explains when the decision is not in the index", async () => {
    mockFetch(() => ({ status: 404, body: { detail: "Not found." } }));
    renderDecision("/decision/atf/147-IV-73/");
    expect(await screen.findByText("Décision introuvable")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Dossiers" })).toHaveAttribute(
      "href",
      "/dossiers/",
    );
  });

  it("falls back to the original when no text is indexed", async () => {
    mockFetch(() => ({ body: { ...decisionFixture, text: "" } }));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");
    expect(await screen.findByText("Aucun texte disponible")).toBeInTheDocument();
    expect(screen.queryByLabelText("Rechercher dans le texte")).not.toBeInTheDocument();
  });
});

describe("DecisionPage navigation and hostile data", () => {
  it("goes back to the memo after using find-in-text", async () => {
    const user = userEvent.setup();
    mockFetch(decisionBackend(decisionFixture));
    render(
      <TestProviders
        initialEntries={[
          "/dossiers/12/",
          {
            pathname: "/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/",
            state: { fromApp: true },
          },
        ]}
      >
        <Routes>
          <Route path="/decision/*" element={<DecisionPage />} />
          <Route path="*" element={<p>Memo page</p>} />
        </Routes>
      </TestProviders>,
    );
    const input = await screen.findByLabelText("Rechercher dans le texte");
    await user.type(input, "detention");
    await waitFor(() =>
      expect(screen.getByTestId("location")).toHaveTextContent("?q=detention"),
    );
    await user.click(screen.getByRole("button", { name: "Retour" }));
    expect(screen.getByTestId("location")).toHaveTextContent(
      /^\/dossiers\/12\/$/,
    );
    expect(screen.getByText("Memo page")).toBeInTheDocument();
  });

  it("offers the dossier list, not history, when opened directly", async () => {
    mockFetch(decisionBackend(decisionFixture));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");
    expect(
      await screen.findByRole("link", { name: "Dossiers" }),
    ).toHaveAttribute("href", "/dossiers/");
  });

  it.each([["ACPR/12/2021 #5?a=b%2Fc"], ["../../research/1/?x="]])(
    "loads the record key %s exactly as linked",
    async (key) => {
      const fetch = mockFetch(() => ({
        body: { ...decisionFixture, record_key: key },
      }));
      renderDecision(decisionPath("chambre_penale", key));
      await screen.findByRole("heading", { name: "6B_1234/2020" });
      await waitFor(() =>
        expect(fetchCalls(fetch)).toEqual([
          `GET /api/project/decisions/chambre_penale/${encodeURIComponent(key)}/`,
          `GET /api/project/decisions/chambre_penale/${encodeURIComponent(
            key,
          )}/history/`,
        ]),
      );
    },
  );

  it("drops a javascript: link to the original", async () => {
    mockFetch(() => ({
      body: { ...decisionFixture, url: "javascript:alert('decision')" },
    }));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");
    await screen.findByRole("heading", { name: "6B_1234/2020" });
    expect(
      screen.queryByRole("link", { name: /Original/ }),
    ).not.toBeInTheDocument();
  });

  it("shows a readable error for server failures", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mockFetch(() => ({
      status: 503,
      body: { detail: "The case-law search service is unavailable." },
    }));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");
    await act(() => vi.advanceTimersByTimeAsync(70_000));
    expect(
      await screen.findByText(
        "La recherche de jurisprudence est momentanément indisponible. Réessayez plus tard.",
      ),
    ).toBeInTheDocument();
    vi.useRealTimers();
  });
});

describe("DecisionPage attribution", () => {
  it("credits the European Court and flags OCR and unofficial translations", async () => {
    mockFetch(decisionBackend(echrDecisionFixture));
    renderDecision("/decision/echr/FIXTURE_ECHR_001-12345/");
    await screen.findByRole("heading", {
      name: "X c. Suisse, n° 12345/19, 12 janvier 2021",
    });
    expect(screen.getByTestId("decision-credit")).toHaveTextContent(
      "© ECHR-CEDH · HUDOC",
    );
    expect(screen.getByRole("link", { name: /HUDOC/ })).toHaveAttribute(
      "href",
      "https://hudoc.echr.coe.int/",
    );
    expect(
      screen.getByText("Texte issu d’un document numérisé"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Ce texte a été produit par OCR \(reconnaissance optique de caractères\) d’un document numérisé et peut contenir des erreurs\. Vérifiez les citations dans l’original avant de vous y fonder\./)).toBeInTheDocument();
    expect(screen.getByText("Traduction non officielle")).toBeInTheDocument();
  });

  it("falls back to the Court's credit when an ECHR text carries none", async () => {
    mockFetch(() => ({
      body: {
        ...echrDecisionFixture,
        credit: "",
        ocr: false,
        unofficial_translation: false,
      },
    }));
    renderDecision("/decision/echr/FIXTURE_ECHR_001-12345/");
    expect(await screen.findByTestId("decision-credit")).toHaveTextContent(
      "© ECHR-CEDH",
    );
    expect(
      screen.queryByText("Texte issu d’un document numérisé"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("Traduction non officielle"),
    ).not.toBeInTheDocument();
  });

  it("says a decision of an administrative authority is not case law", async () => {
    mockFetch(
      decisionBackend({
        ...decisionFixture,
        source: "ch_br",
        record_key: "CH_BR_001_2025-10-08-beschwerde-eda",
        court: "Conseil fédéral",
        level: "administrative",
        citation: "Conseil fédéral, 8 octobre 2025",
      }),
    );
    renderDecision("/decision/ch_br/CH_BR_001_2025-10-08-beschwerde-eda/");
    await screen.findByRole("heading", {
      name: "Conseil fédéral, 8 octobre 2025",
    });
    expect(
      screen.getByText("Pratique administrative · pas un tribunal"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("decision-practice")).toHaveTextContent(
      "Pratique administrative, pas de la jurisprudence",
    );
  });

  it("says an arbitral award is not from a state court", async () => {
    mockFetch(
      decisionBackend({
        ...decisionFixture,
        source: "ta_sst",
        record_key: "TA_SST_001_TSS-2025-E-68_2026-08-28",
        court: "Tribunal du sport suisse (Schweizer Sportgericht)",
        level: "arbitration",
        canton: "",
        citation: "TSS 2025/E/68",
      }),
    );
    renderDecision("/decision/ta_sst/TA_SST_001_TSS-2025-E-68_2026-08-28/");
    await screen.findByRole("heading", { name: "TSS 2025/E/68" });
    expect(
      screen.getByText("Arbitrage · pas un tribunal étatique"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("decision-practice")).toHaveTextContent(
      "Sentence arbitrale, pas un tribunal étatique",
    );
  });

  it("shows no credit or notes for Swiss decisions", async () => {
    mockFetch(decisionBackend(decisionFixture));
    renderDecision("/decision/bundesgericht/FIXTURE_CH_BGer_6B-1234-2020/");
    await screen.findByRole("heading", { name: "6B_1234/2020" });
    expect(screen.queryByTestId("decision-credit")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByTestId("decision-practice")).not.toBeInTheDocument();
  });
});
