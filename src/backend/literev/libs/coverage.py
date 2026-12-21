"""What the coverage page says of the statute and commentary indexes.

The page lists every court and authority with its number of decisions and
the dates of its oldest and newest ones (``libs.search.get_source_status``,
``GET /api/project/search/sources/``) and, here, the federal statute index:
its acts and articles, when it was built and the date of the catalogue of
acts in force it was built from (what ``manage.py fedlex_status`` reports),
the Geneva statute index (``settings.RSGE_INDEX``) the same way, without
a catalogue date, and the cantonal one (``settings.CANTONAL_INDEX``) canton
by canton. The sources are cached for an hour. Counting a statute
index reads every act version (several seconds), so it is cached for a day
and computed again by ``import_fedlex``, ``import_silgeneve`` and
``import_cantonal_statutes`` when an import ends (:func:`refresh_statute_coverage`,
:func:`refresh_geneva_statute_coverage`,
:func:`refresh_cantonal_statute_coverage`).

The commentaries of onlinekommentar.ch (legal doctrine) are counted the same
way: works, those on an act of the statute index, the acts they comment,
their margin paragraphs and the most recent one; cached for a day and
computed again by ``import_commentaries`` (:func:`refresh_commentary_coverage`).
"""

from __future__ import annotations

import datetime as dt
import logging

from typing import Any, NotRequired, TypedDict

from django.conf import settings
from django.core.cache import cache
from elasticsearch import ApiError, TransportError

from literev.libs.commentaries import commentary_store
from literev.libs.statutes import elasticsearch_client
from lr_fedlex import (
    article_count,
    catalogue_source,
    indexed_versions,
    split_cantonal_sr,
)
from lr_search import alias_state

__all__ = [
    "STATUTE_COVERAGE_TTL",
    "CantonalCoverage",
    "CommentaryCoverage",
    "StatuteCoverage",
    "cantonal_statute_coverage",
    "commentary_coverage",
    "geneva_statute_coverage",
    "refresh_cantonal_statute_coverage",
    "refresh_commentary_coverage",
    "refresh_geneva_statute_coverage",
    "refresh_statute_coverage",
    "statute_coverage",
]

logger = logging.getLogger(__name__)

STATUTE_COVERAGE_CACHE_KEY = "literev:coverage:statutes"
GENEVA_COVERAGE_CACHE_KEY = "literev:coverage:geneva_statutes"
CANTONAL_COVERAGE_CACHE_KEY = "literev:coverage:cantonal_statutes"
COMMENTARY_COVERAGE_CACHE_KEY = "literev:coverage:commentaries"
# The index changes only when an import runs, and the import computes the
# coverage again as it ends: a day is the longest it can be out of date.
STATUTE_COVERAGE_TTL = 24 * 3600
# A failing cluster is asked again after a minute.
STATUTE_COVERAGE_FAILURE_TTL = 60


class StatuteCoverage(TypedDict):
    """A statute index as the coverage page shows it; only the federal
    one has the date of a catalogue of acts in force."""

    acts: int
    articles: int
    built_on: str | None
    latest_version_date: str | None
    catalogue_in_force_on: NotRequired[str | None]


class CantonalCoverage(StatuteCoverage):
    """One canton's acts in the cantonal statute index."""

    canton: str


class CommentaryCoverage(TypedDict):
    """The commentary index as the coverage page shows it."""

    commentaries: int
    mapped: int
    acts: int
    paragraphs: int
    latest_date: str | None
    built_on: str | None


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
    return _compute(client, settings.FEDLEX_INDEX)


def geneva_statute_coverage(
    client: Any | None = None,
) -> StatuteCoverage | None:
    """The acts and articles of the Geneva statute index
    (``settings.RSGE_INDEX``) and when it was built, cached like
    :func:`statute_coverage`; ``None`` when it is missing or unavailable."""
    cached = cache.get(GENEVA_COVERAGE_CACHE_KEY)
    if isinstance(cached, dict):
        return cached.get("statutes")
    return _compute(client, settings.RSGE_INDEX, GENEVA_COVERAGE_CACHE_KEY)


def refresh_statute_coverage(client: Any | None = None) -> None:
    """Count the statute index again and cache it, whatever is cached:
    ``import_fedlex`` calls it when an import ends, so no visitor of the
    coverage page waits for the count. A count that fails keeps what is
    cached."""
    _compute(client, settings.FEDLEX_INDEX, refresh=True)


def refresh_geneva_statute_coverage(client: Any | None = None) -> None:
    """:func:`refresh_statute_coverage` for the Geneva statute index
    (``import_silgeneve``)."""
    _compute(
        client, settings.RSGE_INDEX, GENEVA_COVERAGE_CACHE_KEY, refresh=True
    )


