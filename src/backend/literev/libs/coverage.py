"""What the coverage page says of the statute index.

The page lists every court and authority with its number of decisions and
the dates of its oldest and newest ones (``libs.search.get_source_status``,
``GET /api/project/search/sources/``) and, here, the federal statute index:
its acts and articles, when it was built and the date of the catalogue of
acts in force it was built from (what ``manage.py fedlex_status`` reports).
The sources are cached for an hour. Counting the statute index reads every
act version (several seconds), so it is cached for a day and computed again
by ``import_fedlex`` when an import ends (:func:`refresh_statute_coverage`).
"""

from __future__ import annotations

import datetime as dt
import logging

from typing import Any, TypedDict

from django.conf import settings
from django.core.cache import cache
from elasticsearch import ApiError, TransportError

from literev.libs.statutes import elasticsearch_client
from lr_fedlex import article_count, catalogue_source, indexed_versions
from lr_search import alias_state

__all__ = [
    "STATUTE_COVERAGE_TTL",
    "StatuteCoverage",
    "refresh_statute_coverage",
    "statute_coverage",
]

logger = logging.getLogger(__name__)

STATUTE_COVERAGE_CACHE_KEY = "literev:coverage:statutes"
# The index changes only when an import runs, and the import computes the
# coverage again as it ends: a day is the longest it can be out of date.
STATUTE_COVERAGE_TTL = 24 * 3600
# A failing cluster is asked again after a minute.
STATUTE_COVERAGE_FAILURE_TTL = 60


class StatuteCoverage(TypedDict):
    """The statute index as the coverage page shows it."""

    acts: int
    articles: int
    built_on: str | None
    latest_version_date: str | None
    catalogue_in_force_on: str | None


def _built_on(client: Any, indices: tuple[str, ...]) -> str | None:
    """Creation date (UTC) of the newest index behind the alias: a full
    rebuild makes a new one, the daily imports write into it."""
    response = client.indices.get_settings(
        index=",".join(indices), name="index.creation_date"
    )
    body = getattr(response, "body", response) or {}
    created = [
        int(entry["settings"]["index"]["creation_date"])
        for entry in body.values()
        if isinstance(entry, dict)
        and str(
            ((entry.get("settings") or {}).get("index") or {}).get(
                "creation_date", ""
            )
        ).isdigit()
    ]
    if not created:
        return None
    moment = dt.datetime.fromtimestamp(max(created) / 1000, tz=dt.UTC)
    return moment.date().isoformat()


def statute_coverage(client: Any | None = None) -> StatuteCoverage | None:
    """The acts and articles of the statute index and when it was built.

    ``articles`` counts each article once (``lr_fedlex.article_count``),
    ``latest_version_date`` is the most recent consolidated version
    indexed and ``catalogue_in_force_on`` the date of the catalogue of
    acts in force, ``None`` for the packaged one. Cached for
    :data:`STATUTE_COVERAGE_TTL` seconds; ``None`` when the index is
    missing or Elasticsearch cannot be asked (remembered for a minute).
    """
    cached = cache.get(STATUTE_COVERAGE_CACHE_KEY)
    if isinstance(cached, dict):
        return cached.get("statutes")
    return _compute(client)


def refresh_statute_coverage(client: Any | None = None) -> None:
    """Count the statute index again and cache it, whatever is cached:
    ``import_fedlex`` calls it when an import ends, so no visitor of the
    coverage page waits for the count. A count that fails keeps what is
    cached."""
    _compute(client, refresh=True)


def _compute(
    client: Any | None, *, refresh: bool = False
) -> StatuteCoverage | None:
    es = client if client is not None else elasticsearch_client()
    alias = settings.FEDLEX_INDEX
    try:
        state = alias_state(es, alias)
        versions = list(indexed_versions(es, alias)) if state.exists else []
        built_on = _built_on(es, state.indices) if state.exists else None
    except (ApiError, TransportError) as error:
        logger.warning("Statute coverage unknown: %s", type(error).__name__)
        if refresh and isinstance(cache.get(STATUTE_COVERAGE_CACHE_KEY), dict):
            return None
        cache.set(
            STATUTE_COVERAGE_CACHE_KEY,
            {"statutes": None},
            STATUTE_COVERAGE_FAILURE_TTL,
        )
        return None
    coverage: StatuteCoverage | None = None
    if versions:
        size = article_count(versions)
        source = catalogue_source()
        coverage = {
            "acts": size.acts,
            "articles": size.articles,
            "built_on": built_on,
            "latest_version_date": max(
                version.version_date for version in versions
            )
            or None,
            "catalogue_in_force_on": (
                None if source.packaged else source.in_force_on or None
            ),
        }
    cache.set(
        STATUTE_COVERAGE_CACHE_KEY,
        {"statutes": coverage},
        STATUTE_COVERAGE_TTL,
    )
    return coverage
