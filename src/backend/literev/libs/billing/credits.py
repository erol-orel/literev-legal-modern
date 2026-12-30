"""Who pays, what they have left, and what a research takes from it.

A user is billed (:func:`is_billed`) when billing is on (or they are one of
``BILLING_TEST_USERS``) and their account is not ``unlimited``. A billed
user's research takes one from their credits, the first to expire first, in
the transaction that creates it (:func:`charge`); a failed research gives it
back (:func:`refund_failed`), the next time the balance is read or when the
research is deleted.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import F, Q, QuerySet, Sum
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils import timezone

from literev.models import (
    AccessCode,
    BillingAccount,
    LegalResearch,
    ResearchCharge,
    ResearchCredit,
)

ACTIVE_SUBSCRIPTION = frozenset({"active", "trialing", "past_due"})


class PaymentRequired(Exception):
    """The user has no credit left for what they ask (HTTP 402)."""

    def __init__(self, message: str = "") -> None:
        super().__init__(
            message
            or "You have no research left. Buy some to start a new one."
        )


class TooManyDecisions(PaymentRequired):
    """A question reads more decisions than a paid question may."""

    def __init__(self, limit: int) -> None:
        super().__init__(
            f"A question can read at most {limit} decisions. Select fewer."
        )


def is_test_user(user: User) -> bool:
    """Whether the payment pages are shown to ``user`` before the launch."""
    return user.get_username() in settings.BILLING_TEST_USERS


def account_of(user: User) -> BillingAccount:
    """The user's billing account, created on first use."""
    return BillingAccount.objects.get_or_create(user=user)[0]


def is_billed(user: User) -> bool:
    """Whether ``user`` pays for what they use."""
    if not user.is_authenticated:
        return False
    if is_test_user(user):
        return True
    return bool(settings.BILLING_ENABLED) and not account_of(user).unlimited


def excluded_sources(user: User) -> tuple[str, ...]:
    """The sources ``user`` cannot read because they pay for the service."""
    excluded: tuple[str, ...] = settings.BILLING_EXCLUDED_SOURCES
    return excluded if excluded and is_billed(user) else ()


def _usable(user: User) -> QuerySet[ResearchCredit]:
    now = timezone.now()
    return ResearchCredit.objects.filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now),
        user=user,
        remaining__gt=0,
    ).order_by(F("expires_at").asc(nulls_last=True), "created_at", "pk")


def _refund(charges: QuerySet[ResearchCharge]) -> int:
    """Give back the researches of ``charges``, each once."""
    given = 0
    with transaction.atomic():
        for charge in charges.select_for_update().filter(
            refunded_at__isnull=True
        ):
            ResearchCharge.objects.filter(pk=charge.pk).update(
                refunded_at=timezone.now()
            )
            # A credit cancelled since (a payment refunded) stays empty.
            given += ResearchCredit.objects.filter(
                pk=charge.credit_id, remaining__lt=F("amount")
            ).update(remaining=F("remaining") + 1)
    return given


def refund_failed(user: User) -> int:
    """Give back the researches of ``user`` that failed."""
    return _refund(
        ResearchCharge.objects.filter(
            credit__user=user, research__status=LegalResearch.STATUS_FAILED
        )
    )


@receiver(pre_delete, sender=LegalResearch)
def _refund_before_deletion(
    sender: Any, instance: LegalResearch, **kwargs: Any
) -> None:
    """A failed research is given back even when deleted straight away."""
    del sender, kwargs
    if instance.status == LegalResearch.STATUS_FAILED:
        _refund(ResearchCharge.objects.filter(research=instance))


def email_confirmed(user: User) -> bool:
    """Whether one of the user's e-mail addresses is confirmed."""
    return EmailAddress.objects.filter(user=user, verified=True).exists()


def grant_trial(user: User) -> bool:
    """Give the free researches of a new user, once, when their e-mail
    address is confirmed (else one person could open accounts without end)
    and they came without an access code."""
    researches = int(settings.BILLING_TRIAL_RESEARCHES)
    account = account_of(user)
    if (
        researches <= 0
        or account.trial_granted_at is not None
        or account.access_code_id is not None
        or not email_confirmed(user)
    ):
        return False
    with transaction.atomic():
        claimed = BillingAccount.objects.filter(
            pk=account.pk, trial_granted_at__isnull=True
        ).update(trial_granted_at=timezone.now())
        if claimed:
            ResearchCredit.objects.create(
                user=user,
                kind=ResearchCredit.KIND_TRIAL,
                amount=researches,
                remaining=researches,
            )
    return bool(claimed)


