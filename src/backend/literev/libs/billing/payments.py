"""The payments, made on Stripe's own pages.

The user pays on a Stripe page (Checkout) and manages the subscription on
another (the customer portal): no card number reaches this server. Stripe
then tells the webhook what was paid (:func:`handle_event`), the only thing
that gives credits: coming back from the payment page proves nothing.

Stripe is told the user's id, their e-mail address and what they buy; never a
question, a dossier's name or a memo.

The payment methods (cards, TWINT) are those turned on in Stripe's dashboard.
"""

from __future__ import annotations

import logging

from datetime import UTC, datetime, timedelta
from typing import Any

import stripe

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils import timezone

from literev.libs.billing.confirmation import confirm_order
from literev.libs.billing.credits import (
    ACTIVE_SUBSCRIPTION,
    account_of,
    cancel_purchase,
    grant,
)
from literev.libs.billing.offers import MONTHLY, Offer, find_offer
from literev.models import BillingAccount, ResearchCredit

logger = logging.getLogger(__name__)

# A month's credits outlive its end by this much: the next payment may take
# a few hours to go through.
RENEWAL_GRACE = timedelta(days=2)
TEST_KEY_PREFIXES = ("sk_test_", "rk_test_")


class PaymentsUnavailable(Exception):
    """Stripe is not set up, or cannot be reached (HTTP 503)."""


class AlreadySubscribed(Exception):
    """The user has a subscription already (HTTP 409)."""


def is_test_key() -> bool:
    """Whether the key set moves no real money."""
    return settings.STRIPE_SECRET_KEY.startswith(TEST_KEY_PREFIXES)


def stripe_ready() -> bool:
    """Whether Stripe can be asked and heard: both secrets set, and a live
    key only with ``STRIPE_LIVE_MODE``."""
    return bool(
        settings.STRIPE_SECRET_KEY
        and settings.STRIPE_WEBHOOK_SECRET
        and (is_test_key() or settings.STRIPE_LIVE_MODE)
    )


def can_sell() -> bool:
    """Whether a payment page can be opened. A real payment also needs the
    seller's name and address on the site (LCD art. 3 al. 1 let. s)."""
    return stripe_ready() and (
        is_test_key() or bool(settings.LEGAL_NAME and settings.LEGAL_ADDRESS)
    )


def _client() -> stripe.StripeClient:
    if not stripe_ready():
        raise PaymentsUnavailable("Payments are not available yet.")
    return stripe.StripeClient(
        settings.STRIPE_SECRET_KEY, max_network_retries=2
    )


def _customer(client: stripe.StripeClient, user: User) -> str:
    """The user's Stripe customer, created on their first payment: every
    later event is matched to the user by it."""
    account = account_of(user)
    if account.stripe_customer_id:
        return account.stripe_customer_id
    customer = client.v1.customers.create(
        params={
            "email": user.email,
            "metadata": {"user": str(user.pk)},
        },
        options={"idempotency_key": f"customer-{user.pk}-{account.pk}"},
    )
    BillingAccount.objects.filter(pk=account.pk, stripe_customer_id="").update(
        stripe_customer_id=customer.id
    )
    account.refresh_from_db()
    return account.stripe_customer_id


def _line_item(offer: Offer) -> dict[str, Any]:
    name = "LiteRev Legal \u2013 " + (
        f"{offer.researches} recherches par mois"
        if offer.monthly
        else f"{offer.researches} recherche"
        + ("s" if offer.researches > 1 else "")
    )
    price: dict[str, Any] = {
        "currency": "chf",
        "unit_amount": offer.price_chf * 100,
        "product_data": {"name": name},
    }
    if offer.monthly:
        price["recurring"] = {"interval": "month"}
    return {"quantity": 1, "price_data": price}


