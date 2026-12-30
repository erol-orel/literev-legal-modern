"""The users of before the paid access never pay.

They were let in with the administrator's code: turning billing on must not
ask them for money. The admin can untick ``unlimited`` for one of them.
"""

from django.conf import settings
from django.db import migrations


def free_existing_users(apps, schema_editor):
    """Give every user an unlimited billing account."""
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    BillingAccount = apps.get_model("literev", "BillingAccount")
    known = BillingAccount.objects.values_list("user_id", flat=True)
    BillingAccount.objects.bulk_create(
        BillingAccount(user_id=pk, unlimited=True)
        for pk in User.objects.exclude(pk__in=known).values_list(
            "pk", flat=True
        )
    )


class Migration(migrations.Migration):
    dependencies = [
        ("literev", "0045_paid_access"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(free_existing_users, migrations.RunPython.noop)
    ]
