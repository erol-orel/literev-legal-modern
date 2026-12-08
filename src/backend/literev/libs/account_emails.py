"""Record the account's e-mail address of users created outside allauth.

allauth keeps a user's e-mail addresses in ``EmailAddress`` rows. Users
created with ``createsuperuser`` or the Django admin have ``User.email``
only: the account page would list no address, and adding theirs is refused
(allauth finds it already on the account). allauth's server-rendered e-mail
page created the row when it was opened; its headless API does not, so the
row is created when such a user signs in: unconfirmed, and primary unless
another address is. The user confirms it from the account page.
"""

from __future__ import annotations

from typing import Any

from allauth.account.models import EmailAddress
from allauth.account.signals import user_logged_in
from allauth.account.utils import user_email
from django.contrib.auth.base_user import AbstractBaseUser
from django.dispatch import receiver


@receiver(user_logged_in)
def record_account_email(
    sender: Any, user: AbstractBaseUser, **kwargs: Any
) -> None:
    """Create the ``EmailAddress`` row of ``User.email`` when it is missing.

    Parameters
    ----------
    sender : Any
        The signal sender (unused).
    user : AbstractBaseUser
        The user who just signed in.
    **kwargs : Any
        The rest of allauth's signal arguments (unused).
    """
    email = (user_email(user) or "").strip()
    addresses = EmailAddress.objects.filter(user_id=user.pk)
    if not email or addresses.filter(email__iexact=email).exists():
        return
    EmailAddress.objects.get_or_create(
        user=user,
        email=email.lower(),
        defaults={
            "verified": False,
            "primary": not addresses.filter(primary=True).exists(),
        },
    )
