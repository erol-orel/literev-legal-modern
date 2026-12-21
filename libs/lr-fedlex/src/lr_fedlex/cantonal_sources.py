"""The readers of every canton of the cantonal statute index.

:func:`cantonal_sources` gives, for each canton of
:data:`lr_fedlex.CANTONAL_SOURCES`, the source reading its platform, all
sharing one polite client (one request at a time, ``delay`` seconds apart).
"""

from __future__ import annotations

import time

from typing import Callable

import requests

from .blv import BLV_HOST, BlvSource
from .cantonal import CANTONAL_SOURCES, CantonalClient, CantonalSource
from .lexwork import LEXWORK_HOSTS, LexWorkSource
from .rl_ti import RL_HOST, RlSource
from .rsju import RSJU_HOST, RsjuSource
from .rsn import RSN_HOST, RsnSource
from .zhlex import ZHLEX_HOSTS, ZhlexSource

__all__ = ["CANTONAL_HOSTS", "cantonal_sources"]

#: Every host the cantonal readers fetch from.
CANTONAL_HOSTS: tuple[str, ...] = (
    *LEXWORK_HOSTS.values(),
    BLV_HOST,
    RSN_HOST,
    RL_HOST,
    RSJU_HOST,
    *ZHLEX_HOSTS,
)


def cantonal_sources(
    *,
    delay: float = 1.0,
    session: requests.Session | None = None,
    backoff: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, CantonalSource]:
    """The source of each canton of :data:`CANTONAL_SOURCES`.

    ``session``, ``backoff`` and ``sleep`` are those of
    :class:`lr_fedlex.CantonalClient`, replaceable in tests.
    """
    client = CantonalClient(
        CANTONAL_HOSTS,
        session=session,
        delay=delay,
        backoff=backoff,
        sleep=sleep,
    )
    platforms: dict[str, CantonalSource] = {
        "lexwork": LexWorkSource(client),
        "blv": BlvSource(client),
        "rsn": RsnSource(client),
        "rl": RlSource(client),
        "rsju": RsjuSource(client),
        "zhlex": ZhlexSource(client),
    }
    return {
        canton: platforms[platform]
        for canton, platform in CANTONAL_SOURCES.items()
    }
