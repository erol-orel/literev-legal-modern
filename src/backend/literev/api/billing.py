"""The user's credits, the payment pages and Stripe's webhook."""

from __future__ import annotations

import logging

from typing import Any, cast

from django.conf import settings
from django.contrib.auth.models import User
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from literev.libs.billing import credits, offers, payments

logger = logging.getLogger(__name__)

# The languages of the payment pages, as Stripe names them.
CHECKOUT_LOCALES = ("fr", "de", "it", "en")
_NOT_BILLED = {"detail": "Not found."}


def billing_state(user: User) -> dict[str, Any]:
    """What the « Mon abonnement » page shows."""
    if not credits.is_billed(user):
        return {"billed": False}
    remaining = credits.balance(user)
    account = credits.account_of(user)
    expiry = payments.next_expiry(user)
    trial_waits = (
        account.trial_granted_at is None
        and account.access_code_id is None
        and settings.BILLING_TRIAL_RESEARCHES > 0
    )
    return {
        "billed": True,
        "remaining": remaining,
        "next_expiry": expiry.isoformat() if expiry else None,
        "questions_left": credits.questions_left(user),
        "question_max_decisions": settings.BILLING_QUESTION_MAX_DECISIONS,
        "trial_researches": (
            settings.BILLING_TRIAL_RESEARCHES if trial_waits else 0
        ),
        "subscription": {
            "active": (
                account.subscription_status in credits.ACTIVE_SUBSCRIPTION
            ),
            "past_due": account.subscription_status == "past_due",
            "ends": account.subscription_ends,
        },
        "has_invoices": bool(account.stripe_customer_id),
        "payments_ready": payments.payments_ready(),
        "test_mode": payments.is_test_key(),
        "offers": [
            {
                "key": offer.key,
                "price_chf": offer.price_chf,
                "researches": offer.researches,
                "monthly": offer.monthly,
            }
            for offer in offers.offers()
        ],
    }


def payment_required(exc: credits.PaymentRequired) -> Response:
    """The answer to a request the user's credits do not cover."""
    return Response(
        {"detail": str(exc)}, status=status.HTTP_402_PAYMENT_REQUIRED
    )


def _return_url(request: Request) -> str:
    return request.build_absolute_uri(reverse("billing-page"))


class CheckoutSerializer(serializers.Serializer):
    """Validate ``POST /api/project/billing/checkout/``."""

    offer = serializers.CharField(max_length=32)
    language = serializers.ChoiceField(
        choices=CHECKOUT_LOCALES, required=False, default="fr"
    )


class BillingAPIView(APIView):
    """The user's credits, subscription and the offers."""

    permission_classes = [IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response(billing_state(cast(User, request.user)))


class BillingCheckoutAPIView(APIView):
    """Open a payment page for an offer: ``{"url"}``."""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        user = cast(User, request.user)
        if not credits.is_billed(user):
            return Response(_NOT_BILLED, status=status.HTTP_404_NOT_FOUND)
        serializer = CheckoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        offer = offers.find_offer(data["offer"])
        if offer is None:
            return Response(
                {"detail": "This offer does not exist."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            url = payments.start_checkout(
                user, offer, _return_url(request), data["language"]
            )
        except payments.AlreadySubscribed as exc:
            return Response(
                {"detail": str(exc)}, status=status.HTTP_409_CONFLICT
            )
        except payments.PaymentsUnavailable as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"url": url})


class BillingPortalAPIView(APIView):
    """Open Stripe's page of the user's invoices and subscription."""

    permission_classes = [IsAuthenticated]

    def post(self, request: Request) -> Response:
        user = cast(User, request.user)
        if not credits.is_billed(user):
            return Response(_NOT_BILLED, status=status.HTTP_404_NOT_FOUND)
        try:
            url = payments.open_portal(user, _return_url(request))
        except payments.PaymentsUnavailable as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"url": url})


@csrf_exempt
@require_POST
def stripe_webhook(request: HttpRequest) -> HttpResponse:
    """What Stripe tells, trusted by its signature alone.

    400 for a call that is not Stripe's; an error while recording answers
    500, so that Stripe sends the event again.
    """
    try:
        event = payments.read_event(
            request.body, request.headers.get("Stripe-Signature", "")
        )
    except ValueError as exc:
        logger.warning("Webhook call refused: %s", exc)
        return HttpResponse(status=400)
    payments.handle_event(event)
    return HttpResponse(status=200)