def balance(user: User) -> int:
    """Researches ``user`` may start now."""
    refund_failed(user)
    grant_trial(user)
    total = _usable(user).aggregate(total=Sum("remaining"))["total"]
    return int(total or 0)


def require_balance(user: User) -> None:
    """Raise :class:`PaymentRequired` for a billed user without credit."""
    if is_billed(user) and balance(user) <= 0:
        raise PaymentRequired


def charge(user: User, research: LegalResearch) -> None:
    """Take one research from the user's credits for ``research``.

    Call it in the transaction that creates ``research``: without credit it
    raises :class:`PaymentRequired`, which undoes the creation.
    """
    if not is_billed(user):
        return
    with transaction.atomic():
        refund_failed(user)
        grant_trial(user)
        credit = _usable(user).select_for_update().first()
        if credit is None:
            raise PaymentRequired
        credit.remaining -= 1
        credit.save(update_fields=["remaining"])
        ResearchCharge.objects.create(credit=credit, research=research)


def questions_allowed(user: User) -> int:
    """Questions to decisions the user's credits, used or not, allow."""
    bought = ResearchCredit.objects.filter(user=user).aggregate(
        total=Sum("amount")
    )["total"]
    return int(bought or 0) * int(settings.BILLING_QUESTIONS_PER_RESEARCH)


def questions_left(user: User) -> int:
    """Questions to decisions ``user`` may still ask."""
    return max(0, questions_allowed(user) - account_of(user).questions_used)


def charge_question(user: User, decisions: int = 0) -> None:
    """Count one question to ``decisions`` decisions (or one keyword
    analysis) of a billed user.

    Raises
    ------
    TooManyDecisions
        Past ``BILLING_QUESTION_MAX_DECISIONS``.
    PaymentRequired
        When the user's credits allow no more.
    """
    if not is_billed(user):
        return
    limit = int(settings.BILLING_QUESTION_MAX_DECISIONS)
    if decisions > limit:
        raise TooManyDecisions(limit)
    grant_trial(user)
    counted = BillingAccount.objects.filter(
        pk=account_of(user).pk, questions_used__lt=questions_allowed(user)
    ).update(questions_used=F("questions_used") + 1)
    if not counted:
        raise PaymentRequired(
            "You have no question to decisions left. Buy research to ask more."
        )


def grant(
    user: User,
    *,
    kind: str,
    researches: int,
    reference: str,
    expires_at: datetime | None = None,
    payment_intent: str = "",
) -> bool:
    """Give what a payment bought; ``False`` when ``reference`` already did
    (Stripe delivers an event more than once)."""
    _, created = ResearchCredit.objects.get_or_create(
        reference=reference,
        defaults={
            "user": user,
            "kind": kind,
            "amount": researches,
            "remaining": researches,
            "expires_at": expires_at,
            "payment_intent": payment_intent,
        },
    )
    return created


def cancel_purchase(payment_intent: str) -> int:
    """Empty what a refunded or disputed payment bought."""
    if not payment_intent:
        return 0
    return ResearchCredit.objects.filter(
        payment_intent=payment_intent, remaining__gt=0
    ).update(remaining=0)


# Access codes ------------------------------------------------------------------


def find_code(written: str) -> AccessCode | None:
    """The access code ``written``, when it may still open an account."""
    code = AccessCode.objects.filter(code=written.strip(), active=True).first()
    if code is None:
        return None
    if code.expires_at is not None and code.expires_at <= timezone.now():
        return None
    if (
        code.max_accounts is not None
        and code.accounts.count() >= code.max_accounts
    ):
        return None
    return code


def open_account(
    user: User, *, code: AccessCode | None = None, unlimited: bool = False
) -> BillingAccount:
    """The account of a user who just signed up, with what their code gives."""
    with transaction.atomic():
        account, created = BillingAccount.objects.get_or_create(
            user=user,
            defaults={
                "unlimited": unlimited or bool(code and code.unlimited),
                "access_code": code,
            },
        )
        if created and code and not code.unlimited and code.researches:
            ResearchCredit.objects.create(
                user=user,
                kind=ResearchCredit.KIND_CODE,
                amount=code.researches,
                remaining=code.researches,
            )
    return account