def checkout_params(
    user: User, offer: Offer, customer: str, return_url: str, locale: str
) -> dict[str, Any]:
    """The payment page's parameters.

    ``payment_method_types`` is left out: Stripe shows the methods turned on
    in its dashboard that suit the amount, the currency and the mode.
    """
    metadata = {
        "user": str(user.pk),
        "offer": offer.key,
        "researches": str(offer.researches),
        # Of the confirmation e-mail.
        "language": locale,
    }
    params: dict[str, Any] = {
        "mode": "subscription" if offer.monthly else "payment",
        "customer": customer,
        "client_reference_id": str(user.pk),
        "line_items": [_line_item(offer)],
        "metadata": metadata,
        "success_url": f"{return_url}?payment=done",
        "cancel_url": f"{return_url}?payment=cancelled",
        "locale": locale,
    }
    if offer.monthly:
        params["subscription_data"] = {"metadata": metadata}
    else:
        params["payment_intent_data"] = {"metadata": metadata}
        # An invoice for the user's accounts, as a subscription has.
        params["invoice_creation"] = {"enabled": True}
    return params


def start_checkout(
    user: User, offer: Offer, return_url: str, locale: str = "auto"
) -> str:
    """The address of the Stripe page where ``user`` pays for ``offer``.

    Raises
    ------
    AlreadySubscribed
        When the user has a running subscription and asks for another.
    PaymentsUnavailable
        When Stripe is not set up or refuses.
    """
    if offer.monthly and (
        account_of(user).subscription_status in ACTIVE_SUBSCRIPTION
    ):
        raise AlreadySubscribed("You already have a subscription.")
    if not can_sell():
        raise PaymentsUnavailable("Payments are not available yet.")
    client = _client()
    try:
        session = client.v1.checkout.sessions.create(
            params=checkout_params(  # type: ignore[arg-type]
                user, offer, _customer(client, user), return_url, locale
            )
        )
    except stripe.StripeError as exc:
        logger.exception("Stripe refused a payment page.")
        raise PaymentsUnavailable(
            "The payment page cannot be opened. Try again in a moment."
        ) from exc
    return str(session.url)


def open_portal(user: User, return_url: str) -> str:
    """The Stripe page of the user's invoices, card and subscription."""
    customer = account_of(user).stripe_customer_id
    if not customer:
        raise PaymentsUnavailable("There is no payment yet.")
    try:
        session = _client().v1.billing_portal.sessions.create(
            params={"customer": customer, "return_url": return_url}
        )
    except stripe.StripeError as exc:
        logger.exception("Stripe refused the customer portal.")
        raise PaymentsUnavailable(
            "Your invoices cannot be opened. Try again in a moment."
        ) from exc
    return str(session.url)


# What Stripe tells the webhook ---------------------------------------------------


def read_event(payload: bytes, signature: str) -> dict[str, Any]:
    """The event of a webhook call, once its signature is checked.

    Raises
    ------
    ValueError
        When the call is not Stripe's, or not JSON.
    """
    if not stripe_ready():
        raise ValueError("Payments are not set up.")
    try:
        event = stripe.Webhook.construct_event(
            payload, signature, settings.STRIPE_WEBHOOK_SECRET
        )
    except stripe.SignatureVerificationError as exc:
        raise ValueError("Wrong signature.") from exc
    read: dict[str, Any] = event.to_dict()
    # A test event must never give credits on a live site, nor the reverse.
    if bool(read.get("livemode")) == is_test_key():
        raise ValueError("The event is not of this mode.")
    return read


def _account(customer: Any, metadata: Any = None) -> BillingAccount | None:
    """The account a payment is for: by its Stripe customer, else by the user
    named when the payment page was made. A payment is never left without
    its researches because one of the two is missing."""
    accounts = BillingAccount.objects.select_related("user")
    if isinstance(customer, str) and customer:
        found = accounts.filter(stripe_customer_id=customer).first()
        if found is not None:
            return found
    user = str((metadata or {}).get("user", ""))
    return (
        accounts.filter(user_id=int(user)).first() if user.isdigit() else None
    )


def _researches(metadata: Any, offer_key: str) -> int:
    """What the payment bought, as the payment page was told: the offer may
    have changed since."""
    try:
        return max(0, int((metadata or {}).get("researches", "")))
    except ValueError:
        offer = find_offer(offer_key)
        return offer.researches if offer else 0


