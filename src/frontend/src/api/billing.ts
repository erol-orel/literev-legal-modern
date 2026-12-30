import { useMutation, useQuery } from "@tanstack/react-query";

import { getLocale } from "@/i18n/locale";
import { api } from "@/lib/api-client";
import { getAppContext } from "@/lib/context";
import { assignLocation } from "@/lib/navigation";

/** One thing on sale. */
export interface Offer {
  key: string;
  price_chf: number;
  researches: number;
  monthly: boolean;
}

/** What a paying user has left, and what they can buy. */
export interface BillingState {
  billed: true;
  /** Researches they may start now. */
  remaining: number;
  /** When the first of them to expire do, or null. */
  next_expiry: string | null;
  questions_left: number;
  question_max_decisions: number;
  /** Free researches waiting for the e-mail address to be confirmed. */
  trial_researches: number;
  subscription: { active: boolean; past_due: boolean; ends: boolean };
  has_invoices: boolean;
  payments_ready: boolean;
  /** Stripe's test mode: no real money moves. */
  test_mode: boolean;
  offers: Offer[];
}

export const billingKey = ["billing"] as const;

/**
 * The user's credits. Back from the payment page (`waiting`), it is asked
 * again every two seconds: Stripe confirms the payment to the server apart.
 */
export function useBilling(waiting: boolean) {
  return useQuery({
    queryKey: billingKey,
    queryFn: () =>
      api.get<BillingState | { billed: false }>(getAppContext().api.billing),
    refetchInterval: waiting ? 2000 : false,
    refetchOnWindowFocus: true,
  });
}

/** Open Stripe's payment page for an offer. */
export function useCheckout() {
  return useMutation({
    mutationFn: (offer: string) =>
      api.post<{ url: string }>(`${getAppContext().api.billing}checkout/`, {
        offer,
        language: getLocale(),
      }),
    onSuccess: ({ url }) => assignLocation(url),
  });
}

/** Open Stripe's page of invoices, card and subscription. */
export function useBillingPortal() {
  return useMutation({
    mutationFn: () =>
      api.post<{ url: string }>(`${getAppContext().api.billing}portal/`),
    onSuccess: ({ url }) => assignLocation(url),
  });
}
