import { CheckCircle2, CreditCard, Mail, ReceiptText } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";

import {
  useBilling,
  useBillingPortal,
  useCheckout,
  type BillingState,
  type Offer,
} from "@/api/billing";
import { LegalConsent } from "@/components/common/legal-links";
import { PageHeader } from "@/components/common/page-header";
import { Stat } from "@/components/common/stat";
import { PageTransition } from "@/components/layout/page-transition";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { billingMessages } from "@/i18n/messages/billing";
import { useT } from "@/i18n/use-t";
import { errorMessage } from "@/lib/errors";
import { routes } from "@/lib/routes";
import { formatDate, formatNumber } from "@/lib/utils";

/** How long a payment's confirmation is waited for before saying it is late. */
const LATE_AFTER_MS = 60_000;

function OfferCard({
  offer,
  state,
  pending,
  disabled,
  onBuy,
}: {
  offer: Offer;
  state: BillingState;
  pending: boolean;
  disabled: boolean;
  onBuy: () => void;
}) {
  const t = useT(billingMessages);
  const subscribed = offer.monthly && state.subscription.active;
  const each = offer.price_chf / offer.researches;
  return (
    <Card className="flex flex-col">
      <CardContent className="flex flex-1 flex-col gap-4 p-5">
        <h3 className="text-sm font-semibold">
          {offer.monthly
            ? t("researchPerMonth", { count: offer.researches })
            : t("researchCount", { count: offer.researches })}
        </h3>
        <p>
          <span className="text-3xl font-semibold tracking-tight">
            CHF {formatNumber(offer.price_chf)}
          </span>
          {offer.monthly && (
            <span className="text-sm text-muted-foreground">
              {" "}
              {t("perMonth")}
            </span>
          )}
        </p>
        <div className="flex-1 space-y-1 text-sm text-muted-foreground">
          {offer.researches > 1 && (
            <p>{t("perResearch", { price: each.toFixed(2) })}</p>
          )}
          <p>{t(offer.monthly ? "monthlyNote" : "noExpiry")}</p>
        </div>
        <Button
          className="w-full"
          variant={offer.monthly ? "default" : "outline"}
          disabled={disabled || subscribed}
          onClick={onBuy}
        >
          {pending && <Spinner className="size-4" />}
          {t(subscribed ? "current" : offer.monthly ? "subscribe" : "buy")}
        </Button>
      </CardContent>
    </Card>
  );
}

