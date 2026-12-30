"""What a user can buy, read from the settings."""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings

SINGLE = "single"
PACK = "pack"
MONTHLY = "monthly"


@dataclass(frozen=True, slots=True)
class Offer:
    """One thing on sale: ``researches`` for ``price_chf`` francs, once or,
    when ``monthly``, every month."""

    key: str
    price_chf: int
    researches: int
    monthly: bool = False


def offers() -> list[Offer]:
    """The offers, cheapest engagement first; a price of 0 takes one off."""
    listed = [
        Offer(SINGLE, settings.BILLING_SINGLE_PRICE_CHF, 1),
        Offer(
            PACK,
            settings.BILLING_PACK_PRICE_CHF,
            settings.BILLING_PACK_RESEARCHES,
        ),
        Offer(
            MONTHLY,
            settings.BILLING_MONTHLY_PRICE_CHF,
            settings.BILLING_MONTHLY_RESEARCHES,
            monthly=True,
        ),
    ]
    return [o for o in listed if o.price_chf > 0 and o.researches > 0]


def find_offer(key: str) -> Offer | None:
    """The offer named ``key``, when it is on sale."""
    return next((offer for offer in offers() if offer.key == key), None)
