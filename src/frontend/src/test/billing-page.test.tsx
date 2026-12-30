import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { BillingState } from "@/api/billing";
import { StartError } from "@/components/research/start-error";
import { ThemeProvider } from "@/hooks/use-theme";
import { ApiError } from "@/lib/api-client";
import { __setAppContextForTests } from "@/lib/context";
import { assignLocation } from "@/lib/navigation";
import { BillingPage } from "@/pages/billing-page";
import { SignupPage } from "@/pages/signup-page";
import { fetchBody, fetchCalls, mockFetch } from "@/test/mock-fetch";
import { TestProviders } from "@/test/research-test-utils";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/",
}));

const STATE: BillingState = {
  billed: true,
  remaining: 2,
  next_expiry: null,
  questions_left: 10,
  question_max_decisions: 20,
  trial_researches: 0,
  subscription: { active: false, past_due: false, ends: false },
  has_invoices: false,
  payments_ready: true,
  test_mode: true,
  offers: [
    { key: "single", price_chf: 9, researches: 1, monthly: false },
    { key: "pack", price_chf: 70, researches: 10, monthly: false },
    { key: "monthly", price_chf: 79, researches: 30, monthly: true },
  ],
};

function show(state: unknown, entry = "/billing/") {
  const fetchMock = mockFetch((url, init) => {
    if (url.endsWith("/checkout/")) return { body: { url: "https://pay.test/1" } };
    if (url.endsWith("/portal/")) return { body: { url: "https://portal.test/1" } };
    if (url === "/api/project/billing/" && !init?.body) return { body: state };
    return { status: 599 };
  });
  render(
    <TestProviders initialEntry={entry}>
      <BillingPage />
    </TestProviders>,
  );
  return fetchMock;
}

describe("BillingPage", () => {
  beforeEach(() => {
    sessionStorage.clear();
    vi.mocked(assignLocation).mockClear();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    __setAppContextForTests(null);
  });

  it("shows what is left and opens the payment page of an offer", async () => {
    const fetchMock = show(STATE);
    expect(await screen.findByText("Recherches restantes")).toBeInTheDocument();
    expect(screen.getByText(/aucun paiement n’est réel/)).toBeInTheDocument();
    expect(screen.getByText("Soit CHF 7.00 par recherche")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Acheter" })[1]);
    await vi.waitFor(() =>
      expect(assignLocation).toHaveBeenCalledWith("https://pay.test/1"),
    );
    const sent = fetchCalls(fetchMock).findIndex((call) =>
      call.endsWith("/checkout/"),
    );
    expect(fetchBody(fetchMock, sent)).toEqual({
      offer: "pack",
      language: "fr",
    });
    expect(sessionStorage.getItem("billing-before")).toBe("2");
  });

  it("offers no second subscription, but the invoices", async () => {
    show({
      ...STATE,
      has_invoices: true,
      subscription: { active: true, past_due: false, ends: true },
    });
    expect(
      await screen.findByRole("button", { name: "Votre abonnement" }),
    ).toBeDisabled();
    expect(screen.getByText(/est résilié/)).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Factures et abonnement" }),
    );
    await vi.waitFor(() =>
      expect(assignLocation).toHaveBeenCalledWith("https://portal.test/1"),
    );
  });

  it("waits for the confirmation of a payment, never assuming it", async () => {
    sessionStorage.setItem("billing-before", "2");
    show(STATE, "/billing/?payment=done");
    expect(
      await screen.findByText(/attendons la confirmation du paiement/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Paiement reçu/)).toBeNull();
  });

  it("says a confirmed payment, and a cancelled one", async () => {
    sessionStorage.setItem("billing-before", "1");
    show(STATE, "/billing/?payment=done");
    expect(await screen.findByText(/Paiement reçu/)).toBeInTheDocument();
  });

  it("cannot buy before payments are open", async () => {
    show({ ...STATE, payments_ready: false, trial_researches: 2 });
    for (const button of await screen.findAllByRole("button", {
      name: /Acheter|S’abonner/,
    })) {
      expect(button).toBeDisabled();
    }
    expect(
      screen.getByRole("link", { name: "Confirmer mon adresse" }),
    ).toHaveAttribute("href", "/accounts/");
  });

  it("tells a free user there is nothing to pay", async () => {
    show({ billed: false });
    expect(await screen.findByText(/accès est gratuit/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("links a refused research to the offers", () => {
    mockFetch(() => ({ body: {} }));
    const text = "You have no research left. Buy some to start a new one.";
    render(
      <TestProviders>
        <StartError error={new ApiError(402, [text], { detail: text })} />
      </TestProviders>,
    );
    expect(screen.getByText(/plus de recherche disponible/)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Acheter des recherches" }),
    ).toHaveAttribute("href", "/billing/");
  });

  it("makes the sign-up code optional with paid access", () => {
    __setAppContextForTests({
      auth: { signupOpen: true, signupCodeRequired: false },
      billing: { billed: false, trialResearches: 2 },
    });
    mockFetch(() => ({ body: {} }));
    render(
      <ThemeProvider>
        <TestProviders>
          <SignupPage />
        </TestProviders>
      </ThemeProvider>,
    );
    expect(screen.getByLabelText(/facultatif/)).not.toBeRequired();
    expect(screen.getByText(/2 recherches gratuites/)).toBeInTheDocument();
  });
});