def _compute(
    client: Any | None,
    alias: str,
    key: str = STATUTE_COVERAGE_CACHE_KEY,
    *,
    refresh: bool = False,
) -> StatuteCoverage | None:
    """Count the index behind ``alias`` and cache it under ``key``; the
    federal index (``key`` :data:`STATUTE_COVERAGE_CACHE_KEY`) also gives
    the date of its catalogue."""
    es = client if client is not None else elasticsearch_client()
    try:
        state = alias_state(es, alias)
        versions = list(indexed_versions(es, alias)) if state.exists else []
        built_on = _built_on(es, state.indices) if state.exists else None
    except (ApiError, TransportError) as error:
        logger.warning(
            "Statute coverage of %s unknown: %s", alias, type(error).__name__
        )
        if refresh and isinstance(cache.get(key), dict):
            return None
        cache.set(key, {"statutes": None}, STATUTE_COVERAGE_FAILURE_TTL)
        return None
    coverage: StatuteCoverage | None = None
    if versions:
        size = article_count(versions)
        coverage = {
            "acts": size.acts,
            "articles": size.articles,
            "built_on": built_on,
            "latest_version_date": max(
                version.version_date for version in versions
            )
            or None,
        }
        if key == STATUTE_COVERAGE_CACHE_KEY:
            source = catalogue_source()
            coverage["catalogue_in_force_on"] = (
                None if source.packaged else source.in_force_on or None
            )
    cache.set(key, {"statutes": coverage}, STATUTE_COVERAGE_TTL)
    return coverage


def cantonal_statute_coverage(
    client: Any | None = None,
) -> list[CantonalCoverage] | None:
    """The acts and articles of each canton of the cantonal statute index
    (``settings.CANTONAL_INDEX``), by canton code, cached like
    :func:`statute_coverage`; ``None`` when it is missing or unavailable."""
    cached = cache.get(CANTONAL_COVERAGE_CACHE_KEY)
    if isinstance(cached, dict):
        return cached.get("cantons")
    return _compute_cantonal(client)


def refresh_cantonal_statute_coverage(client: Any | None = None) -> None:
    """:func:`refresh_statute_coverage` for the cantonal statute index
    (``import_cantonal_statutes``)."""
    _compute_cantonal(client, refresh=True)


def _compute_cantonal(
    client: Any | None, *, refresh: bool = False
) -> list[CantonalCoverage] | None:
    es = client if client is not None else elasticsearch_client()
    alias = settings.CANTONAL_INDEX
    key = CANTONAL_COVERAGE_CACHE_KEY
    try:
        state = alias_state(es, alias)
        versions = list(indexed_versions(es, alias)) if state.exists else []
        built_on = _built_on(es, state.indices) if state.exists else None
    except (ApiError, TransportError) as error:
        logger.warning(
            "Statute coverage of %s unknown: %s", alias, type(error).__name__
        )
        if refresh and isinstance(cache.get(key), dict):
            return None
        cache.set(key, {"cantons": None}, STATUTE_COVERAGE_FAILURE_TTL)
        return None
    by_canton: dict[str, list[Any]] = {}
    for version in versions:
        located = split_cantonal_sr(version.sr)
        if located is not None:
            by_canton.setdefault(located[0], []).append(version)
    cantons: list[CantonalCoverage] | None = [
        {
            "canton": canton,
            "acts": size.acts,
            "articles": size.articles,
            "built_on": built_on,
            "latest_version_date": max(
                version.version_date for version in held
            )
            or None,
        }
        for canton, held in sorted(by_canton.items())
        for size in (article_count(held),)
    ] or None
    cache.set(key, {"cantons": cantons}, STATUTE_COVERAGE_TTL)
    return cantons


def commentary_coverage(
    client: Any | None = None,
) -> CommentaryCoverage | None:
    """The commentaries of the commentary index and when it was built.

    ``commentaries`` counts each commentary once whatever its languages,
    ``mapped`` those on an act of the statute index, ``acts`` those acts,
    ``paragraphs`` the margin paragraphs of the originals and
    ``latest_date`` the most recent commentary (see
    ``lr_commentary.ElasticsearchCommentaryStore.coverage``). Cached for
    :data:`STATUTE_COVERAGE_TTL` seconds; ``None`` when the index is
    missing or Elasticsearch cannot be asked (remembered for a minute).
    """
    cached = cache.get(COMMENTARY_COVERAGE_CACHE_KEY)
    if isinstance(cached, dict):
        return cached.get("commentaries")
    return _compute_commentaries(client)


def refresh_commentary_coverage(client: Any | None = None) -> None:
    """Count the commentary index again and cache it: ``import_commentaries``
    calls it when an import ends. A count that fails keeps what is cached."""
    _compute_commentaries(client, refresh=True)


def _compute_commentaries(
    client: Any | None, *, refresh: bool = False
) -> CommentaryCoverage | None:
    es = client if client is not None else elasticsearch_client()
    try:
        state = alias_state(es, settings.COMMENTARY_INDEX)
        counts = commentary_store(es).coverage() if state.exists else None
        built_on = _built_on(es, state.indices) if state.exists else None
    except (ApiError, TransportError) as error:
        logger.warning("Commentary coverage unknown: %s", type(error).__name__)
        if refresh and isinstance(
            cache.get(COMMENTARY_COVERAGE_CACHE_KEY), dict
        ):
            return None
        cache.set(
            COMMENTARY_COVERAGE_CACHE_KEY,
            {"commentaries": None},
            STATUTE_COVERAGE_FAILURE_TTL,
        )
        return None
    coverage: CommentaryCoverage | None = None
    if counts and counts.get("commentaries"):
        coverage = {
            "commentaries": int(counts["commentaries"]),
            "mapped": int(counts["mapped"]),
            "acts": int(counts["acts"]),
            "paragraphs": int(counts["paragraphs"]),
            "latest_date": counts.get("latest_date"),
            "built_on": built_on,
        }
    cache.set(
        COMMENTARY_COVERAGE_CACHE_KEY,
        {"commentaries": coverage},
        STATUTE_COVERAGE_TTL,
    )
    return coverage