def _order_paid(session: dict[str, Any]) -> None:
    """An order went through (at once, or later for a slow method): a single
    payment gives its researches here, a subscription by its invoice
    (:func:`_paid_month`); both are confirmed by e-mail."""
    if session.get("payment_status") != "paid":
        return
    metadata = session.get("metadata") or {}
    account = _account(session.get("customer"), metadata)
    researches = _researches(metadata, str(metadata.get("offer", "")))
    if session.get("mode") == "subscription":
        if account is not None and researches:
            confirm_order(account.user, session, researches, monthly=True)
        return
    if session.get("mode") != "payment":
        return
    if account is None or not researches:
        logger.error("Paid session %s gives no credit.", session.get("id"))
        return
    if grant(
        account.user,
        kind=ResearchCredit.KIND_PURCHASE,
        researches=researches,
        reference=str(session["id"]),
        payment_intent=str(session.get("payment_intent") or ""),
    ):
        confirm_order(account.user, session, researches, monthly=False)


def _paid_month(invoice: dict[str, Any]) -> None:
    """A month of a subscription is paid: its researches, until it ends."""
    details = (invoice.get("parent") or {}).get("subscription_details") or {}
    if not details.get("subscription"):
        return  # The invoice of a single payment.
    if invoice.get("billing_reason") not in (
        "subscription_create",
        "subscription_cycle",
    ):
        return
    account = _account(invoice.get("customer"), details.get("metadata"))
    researches = _researches(details.get("metadata"), MONTHLY)
    ends = [
        int(line["period"]["end"])
        for line in (invoice.get("lines") or {}).get("data") or []
        if (line.get("period") or {}).get("end")
    ]
    if account is None or not researches or not ends:
        logger.error("Paid invoice %s gives no credit.", invoice.get("id"))
        return
    grant(
        account.user,
        kind=ResearchCredit.KIND_SUBSCRIPTION,
        researches=researches,
        reference=str(invoice["id"]),
        expires_at=datetime.fromtimestamp(max(ends), UTC) + RENEWAL_GRACE,
    )


def _subscription_changed(subscription: dict[str, Any]) -> None:
    account = _account(
        subscription.get("customer"), subscription.get("metadata")
    )
    if account is None:
        return
    identifier = str(subscription.get("id") or "")
    status = str(subscription.get("status") or "")
    if (
        account.subscription_id not in ("", identifier)
        and account.subscription_status in ACTIVE_SUBSCRIPTION
        and status not in ACTIVE_SUBSCRIPTION
    ):
        return  # The end of an earlier subscription, told late.
    account.subscription_id = identifier
    account.subscription_status = status
    account.subscription_ends = bool(
        subscription.get("cancel_at_period_end")
        or subscription.get("cancel_at")
    )
    account.save(
        update_fields=[
            "subscription_id",
            "subscription_status",
            "subscription_ends",
            "updated_at",
        ]
    )


def handle_event(event: dict[str, Any]) -> None:
    """Record what Stripe tells. Any event may come twice, or late."""
    kind = str(event.get("type") or "")
    told: dict[str, Any] = (event.get("data") or {}).get("object") or {}
    with transaction.atomic():
        if kind in (
            "checkout.session.completed",
            "checkout.session.async_payment_succeeded",
        ):
            _order_paid(told)
        elif kind == "invoice.paid":
            _paid_month(told)
        elif kind in (
            "customer.subscription.created",
            "customer.subscription.updated",
            "customer.subscription.deleted",
        ):
            _subscription_changed(told)
        elif kind == "charge.refunded" and told.get("refunded"):
            cancel_purchase(str(told.get("payment_intent") or ""))
        elif kind == "charge.dispute.created":
            cancel_purchase(str(told.get("payment_intent") or ""))


def _cancel(subscription_id: str) -> None:
    try:
        _client().v1.subscriptions.cancel(subscription_id)
    except (PaymentsUnavailable, stripe.StripeError):
        logger.exception(
            "Subscription %s of a deleted account must be cancelled by hand "
            "in Stripe.",
            subscription_id,
        )


@receiver(pre_delete, sender=BillingAccount)
def _stop_paying(sender: Any, instance: BillingAccount, **kwargs: Any) -> None:
    """A deleted account pays no more."""
    del sender, kwargs
    if instance.subscription_status in ACTIVE_SUBSCRIPTION:
        subscription_id = instance.subscription_id
        transaction.on_commit(lambda: _cancel(subscription_id))


def next_expiry(user: User) -> datetime | None:
    """When the user's first credits to expire do."""
    return (
        ResearchCredit.objects.filter(
            user=user, remaining__gt=0, expires_at__gt=timezone.now()
        )
        .order_by("expires_at")
        .values_list("expires_at", flat=True)
        .first()
    )
