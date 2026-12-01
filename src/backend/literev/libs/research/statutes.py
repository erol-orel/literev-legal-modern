"""``StatutePort`` for the research engine.

The statute index (``FEDLEX_INDEX``, one document per article and language,
an alias over versioned indexes) is read by
``lr_fedlex.ElasticsearchStatuteStore``. A missing or unhealthy index makes
the store raise; the engine records each failed lookup as a warning and
continues without that article.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings

from lr_contracts.research import StatutePort
from lr_fedlex import ElasticsearchStatuteStore


def build_statute_port(client: Any) -> StatutePort:
    """Return the statute store over ``client`` and ``FEDLEX_INDEX``."""
    store: StatutePort = ElasticsearchStatuteStore(
        client, settings.FEDLEX_INDEX
    )
    return store
