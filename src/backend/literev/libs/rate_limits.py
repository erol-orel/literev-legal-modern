"""Hourly per-user limits on the endpoints that call a language model.

Each call made in the web request (key questions, Boolean query, theme
summary) costs a paid model call: a stolen session or a script left running
must not make them without end. A counter per user and endpoint lives in
the cache for an hour from the first call of the window.
"""

from __future__ import annotations

from django.contrib.auth.models import User
from django.core.cache import cache

WINDOW_S = 3600


class HourlyLimitExceeded(Exception):
    """The user called the endpoint too often this hour (HTTP 429)."""


def count_hourly_call(scope: str, user: User) -> int:
    """Count one call in the user's hourly window and return the count.

    Parameters
    ----------
    scope : str
        The endpoint's name, e.g. ``"research-intake"``.
    user : User
        The user calling.

    Returns
    -------
    int
        The calls of the window, this one included.
    """
    key = f"{scope}:{user.pk}"
    cache.add(key, 0, WINDOW_S)
    try:
        return int(cache.incr(key))
    except ValueError:
        # The key expired between add and incr: this call opens a window.
        cache.set(key, 1, WINDOW_S)
        return 1


def check_hourly_limit(scope: str, user: User, limit: int) -> None:
    """Count one call and refuse it past ``limit`` calls this hour.

    Parameters
    ----------
    scope : str
        The endpoint's name.
    user : User
        The user calling.
    limit : int
        Calls allowed per hour.

    Raises
    ------
    HourlyLimitExceeded
        When this call is over the limit.
    """
    if count_hourly_call(scope, user) > limit:
        raise HourlyLimitExceeded(
            "Too many requests this hour. Try again later."
        )
