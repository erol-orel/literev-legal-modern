"""The e-mail that confirms an order, in the buyer's language.

Swiss law wants an online order confirmed by e-mail without delay (LCD art. 3
al. 1 let. s ch. 4). Stripe's own receipt depends on a setting of its
dashboard, so the app sends its own.
"""

from __future__ import annotations

import logging

from typing import Any
from urllib.parse import urljoin

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db import transaction
from django.urls import reverse

logger = logging.getLogger(__name__)

SUBJECTS = {
    "fr": "Confirmation de votre commande",
    "de": "Bestätigung Ihrer Bestellung",
    "it": "Conferma del Suo ordine",
    "en": "Your order is confirmed",
}
# What was bought: once, then every month.
ITEMS = {
    "fr": (
        "Recherches juridiques : {researches}",
        "Abonnement mensuel, recherches par mois : {researches}",
    ),
    "de": (
        "Juristische Recherchen: {researches}",
        "Monatsabonnement, Recherchen pro Monat: {researches}",
    ),
    "it": (
        "Ricerche giuridiche: {researches}",
        "Abbonamento mensile, ricerche al mese: {researches}",
    ),
    "en": (
        "Legal researches: {researches}",
        "Monthly subscription, researches a month: {researches}",
    ),
}
BODIES = {
    "fr": """Bonjour,

Nous avons reçu votre paiement et confirmons votre commande.

{item}
Prix payé : CHF {price}
Référence : {reference}

Vos recherches, vos factures et votre abonnement : {account}
Conditions générales : {terms}

{seller}
""",
    "de": """Guten Tag

Wir haben Ihre Zahlung erhalten und bestätigen Ihre Bestellung.

{item}
Bezahlter Preis: CHF {price}
Referenz: {reference}

Ihre Recherchen, Rechnungen und Ihr Abonnement: {account}
Allgemeine Geschäftsbedingungen: {terms}

{seller}
""",
    "it": """Buongiorno,

abbiamo ricevuto il Suo pagamento e confermiamo il Suo ordine.

{item}
Prezzo pagato: CHF {price}
Riferimento: {reference}

Le Sue ricerche, le Sue fatture e il Suo abbonamento: {account}
Condizioni generali: {terms}

{seller}
""",
    "en": """Hello,

We have received your payment and confirm your order.

{item}
Price paid: CHF {price}
Reference: {reference}

Your researches, invoices and subscription: {account}
Terms and conditions: {terms}

{seller}
""",
}


def seller() -> str:
    """The seller's name, address, UID and e-mail address, one per line."""
    lines = (
        "LiteRev Legal",
        settings.LEGAL_NAME,
        settings.LEGAL_ADDRESS,
        settings.LEGAL_UID,
        settings.LEGAL_EMAIL,
    )
    return "\n".join(line for line in lines if line)


def _send(user_id: int, address: str, subject: str, body: str) -> None:
    try:
        send_mail(subject, body, None, [address])
    except (
        Exception
    ):  # The payment is recorded: a mail failure undoes nothing.
        logger.exception(
            "The order of user %s was not confirmed by e-mail.", user_id
        )


def confirm_order(
    user: User, session: dict[str, Any], researches: int, *, monthly: bool
) -> None:
    """Confirm a paid Checkout ``session`` to ``user``, once the payment is
    recorded. The links are those of the site the user paid from."""
    if not user.email:
        return
    language = str((session.get("metadata") or {}).get("language", ""))
    if language not in BODIES:
        language = "fr"
    site = str(session.get("success_url") or "")
    body = BODIES[language].format(
        item=ITEMS[language][monthly].format(researches=researches),
        price=f"{int(session.get('amount_total') or 0) / 100:.2f}",
        reference=session.get("id", ""),
        account=urljoin(site, reverse("billing-page")),
        terms=urljoin(site, reverse("terms-page")),
        seller=seller(),
    )
    subject = f"LiteRev Legal: {SUBJECTS[language]}"
    transaction.on_commit(lambda: _send(user.pk, user.email, subject, body))
