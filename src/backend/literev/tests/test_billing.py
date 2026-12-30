"""Paid access: codes, credits, charges and what Stripe tells.

No test reaches Stripe: the payment pages are asked of a fake client, whose
parameters ``STRIPE_MOCK_URL`` (Stripe's own simulator) checks when set.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import os
import time

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import stripe

from allauth.account.models import EmailAddress
from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from literev.libs.billing import credits, offers, payments
from literev.libs.research import runner, service
from literev.models import (
    AccessCode,
    BillingAccount,
    LegalResearch,
    Project,
    ResearchCharge,
    ResearchCredit,
)
from literev.signup_forms import LegalSignupForm, signup_open

DELAY = "literev.tasks.run_legal_research.delay"
WEBHOOK_SECRET = "whsec_test"
BILLING = {
    "BILLING_ENABLED": True,
    "BILLING_TEST_USERS": frozenset(),
    "BILLING_EXCLUDED_SOURCES": ("echr",),
    "BILLING_TRIAL_RESEARCHES": 2,
    "BILLING_QUESTIONS_PER_RESEARCH": 5,
    "BILLING_QUESTION_MAX_DECISIONS": 20,
    "BILLING_SINGLE_PRICE_CHF": 9,
    "BILLING_PACK_PRICE_CHF": 70,
    "BILLING_PACK_RESEARCHES": 10,
    "BILLING_MONTHLY_PRICE_CHF": 79,
    "BILLING_MONTHLY_RESEARCHES": 30,
    "STRIPE_SECRET_KEY": "sk_test_123",
    "STRIPE_WEBHOOK_SECRET": WEBHOOK_SECRET,
    "STRIPE_LIVE_MODE": False,
}
billing = override_settings(**BILLING)


def _user(name: str = "lawyer", confirmed: bool = False) -> User:
    user = User.objects.create_user(name, f"{name}@example.test", "pw")
    EmailAddress.objects.create(
        user=user, email=user.email, primary=True, verified=confirmed
    )
    return user


def _credit(user: User, researches: int = 1, **fields: Any) -> ResearchCredit:
    return ResearchCredit.objects.create(
        user=user,
        kind=fields.pop("kind", ResearchCredit.KIND_GIFT),
        amount=fields.pop("amount", researches),
        remaining=researches,
        **fields,
    )


def _start(user: User, **fields: Any) -> LegalResearch:
    LegalResearch.objects.filter(
        status__in=LegalResearch.ACTIVE_STATUSES
    ).update(status=LegalResearch.STATUS_COMPLETED)
    with patch(DELAY):
        return service.create_research(
            user,
            question="Quelle indemnité après un licenciement abusif ?",
            sources=fields.get("sources", []),
            languages=[],
        )


@billing
class CreditTests(TestCase):
    def test_a_research_takes_the_credit_that_expires_first(self) -> None:
        user = _user()
        later = _credit(user)
        soon = _credit(
            user, expires_at=timezone.now() + datetime.timedelta(days=3)
        )
        _credit(user, expires_at=timezone.now() - datetime.timedelta(days=1))
        self.assertEqual(credits.balance(user), 2)
        research = _start(user)
        soon.refresh_from_db()
        later.refresh_from_db()
        self.assertEqual((soon.remaining, later.remaining), (0, 1))
        charge = ResearchCharge.objects.get()
        self.assertEqual((charge.credit, charge.research), (soon, research))

    def test_without_credit_nothing_is_created(self) -> None:
        user = _user()
        with self.assertRaises(credits.PaymentRequired):
            _start(user)
        self.assertFalse(LegalResearch.objects.exists())

    def test_a_failed_research_is_given_back_once(self) -> None:
        user = _user()
        _credit(user)
        research = _start(user)
        self.assertEqual(credits.balance(user), 0)
        research.status = LegalResearch.STATUS_FAILED
        research.save()
        self.assertEqual(credits.balance(user), 1)
        self.assertEqual(credits.balance(user), 1)
        research.delete()
        self.assertEqual(credits.balance(user), 1)

    def test_a_failed_research_deleted_at_once_is_given_back(self) -> None:
        user = _user()
        _credit(user)
        research = _start(user)
        research.status = LegalResearch.STATUS_FAILED
        research.save()
        research.delete()
        self.assertEqual(credits.balance(user), 1)

    def test_a_completed_research_deleted_is_not_given_back(self) -> None:
        user = _user()
        _credit(user)
        research = _start(user)
        research.status = LegalResearch.STATUS_COMPLETED
        research.save()
        research.delete()
        self.assertEqual(credits.balance(user), 0)

    def test_the_trial_waits_for_the_confirmed_address(self) -> None:
        user = _user()
        self.assertEqual(credits.balance(user), 0)
        EmailAddress.objects.filter(user=user).update(verified=True)
        self.assertEqual(credits.balance(user), 2)
        self.assertEqual(credits.balance(user), 2)

    def test_unlimited_users_never_pay(self) -> None:
        user = _user()
        BillingAccount.objects.create(user=user, unlimited=True)
        _start(user)
        self.assertFalse(ResearchCharge.objects.exists())

    def test_questions_are_counted_on_the_credits(self) -> None:
        user = _user()
        _credit(user)
        for _ in range(5):
            credits.charge_question(user, 20)
        with self.assertRaises(credits.PaymentRequired):
            credits.charge_question(user, 1)
        with self.assertRaises(credits.TooManyDecisions):
            credits.charge_question(user, 21)

    def test_paying_users_do_not_read_the_excluded_sources(self) -> None:
        user = _user()
        _credit(user, 3)
        research = _start(user)
        self.assertEqual(research.options["excluded_sources"], ["echr"])
        with patch.object(
            runner, "deployed_sources", side_effect=lambda keys: keys
        ):
            options = runner.engine_options(research)
        self.assertNotIn("echr", options["sources"])
        self.assertIn("atf", options["sources"])
        self.assertFalse(options["include_international"])
        chosen = _start(user, sources=["atf", "echr"])
        self.assertEqual(chosen.options["sources"], ["atf"])
        with self.assertRaises(service.SourcesNotIncluded):
            _start(user, sources=["echr"])
        self.assertEqual(credits.balance(user), 1)


@override_settings(**{**BILLING, "BILLING_ENABLED": False})
class BillingOffTests(TestCase):
    def test_nobody_pays(self) -> None:
        user = _user()
        research = _start(user)
        self.assertNotIn("excluded_sources", research.options)
        self.assertFalse(BillingAccount.objects.exists())
        self.assertFalse(credits.is_billed(user))

    @override_settings(BILLING_TEST_USERS=frozenset({"tester"}))
    def test_but_the_test_users_even_unlimited(self) -> None:
        tester = _user("tester")
        BillingAccount.objects.create(user=tester, unlimited=True)
        self.assertTrue(credits.is_billed(tester))
        self.assertFalse(credits.is_billed(_user("other")))


class SignUpCodeTests(TestCase):
    def _form(self, code: str) -> LegalSignupForm:
        return LegalSignupForm(data={"secret_code": code})

    def _sign_up(self, code: str, name: str = "new") -> BillingAccount:
        form = self._form(code)
        self.assertTrue(form.is_valid(), form.errors)
        user = _user(name)
        form.signup(MagicMock(), user)
        return BillingAccount.objects.get(user=user)

    @override_settings(BILLING_ENABLED=False, SIGNUP_SECRET_CODE="house")
    def test_without_billing_a_code_is_required(self) -> None:
        self.assertTrue(signup_open())
        self.assertFalse(self._form("").is_valid())
        self.assertFalse(self._form("wrong").is_valid())
        self.assertTrue(self._sign_up("house").unlimited)

    @override_settings(BILLING_ENABLED=False, SIGNUP_SECRET_CODE="")
    def test_sign_up_is_closed_without_code_nor_billing(self) -> None:
        AccessCode.objects.create(code="friend")
        self.assertFalse(signup_open())
        self.assertFalse(self._form("friend").is_valid())
        self.assertFalse(self._form("").is_valid())

    @override_settings(**BILLING, SIGNUP_SECRET_CODE="house")
    def test_with_billing_the_code_says_what_is_free(self) -> None:
        self.assertFalse(self._form("wrong").is_valid())
        AccessCode.objects.create(code="friend")
        AccessCode.objects.create(code="ten", unlimited=False, researches=10)
        self.assertTrue(self._sign_up("friend", "a").unlimited)
        self.assertTrue(self._sign_up("house", "b").unlimited)
        limited = self._sign_up("ten", "c")
        self.assertFalse(limited.unlimited)
        EmailAddress.objects.filter(user=limited.user).update(verified=True)
        # The code's researches, not the trial's on top.
        self.assertEqual(credits.balance(limited.user), 10)
        paying = self._sign_up("", "d")
        self.assertFalse(paying.unlimited)

    @override_settings(**BILLING, SIGNUP_SECRET_CODE="")
    def test_a_spent_or_expired_code_opens_nothing(self) -> None:
        AccessCode.objects.create(code="one", max_accounts=1)
        AccessCode.objects.create(
            code="old", expires_at=timezone.now() - datetime.timedelta(days=1)
        )
        AccessCode.objects.create(code="off", active=False)
        self._sign_up("one")
        for code in ("one", "old", "off"):
            self.assertFalse(self._form(code).is_valid(), code)


# Stripe ------------------------------------------------------------------------


def _event(kind: str, told: dict[str, Any], live: bool = False) -> bytes:
    return json.dumps(
        {
            "id": "evt_1",
            "object": "event",
            "type": kind,
            "livemode": live,
            "data": {"object": told},
        }
    ).encode()


def _session(**fields: Any) -> dict[str, Any]:
    return {
        "id": "cs_1",
        "object": "checkout.session",
        "mode": "payment",
        "payment_status": "paid",
        "customer": "cus_1",
        "payment_intent": "pi_1",
        "metadata": {"offer": "pack", "researches": "10"},
        **fields,
    }


def _invoice(identifier: str = "in_1", **fields: Any) -> dict[str, Any]:
    end = int(time.time()) + 30 * 86400
    return {
        "id": identifier,
        "object": "invoice",
        "customer": "cus_1",
        "billing_reason": "subscription_create",
        "parent": {
            "subscription_details": {
                "subscription": "sub_1",
                "metadata": {"offer": "monthly", "researches": "30"},
            }
        },
        "lines": {"data": [{"period": {"start": 0, "end": end}}]},
        **fields,
    }


@billing
class WebhookTests(TestCase):
    def setUp(self) -> None:
        self.user = _user()
        self.account = BillingAccount.objects.create(
            user=self.user, stripe_customer_id="cus_1"
        )

    def _post(self, payload: bytes, secret: str = WEBHOOK_SECRET) -> int:
        stamp = int(time.time())
        signature = hmac.new(
            secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256
        ).hexdigest()
        return int(
            self.client.post(
                reverse("stripe-webhook"),
                payload,
                content_type="application/json",
                headers={"Stripe-Signature": f"t={stamp},v1={signature}"},
            ).status_code
        )

    def test_a_payment_gives_its_researches_once(self) -> None:
        event = _event("checkout.session.completed", _session())
        self.assertEqual(self._post(event), 200)
        self.assertEqual(self._post(event), 200)
        self.assertEqual(credits.balance(self.user), 10)

    def test_an_order_is_confirmed_by_e_mail_once(self) -> None:
        metadata = {"offer": "pack", "researches": "10", "language": "de"}
        session = _session(
            metadata=metadata,
            amount_total=7000,
            success_url="https://app.test/billing/?payment=done",
        )
        event = _event("checkout.session.completed", session)
        with (
            override_settings(LEGAL_NAME="Beispiel Recht"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self._post(event)
            self._post(event)
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.to, [self.user.email])
        self.assertIn("Bestätigung", sent.subject)
        for told in (
            "Recherchen: 10",
            "CHF 70.00",
            "https://app.test/legal/terms/",
            "Beispiel Recht",
        ):
            self.assertIn(told, sent.body)

    def test_a_subscription_is_confirmed_and_a_mail_failure_harmless(
        self,
    ) -> None:
        metadata = {"offer": "monthly", "researches": "30"}
        session = _session(
            mode="subscription", metadata=metadata, amount_total=7900
        )
        event = _event("checkout.session.completed", session)
        with self.captureOnCommitCallbacks(execute=True):
            self._post(event)
        self.assertIn("Abonnement mensuel", mail.outbox[0].body)
        # Its researches come with the invoice.
        self.assertEqual(credits.balance(self.user), 0)
        paid = _event("checkout.session.completed", _session())
        with (
            patch(
                "literev.libs.billing.confirmation.send_mail",
                side_effect=OSError("refused"),
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.assertEqual(self._post(paid), 200)
        self.assertEqual(credits.balance(self.user), 10)

    def test_a_payment_is_matched_by_its_user_too(self) -> None:
        metadata = {"researches": "1", "user": str(self.user.pk)}
        paid = _session(customer="cus_unknown", metadata=metadata)
        self._post(_event("checkout.session.completed", paid))
        self.assertEqual(credits.balance(self.user), 1)
        nobody = _session(id="cs_2", customer=None, metadata={"user": "x"})
        self.assertEqual(
            self._post(_event("checkout.session.completed", nobody)), 200
        )

    def test_a_call_that_is_not_stripe_s_is_refused(self) -> None:
        event = _event("checkout.session.completed", _session())
        self.assertEqual(self._post(event, secret="whsec_other"), 400)
        response = self.client.post(
            reverse("stripe-webhook"), event, content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            self.client.get("/api/project/billing/stripe/").status_code, 405
        )
        self.assertEqual(credits.balance(self.user), 0)

    def test_an_event_of_the_other_mode_is_refused(self) -> None:
        live = _event("checkout.session.completed", _session(), live=True)
        self.assertEqual(self._post(live), 400)
        with override_settings(
            STRIPE_SECRET_KEY="sk_live_1", STRIPE_LIVE_MODE=True
        ):
            self.assertEqual(self._post(live), 200)
            test = _event("checkout.session.completed", _session(id="cs_2"))
            self.assertEqual(self._post(test), 400)
        self.assertEqual(credits.balance(self.user), 10)

    def test_an_unpaid_session_gives_nothing_until_paid(self) -> None:
        waiting = _session(payment_status="unpaid")
        self._post(_event("checkout.session.completed", waiting))
        self.assertEqual(credits.balance(self.user), 0)
        self._post(
            _event("checkout.session.async_payment_succeeded", _session())
        )
        self.assertEqual(credits.balance(self.user), 10)

    def test_a_month_gives_its_researches_until_it_ends(self) -> None:
        self._post(_event("invoice.paid", _invoice()))
        self._post(_event("invoice.paid", _invoice()))
        credit = ResearchCredit.objects.get()
        self.assertEqual((credit.amount, credit.kind), (30, "subscription"))
        assert credit.expires_at is not None
        left = credit.expires_at - timezone.now()
        self.assertEqual(left.days, 31)
        renewed = _invoice("in_2", billing_reason="subscription_cycle")
        self._post(_event("invoice.paid", renewed))
        self.assertEqual(credits.balance(self.user), 60)

    def test_other_invoices_give_nothing(self) -> None:
        self._post(_event("invoice.paid", _invoice(parent=None)))
        self._post(_event("invoice.paid", _invoice(billing_reason="manual")))
        self._post(_event("invoice.paid", _invoice(customer="cus_other")))
        self.assertEqual(credits.balance(self.user), 0)

    def test_the_subscription_is_followed(self) -> None:
        subscription = {
            "id": "sub_1",
            "customer": "cus_1",
            "status": "active",
            "cancel_at_period_end": True,
        }
        self._post(_event("customer.subscription.updated", subscription))
        self.account.refresh_from_db()
        self.assertEqual(self.account.subscription_status, "active")
        self.assertTrue(self.account.subscription_ends)
        # The end of an earlier subscription does not end this one.
        old = {**subscription, "id": "sub_0", "status": "canceled"}
        self._post(_event("customer.subscription.deleted", old))
        self.account.refresh_from_db()
        self.assertEqual(self.account.subscription_id, "sub_1")
        ended = {**subscription, "status": "canceled"}
        self._post(_event("customer.subscription.deleted", ended))
        self.account.refresh_from_db()
        self.assertEqual(self.account.subscription_status, "canceled")

    def test_a_refunded_payment_empties_its_credit(self) -> None:
        self._post(_event("checkout.session.completed", _session()))
        research = _start(self.user)
        self._post(
            _event(
                "charge.refunded", {"payment_intent": "pi_1", "refunded": True}
            )
        )
        self.assertEqual(credits.balance(self.user), 0)
        research.status = LegalResearch.STATUS_COMPLETED
        research.save()
        part = {"payment_intent": "pi_1", "refunded": False}
        ResearchCredit.objects.update(remaining=4)
        self._post(_event("charge.refunded", part))
        self.assertEqual(credits.balance(self.user), 4)

    def test_a_deleted_account_stops_paying(self) -> None:
        BillingAccount.objects.filter(user=self.user).update(
            subscription_id="sub_1", subscription_status="active"
        )
        with (
            patch.object(payments, "_client") as client,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.user.delete()
        client().v1.subscriptions.cancel.assert_called_once_with("sub_1")


@billing
class BillingApiTests(APITestCase):
    def setUp(self) -> None:
        self.user = _user(confirmed=True)
        self.client.force_authenticate(self.user)

    def _checkout(self, offer: str) -> Any:
        return self.client.post(
            reverse("api-billing-checkout"),
            {"offer": offer, "language": "de"},
            format="json",
        )

    def test_the_state_shows_credits_and_offers(self) -> None:
        state = self.client.get(reverse("api-billing")).json()
        self.assertEqual((state["billed"], state["remaining"]), (True, 2))
        self.assertEqual(state["questions_left"], 10)
        self.assertEqual(
            [(o["key"], o["price_chf"]) for o in state["offers"]],
            [("single", 9), ("pack", 70), ("monthly", 79)],
        )
        self.assertTrue(state["test_mode"])

    def test_free_users_see_no_offer(self) -> None:
        BillingAccount.objects.create(user=self.user, unlimited=True)
        self.assertEqual(
            self.client.get(reverse("api-billing")).json(), {"billed": False}
        )
        self.assertEqual(self._checkout("single").status_code, 404)

    def test_signed_out_visitors_get_nothing(self) -> None:
        self.client.force_authenticate(None)
        for name in ("api-billing", "api-billing-checkout"):
            self.assertIn(
                self.client.post(reverse(name)).status_code, (401, 403)
            )

    def test_a_payment_page_is_opened(self) -> None:
        with patch.object(payments, "_client") as client:
            client().v1.customers.create.return_value = MagicMock(id="cus_9")
            sessions = client().v1.checkout.sessions.create
            sessions.return_value = MagicMock(url="https://pay.test/1")
            response = self._checkout("monthly")
            self._checkout("single")
        self.assertEqual(response.json(), {"url": "https://pay.test/1"})
        client().v1.customers.create.assert_called_once()
        monthly = sessions.call_args_list[0].kwargs["params"]
        self.assertEqual(monthly["mode"], "subscription")
        self.assertEqual(monthly["customer"], "cus_9")
        self.assertEqual(monthly["locale"], "de")
        price = monthly["line_items"][0]["price_data"]
        self.assertEqual(
            (price["unit_amount"], price["currency"]), (7900, "chf")
        )
        self.assertEqual(
            monthly["subscription_data"]["metadata"]["researches"], "30"
        )
        self.assertNotIn("payment_method_types", monthly)

    def test_one_subscription_at_a_time(self) -> None:
        BillingAccount.objects.create(
            user=self.user, subscription_status="active"
        )
        self.assertEqual(self._checkout("monthly").status_code, 409)

    def test_refusals(self) -> None:
        self.assertEqual(self._checkout("gold").status_code, 400)
        with override_settings(STRIPE_SECRET_KEY=""):
            self.assertEqual(self._checkout("single").status_code, 503)
        with override_settings(STRIPE_SECRET_KEY="sk_live_1"):
            # Real money only once STRIPE_LIVE_MODE says so.
            self.assertEqual(self._checkout("single").status_code, 503)
        with (
            override_settings(
                STRIPE_SECRET_KEY="sk_live_1",
                STRIPE_LIVE_MODE=True,
                LEGAL_NAME="Exemple Droit",
                LEGAL_ADDRESS="",
            ),
            patch.object(payments, "_client") as client,
        ):
            # Nor without the seller's address on the site.
            self.assertEqual(self._checkout("single").status_code, 503)
            with override_settings(LEGAL_ADDRESS="Rue du Test 1, Genève"):
                self.assertTrue(payments.can_sell())
        with patch.object(payments, "_client") as client:
            client().v1.customers.create.side_effect = stripe.APIError("down")
            self.assertEqual(self._checkout("single").status_code, 503)

    def test_a_research_without_credit_answers_402(self) -> None:
        body = {"question": "Quelle indemnité après un congé abusif ?"}
        with patch(DELAY):
            for _ in range(2):
                created = self.client.post(
                    reverse("api-research"), body, format="json"
                )
                self.assertEqual(created.status_code, 201)
                LegalResearch.objects.update(status="completed")
            refused = self.client.post(
                reverse("api-research"), body, format="json"
            )
        self.assertEqual(refused.status_code, 402)
        intake = self.client.post(
            reverse("api-research-intake"), body, format="json"
        )
        self.assertEqual(intake.status_code, 402)
        rerun = self.client.post(
            reverse(
                "api-research-rerun", args=[LegalResearch.objects.first().pk]
            )
        )
        self.assertEqual(rerun.status_code, 402)

    def test_an_excluded_decision_is_not_shown(self) -> None:
        response = self.client.get(
            reverse("api-decision", args=["echr", "001-1"])
        )
        self.assertEqual(response.status_code, 403)

    def test_a_question_past_the_credits_is_refused(self) -> None:
        project = Project.objects.create(user=self.user, name="p", query="q")
        BillingAccount.objects.create(user=self.user, questions_used=10)
        with patch("literev.api.views.documents_belong_to", return_value=True):
            response = self.client.post(
                reverse("projectrag-by-project", args=[project.pk]),
                {"query": "Quel délai ?", "documents_ids": [1]},
                format="json",
            )
        self.assertEqual(response.status_code, 402)
        account = BillingAccount.objects.get(user=self.user)
        self.assertEqual(account.questions_used, 10)


@pytest.mark.django_db
@pytest.mark.skipif(
    not os.environ.get("STRIPE_MOCK_URL"), reason="STRIPE_MOCK_URL is not set"
)
@billing
def test_stripe_s_simulator_accepts_what_is_sent() -> None:
    """stripe-mock checks every parameter against Stripe's published API."""
    user = _user()
    client = stripe.StripeClient(
        "sk_test_123", base_addresses={"api": os.environ["STRIPE_MOCK_URL"]}
    )
    with patch.object(payments, "_client", return_value=client):
        for offer in offers.offers():
            assert payments.start_checkout(
                user, offer, "https://app.test/billing/", "it"
            )
        assert payments.open_portal(user, "https://app.test/billing/")
        payments._cancel("sub_1")
