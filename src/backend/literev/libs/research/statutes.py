"""``StatutePort`` for the research engine.

The statute index (``FEDLEX_INDEX``, one document per article and language)
is read by ``lr_fedlex.ElasticsearchStatuteStore``. When ``lr_fedlex`` is not
installed the research still runs, without statutes: the factory returns
:class:`EmptyStatutePort` and logs a warning.
"""

from __future__ import annotations

import logging

from typing import Any

from django.conf import settings

from lr_contracts.research import StatuteArticle, StatutePort

logger = logging.getLogger(__name__)

DEFAULT_FEDLEX_INDEX = "fedlex_articles"


class EmptyStatutePort:
    """A ``StatutePort`` that knows no statute."""

    def get(
        self, act: str, article: str, *, lang: str
    ) -> StatuteArticle | None:
        """Return ``None``: no article is known."""
        return None

    def search(
        self, query: str, *, lang: str, size: int = 10
    ) -> list[StatuteArticle]:
        """Return no article."""
        return []


def fedlex_index() -> str:
    """The statute index name (``FEDLEX_INDEX``, default ``fedlex_articles``)."""
    return str(getattr(settings, "FEDLEX_INDEX", "") or DEFAULT_FEDLEX_INDEX)


def build_statute_port(client: Any) -> StatutePort:
    """Return the statute port over ``client`` and the Fedlex index.

    Falls back to :class:`EmptyStatutePort` with a warning when ``lr_fedlex``
    cannot be imported.
    """
    try:
        from lr_fedlex import ElasticsearchStatuteStore
    except ImportError:
        logger.warning(
            "lr_fedlex is not installed: the legal research runs without "
            "statutes."
        )
        return EmptyStatutePort()
    store: StatutePort = ElasticsearchStatuteStore(client, fedlex_index())
    return store
