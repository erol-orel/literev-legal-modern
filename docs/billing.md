# Paid access

Users pay for legal research by the piece, by packs or by month; the
administrator's codes give free access. Decision:
[ADR 0012](adr/0012-paid-access-with-stripe.md). Code:
`src/backend/literev/libs/billing/`, `api/billing.py`, `/billing/` in the
frontend.

**Off by default.** While `BILLING_ENABLED` is empty nothing changes: a code is
needed to sign up and nobody sees a price. `BILLING_TEST_USERS` (user names,
comma-separated) shows the payment pages to those users alone, unlimited or not.

## Who pays

| User                                                     | Pays                                                  |
| -------------------------------------------------------- | ----------------------------------------------------- |
| there before the paid access (migration `0046`)          | never                                                 |
| signed up with `SIGNUP_SECRET_CODE`                      | never                                                 |
| signed up with an access code (admin, `AccessCode`)      | never if `unlimited`, else after the code's researches |
| signed up without a code (only with `BILLING_ENABLED`)   | after `BILLING_TRIAL_RESEARCHES` free ones            |

The trial waits for a confirmed e-mail address, or one person could open
accounts without end: **outgoing e-mail must work**. In the admin,
`BillingAccount.unlimited` frees a user, and a `ResearchCredit` of kind « Gift »
offers researches.

## What is counted

- A research (a new one, a follow-up, an update) takes one credit, the first to
  expire first, in the transaction that creates it. A failed research is given
  back (`credits.refund_failed`), when the balance is next read or the research
  deleted.
- Each credit, used or not, also allows `BILLING_QUESTIONS_PER_RESEARCH`
  questions to decisions or keyword analyses, each question reading at most
  `BILLING_QUESTION_MAX_DECISIONS` decisions: these cost model calls too.
- Without credit the API answers `402` with the reason; the page links to the
  offers.
- Paying users do not read `BILLING_EXCLUDED_SOURCES` (`echr` by default): the
  European Court's texts need its written permission for a commercial use
  ([echr-integration.md](echr-integration.md#terms-of-use)). Set it to `none`
  once it is given.

## Payments

Stripe hosts the payment page (Checkout) and the page of invoices, card and
cancellation (customer portal): no card number reaches this server. The payment
methods are those turned on in Stripe's dashboard (cards, TWINT). Stripe is told
the user's id, their e-mail address and the offer, never a question or a memo.

The webhook `POST /api/project/billing/stripe/` alone gives credits, trusted by
its signature; coming back from the payment page proves nothing. An event
delivered twice counts once (`ResearchCredit.reference`), one of the other mode
(test or live) is refused.

| Event                                                                       | Effect                                                              |
| --------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| `checkout.session.completed`, `checkout.session.async_payment_succeeded`    | a single payment's researches, without expiry                       |
| `invoice.paid`                                                              | a month's researches, until two days after the month ends           |
| `customer.subscription.created`, `…updated`, `…deleted`                     | the subscription's status                                           |
| `charge.refunded` (in full), `charge.dispute.created`                       | the payment's unused researches are withdrawn (single payments only) |

Deleting a user cancels their subscription; when Stripe cannot be reached the
log asks to cancel it by hand.

## Terms and privacy notice

`/legal/terms/` and `/legal/privacy/` are public, in the four languages (the
French text prevails): `src/frontend/src/i18n/legal/`. They are linked from the
home page, the account pages, the new dossier page and beside the buttons that
sign up or pay. What Swiss law asks, and where it is:

| Rule                                                                  | Where                                                         |
| --------------------------------------------------------------------- | ------------------------------------------------------------- |
| seller's name, address and e-mail (LCD art. 3 al. 1 let. s ch. 1)      | both pages, from `LEGAL_*`; no live payment without them       |
| steps of the order, correcting it (ch. 2 and 3)                       | terms, section 5; Stripe's page before paying                 |
| confirmation by e-mail without delay (ch. 4)                          | `libs/billing/confirmation.py`, sent by the webhook           |
| the price really to pay, in francs (OIP)                              | `/billing/`                                                   |
| who, why, recipients, countries and guarantees (LPD art. 19)          | privacy notice                                                |

**The notice must stay true.** Change it, and its `version`, with a provider, a
retention period, a cookie or a new kind of data. It promises that backups go
after 90 days: the server's cron does it, not this repository.

## Setting it up

1. In Stripe (test mode first): turn on cards and TWINT under payment methods,
   turn on the customer portal, and create a webhook endpoint to
   `https://<host>/api/project/billing/stripe/` with the events above.
2. In the server's `.env`: `STRIPE_SECRET_KEY` (`sk_test_…`),
   `STRIPE_WEBHOOK_SECRET` (`whsec_…`) and `BILLING_TEST_USERS`; restart the web
   and Celery containers. Pay with Stripe's test cards.
3. To open: `LEGAL_NAME` and `LEGAL_ADDRESS`, the live keys,
   `STRIPE_LIVE_MODE=true` (a live key is refused without it) and `BILLING_ENABLED=true`. Test customers do not exist in live
   mode: empty `stripe_customer_id` on the accounts used for the tests.

Prices are read from the settings; a subscription keeps the price and number of
researches it was bought with.

`STRIPE_MOCK_URL` points the tests at
[stripe-mock](https://github.com/stripe/stripe-mock), which checks the requests
against Stripe's published API.