/** What became of the payment the user comes back from. */
function PaymentNotice({ remaining }: { remaining: number }) {
  const t = useT(billingMessages);
  const [params] = useSearchParams();
  const payment = params.get("payment");
  // The balance on arrival: the payment is confirmed once it has grown.
  const [before] = useState(() => {
    const kept = sessionStorage.getItem("billing-before");
    return kept === null ? null : Number(kept);
  });
  const [late, setLate] = useState(false);
  const confirmed = before === null || remaining > before;
  useEffect(() => {
    if (payment !== "done" || confirmed) return;
    const timer = window.setTimeout(() => setLate(true), LATE_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [payment, confirmed]);

  if (payment === "cancelled") {
    return (
      <Alert>
        <AlertDescription>{t("paymentCancelled")}</AlertDescription>
      </Alert>
    );
  }
  if (payment !== "done") return null;
  return (
    <Alert role="status">
      <AlertDescription className="flex flex-wrap items-center gap-3">
        {confirmed ? (
          <>
            <CheckCircle2 className="size-4 text-primary-text" aria-hidden />
            <span className="flex-1">{t("paymentDone")}</span>
            <Button asChild size="sm">
              <Link to={routes.newDossier()}>{t("startResearch")}</Link>
            </Button>
          </>
        ) : (
          <>
            <Spinner className="size-4" />
            <span className="flex-1">
              {t(late ? "paymentSlow" : "paymentWaiting")}
            </span>
          </>
        )}
      </AlertDescription>
    </Alert>
  );
}

function Billing({ state }: { state: BillingState }) {
  const t = useT(billingMessages);
  const checkout = useCheckout();
  const portal = useBillingPortal();
  const failed = checkout.error ?? portal.error;
  const leaving = checkout.isPending || checkout.isSuccess;

  const buy = (offer: Offer) => {
    sessionStorage.setItem("billing-before", String(state.remaining));
    checkout.mutate(offer.key);
  };

  return (
    <div className="space-y-6">
      {state.test_mode && state.payments_ready && (
        <Alert>
          <AlertDescription>{t("testMode")}</AlertDescription>
        </Alert>
      )}
      <PaymentNotice remaining={state.remaining} />
      {state.trial_researches > 0 && (
        <Alert>
          <AlertDescription className="flex flex-wrap items-center gap-3">
            <Mail className="size-4" aria-hidden />
            <span className="flex-1">
              {t("trialWaits", { count: state.trial_researches })}
            </span>
            <Button asChild size="sm" variant="outline">
              <Link to={routes.account}>{t("confirmEmail")}</Link>
            </Button>
          </AlertDescription>
        </Alert>
      )}
      {state.subscription.past_due && (
        <Alert variant="destructive">
          <AlertDescription>{t("pastDue")}</AlertDescription>
        </Alert>
      )}
      {state.subscription.active && state.subscription.ends && (
        <Alert>
          <AlertDescription>{t("subscriptionEnds")}</AlertDescription>
        </Alert>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <Stat
          label={t("remaining")}
          value={formatNumber(state.remaining)}
          hint={
            state.next_expiry
              ? t("expires", { date: formatDate(state.next_expiry) })
              : undefined
          }
        />
        <Stat
          label={t("questions")}
          value={formatNumber(state.questions_left)}
          hint={t("questionsHint", { count: state.question_max_decisions })}
        />
      </div>
      <section aria-labelledby="offers-title" className="space-y-4">
        <div className="space-y-1">
          <h2
            id="offers-title"
            className="flex items-center gap-2 text-base font-semibold"
          >
            <CreditCard className="size-4 text-primary-text" aria-hidden />
            {t("offersTitle")}
          </h2>
          <p className="text-sm text-muted-foreground">
            {t(state.payments_ready ? "offersHint" : "notReady")}
          </p>
        </div>
        {failed && (
          <Alert variant="destructive">
            <AlertDescription>
              {errorMessage(failed, t("openFailed"))}
            </AlertDescription>
          </Alert>
        )}
        <div className="grid gap-4 md:grid-cols-3">
          {state.offers.map((offer) => (
            <OfferCard
              key={offer.key}
              offer={offer}
              state={state}
              pending={leaving && checkout.variables === offer.key}
              disabled={leaving || !state.payments_ready}
              onBuy={() => buy(offer)}
            />
          ))}
        </div>
        <LegalConsent action="order" />
      </section>
      {state.has_invoices && (
        <Button
          variant="outline"
          disabled={portal.isPending || portal.isSuccess}
          onClick={() => portal.mutate()}
        >
          {portal.isPending ? (
            <Spinner className="size-4" />
          ) : (
            <ReceiptText aria-hidden />
          )}
          {t("manage")}
        </Button>
      )}
    </div>
  );
}

/**
 * The researches a paying user has left, and the offers. Payment, card and
 * invoices are on Stripe's own pages.
 */
export function BillingPage() {
  const t = useT(billingMessages);
  useDocumentTitle(t("title"));
  const [params] = useSearchParams();
  const [waiting, setWaiting] = useState(params.get("payment") === "done");
  const billing = useBilling(waiting);
  const started = useRef<number | null>(null);
  const state = billing.data;

  // Stop asking once the balance has grown, or after a while.
  useEffect(() => {
    if (!waiting || !state?.billed) return;
    started.current ??= Date.now();
    const before = Number(sessionStorage.getItem("billing-before") ?? "-1");
    if (
      state.remaining > before ||
      Date.now() - started.current > 5 * LATE_AFTER_MS
    ) {
      setWaiting(false);
    }
  }, [waiting, state]);

  return (
    <PageTransition>
      <div className="mx-auto max-w-4xl">
        <PageHeader title={t("title")} description={t("description")} />
        {billing.isPending ? (
          <Skeleton className="h-64 w-full rounded-xl" />
        ) : billing.isError || !state ? (
          <Alert variant="destructive">
            <AlertDescription>
              {errorMessage(billing.error, t("loadFailed"))}
            </AlertDescription>
          </Alert>
        ) : state.billed ? (
          <Billing state={state} />
        ) : (
          <Alert>
            <AlertDescription>{t("freeAccess")}</AlertDescription>
          </Alert>
        )}
      </div>
    </PageTransition>
  );
}
