# 0012 – Paid access with Stripe

Status: Accepted (30 December 2026)

## Context

The app was open to the holders of one sign-up code. The owner wants to sell it:
free for the people given a code, paid by the others, by card and TWINT, with
the money on the owner's bank account.

## Decision

- Prepaid credits: one research, one credit. A single research, a pack and a
  monthly number of researches are three ways to buy the same thing.
- Stripe's hosted pages for the payment, the invoices and the cancellation, and
  its webhook as the only source of truth.
- Access codes in the database, each saying what its accounts may use; the users
  of before stay free.
- Off by default, with a list of test users, and a live key refused until a
  second setting allows it.

## Consequences

- No card data here, and one dependency (`stripe`). Stripe's fees apply.
- The questions to decisions and keyword analyses, which cost model calls, are
  limited by the credits bought rather than sold apart.
- The European Court's texts are left out of paid access until the Court permits
  a commercial use.

## Alternatives considered

- **Pay after use.** Needs a stored card and dunning for small sums.
- **Unlimited subscription.** Each research costs model calls: one heavy user
  would cost more than they pay.
- **Payrexx, Datatrans.** Swiss and with TWINT too; Stripe has the better
  documented API for subscriptions and a simulator to test against.
