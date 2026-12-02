"""``StatutePort`` for the research engine.

The statute index (``FEDLEX_INDEX``, one document per article and language,
an alias over versioned indexes) is read by
``lr_fedlex.ElasticsearchStatuteStore``, wired once in
:func:`literev.libs.statutes.get_statute_store` (also used by the statute
API). A missing or unhealthy index makes the store raise; the engine records
each failed lookup as a warning and continues without that article.
"""

from __future__ import annotations

from typing import Any

from literev.libs.statutes import get_statute_store
from lr_contracts.research import StatutePort


def build_statute_port(client: Any) -> StatutePort:
    """Return the statute store over ``client`` and ``FEDLEX_INDEX``."""
    store: StatutePort = get_statute_store(client)
    return store
