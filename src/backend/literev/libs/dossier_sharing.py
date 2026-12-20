"""Dossiers shared with another user (``DossierShare``).

A viewer sees and works on the research and corpus projects of every owner
who shares theirs; deleting and restarting stay the owner's.
"""

from __future__ import annotations

from django.contrib.auth.models import User

from literev.models import DossierShare


def owner_ids(user: User) -> list[int]:
    """The user's id, then the ids of the users sharing their dossiers."""
    shared = DossierShare.objects.filter(viewer=user).values_list(
        "owner_id", flat=True
    )
    return [user.pk, *sorted(shared)]


def shared_by(user: User, owner: User | None) -> str | None:
    """The owner's username when the dossier is another user's."""
    if owner is None or owner.pk == user.pk:
        return None
    return owner.get_username()
