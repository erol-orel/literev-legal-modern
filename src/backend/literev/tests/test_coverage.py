"""The coverage page's statute index figures (``libs.coverage``) and API."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest import mock

import pytest

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from elasticsearch import ConnectionError as ESConnectionError
from rest_framework import status
from rest_framework.test import APITestCase

from literev.libs import coverage
from literev.libs.coverage import (
    cantonal_statute_coverage,
    commentary_coverage,
    geneva_statute_coverage,
    refresh_cantonal_statute_coverage,
    refresh_commentary_coverage,
    refresh_geneva_statute_coverage,
    refresh_statute_coverage,
    statute_coverage,
)
from lr_fedlex import IndexedVersion
from lr_search import AliasState

ALIAS = AliasState(
    alias="fedlex_articles",
    indices=("fedlex_articles-20261201161102337567",),
    concrete=False,
)
VERSIONS = [
    IndexedVersion("312.0", "fr", "2025-04-01", "2026-12-31", 460, 460),
    IndexedVersion("312.0", "de", "2025-04-01", "2026-12-31", 460, 460),
    IndexedVersion("312.0", "fr", "2027-01-01", "", 461, 461),
    IndexedVersion("101", "fr", "2024-03-03", "", 197, 197),
]


@pytest.fixture(autouse=True)
def _clear_cache() -> Iterator[None]:
    keys = (
        coverage.STATUTE_COVERAGE_CACHE_KEY,
        coverage.GENEVA_COVERAGE_CACHE_KEY,
        coverage.CANTONAL_COVERAGE_CACHE_KEY,
        coverage.COMMENTARY_COVERAGE_CACHE_KEY,
    )
    cache.delete_many(keys)
    yield
    cache.delete_many(keys)


def _client() -> mock.MagicMock:
    client = mock.MagicMock()
    # 2026-12-01T16:11:02Z, when the index was built.
    client.indices.get_settings.return_value = {
        ALIAS.indices[0]: {
            "settings": {"index": {"creation_date": "1796141462000"}}
        }
    }
    return client


def test_acts_articles_and_build_date() -> None:
    client = _client()
    with (
        mock.patch.object(coverage, "alias_state", return_value=ALIAS),
        mock.patch.object(
            coverage, "indexed_versions", return_value=iter(VERSIONS)
        ) as versions,
    ):
        found = statute_coverage(client)
        # Cached: the index is read once a day.
        assert statute_coverage(client) == found

    versions.assert_called_once_with(client, "fedlex_articles")
    assert found == {
        "acts": 2,
        "articles": 461 + 197,
        "built_on": "2026-12-01",
        "latest_version_date": "2027-01-01",
        # The packaged catalogue (no catalogue file in the tests).
        "catalogue_in_force_on": None,
    }
    client.indices.get_settings.assert_called_once_with(
        index=ALIAS.indices[0], name="index.creation_date"
    )


@override_settings(FEDLEX_INDEX="statutes_test")
def test_reads_the_configured_index() -> None:
    missing = AliasState(alias="statutes_test", indices=(), concrete=False)
    with mock.patch.object(
        coverage, "alias_state", return_value=missing
    ) as state:
        assert statute_coverage(_client()) is None
    assert state.call_args.args[1] == "statutes_test"


def test_unavailable_index_is_none_for_a_minute() -> None:
    with mock.patch.object(
        coverage, "alias_state", side_effect=ESConnectionError("down")
    ) as state:
        assert statute_coverage(_client()) is None
        assert statute_coverage(_client()) is None
    state.assert_called_once()


def test_a_refresh_counts_again_whatever_is_cached() -> None:
    client = _client()
    newer = [*VERSIONS, IndexedVersion("220", "fr", "2027-02-01", "", 9, 9)]
    with (
        mock.patch.object(coverage, "alias_state", return_value=ALIAS),
        mock.patch.object(
            coverage,
            "indexed_versions",
            side_effect=[iter(VERSIONS), iter(newer)],
        ),
    ):
        first = statute_coverage(client)
        refresh_statute_coverage(client)
        refreshed = statute_coverage(client)
    assert first is not None and refreshed is not None
    assert (first["acts"], refreshed["acts"]) == (2, 3)
    assert refreshed["latest_version_date"] == "2027-02-01"


def test_a_failed_refresh_keeps_the_cached_coverage() -> None:
    with (
        mock.patch.object(coverage, "alias_state", return_value=ALIAS),
        mock.patch.object(
            coverage, "indexed_versions", return_value=iter(VERSIONS)
        ),
    ):
        found = statute_coverage(_client())
    with mock.patch.object(
        coverage, "alias_state", side_effect=ESConnectionError("down")
    ):
        refresh_statute_coverage(_client())
    assert found is not None
    assert statute_coverage(_client()) == found


GENEVA = AliasState(
    alias="rsge_articles",
    indices=("rsge_articles-20261208101500000000",),
    concrete=False,
)
GENEVA_VERSIONS = [
    IndexedVersion("E 4 10", "fr", "2025-06-01", "", 120, 120),
    IndexedVersion("E 5 10", "fr", "2026-11-21", "", 98, 98),
]


def test_geneva_index_counted_apart_without_a_catalogue_date() -> None:
    client = _client()
    with (
        mock.patch.object(coverage, "alias_state", return_value=GENEVA),
        mock.patch.object(
            coverage,
            "indexed_versions",
            side_effect=[
                iter(GENEVA_VERSIONS),
                iter(VERSIONS),
                iter(GENEVA_VERSIONS[:1]),
            ],
        ) as versions,
    ):
        found = geneva_statute_coverage(client)
        assert geneva_statute_coverage(client) == found
        # The federal index is counted and cached on its own.
        federal = statute_coverage(client)
        # An import counts it again.
        refresh_geneva_statute_coverage(client)
        refreshed = geneva_statute_coverage(client)
    assert versions.call_args_list[0].args == (client, "rsge_articles")
    assert found == {
        "acts": 2,
        "articles": 218,
        "built_on": "2026-12-01",
        "latest_version_date": "2026-11-21",
    }
    assert refreshed is not None and refreshed["acts"] == 1
    assert federal is not None and federal["acts"] == 2
    assert versions.call_args_list[1].args == (client, "fedlex_articles")


@override_settings(RSGE_INDEX="geneva_test")
def test_geneva_index_follows_the_setting() -> None:
    missing = AliasState(alias="geneva_test", indices=(), concrete=False)
    with mock.patch.object(
        coverage, "alias_state", return_value=missing
    ) as state:
        assert geneva_statute_coverage(_client()) is None
    assert state.call_args.args[1] == "geneva_test"


COMMENTARY_ALIAS = AliasState(
    alias="commentary_paragraphs",
    indices=("commentary_paragraphs-20261212150000000000",),
    concrete=False,
)
COMMENTARY_AGGREGATIONS = {
    "aggregations": {
        "works": {"value": 403},
        "originals": {"doc_count": 15800},
        "mapped": {
            "doc_count": 60000,
            "works": {"value": 390},
            "acts": {"value": 24},
        },
        "latest": {"value": 1.8e12, "value_as_string": "2026-12-08"},
    }
}


def test_commentaries_counted_and_cached() -> None:
    client = _client()
    client.search.return_value = COMMENTARY_AGGREGATIONS
    with mock.patch.object(
        coverage, "alias_state", return_value=COMMENTARY_ALIAS
    ) as state:
        found = commentary_coverage(client)
        assert commentary_coverage(client) == found

    assert state.call_args.args[1] == "commentary_paragraphs"
    client.search.assert_called_once()
    assert client.search.call_args.kwargs["index"] == "commentary_paragraphs"
    assert found == {
        "commentaries": 403,
        "mapped": 390,
        "acts": 24,
        "paragraphs": 15800,
        "latest_date": "2026-12-08",
        "built_on": "2026-12-01",
    }


def test_missing_or_unavailable_commentary_index_is_none() -> None:
    missing = AliasState(
        alias="commentary_paragraphs", indices=(), concrete=False
    )
    client = _client()
    with mock.patch.object(coverage, "alias_state", return_value=missing):
        assert commentary_coverage(client) is None
    client.search.assert_not_called()
    cache.delete(coverage.COMMENTARY_COVERAGE_CACHE_KEY)
    with mock.patch.object(
        coverage, "alias_state", side_effect=ESConnectionError("down")
    ) as state:
        assert commentary_coverage(_client()) is None
        assert commentary_coverage(_client()) is None
    state.assert_called_once()


def test_import_refreshes_the_commentary_coverage() -> None:
    client = _client()
    client.search.return_value = COMMENTARY_AGGREGATIONS
    with mock.patch.object(
        coverage, "alias_state", return_value=COMMENTARY_ALIAS
    ):
        refresh_commentary_coverage(client)
    found = commentary_coverage(mock.MagicMock())
    assert found is not None and found["commentaries"] == 403


def test_cantonal_index_counted_canton_by_canton() -> None:
    client = _client()
    versions = [
        IndexedVersion("BE 161.1", "de", "2026-05-01", "2026-12-31", 118, 118),
        IndexedVersion("BE 161.1", "fr", "2026-05-01", "2026-12-31", 118, 118),
        IndexedVersion("BE 155.21", "de", "2025-01-01", "", 90, 90),
        IndexedVersion("AG 621.111", "de", "2026-01-01", "", 12, 12),
    ]
    with (
        mock.patch.object(coverage, "alias_state", return_value=ALIAS),
        mock.patch.object(
            coverage,
            "indexed_versions",
            side_effect=[iter(versions), iter(versions[:1])],
        ) as calls,
    ):
        found = cantonal_statute_coverage(client)
        assert cantonal_statute_coverage(client) == found
        refresh_cantonal_statute_coverage(client)
        refreshed = cantonal_statute_coverage(client)
    assert calls.call_args_list[0].args == (client, "cantonal_articles")
    assert found == [
        {
            "canton": "AG",
            "acts": 1,
            "articles": 12,
            "built_on": "2026-12-01",
            "latest_version_date": "2026-01-01",
        },
        {
            "canton": "BE",
            "acts": 2,
            "articles": 208,
            "built_on": "2026-12-01",
            "latest_version_date": "2026-05-01",
        },
    ]
    assert refreshed is not None and [c["canton"] for c in refreshed] == ["BE"]


def test_an_empty_cantonal_index_is_none() -> None:
    missing = AliasState(alias="cantonal_articles", indices=(), concrete=False)
    with mock.patch.object(coverage, "alias_state", return_value=missing):
        assert cantonal_statute_coverage(_client()) is None


class StatuteCoverageApiTests(APITestCase):
    def test_sign_in_is_required(self) -> None:
        response = self.client.get(reverse("api-statute-coverage"))
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_statute_index_figures(self) -> None:
        user = get_user_model().objects.create_user(
            username="coverage-user", password="secure-password"
        )
        self.client.force_authenticate(user=user)
        figures: dict[str, Any] = {
            "acts": 2,
            "articles": 658,
            "built_on": "2026-12-01",
            "latest_version_date": "2027-01-01",
            "catalogue_in_force_on": None,
        }
        self.assertEqual(
            reverse("api-statute-coverage"), "/api/project/statutes/coverage/"
        )
        geneva: dict[str, Any] = {
            "acts": 33,
            "articles": 4210,
            "built_on": "2026-12-08",
            "latest_version_date": "2026-11-21",
        }
        doctrine: dict[str, Any] = {
            "commentaries": 403,
            "mapped": 390,
            "acts": 24,
            "paragraphs": 15800,
            "latest_date": "2026-12-08",
            "built_on": "2026-12-12",
        }
        cantons: list[dict[str, Any]] = [{"canton": "BE", **geneva}]
        for found, local, others, commentaries in (
            (figures, geneva, cantons, doctrine),
            (None, None, None, None),
        ):
            with (
                mock.patch(
                    "literev.api.statutes.statute_coverage",
                    return_value=found,
                ),
                mock.patch(
                    "literev.api.statutes.geneva_statute_coverage",
                    return_value=local,
                ),
                mock.patch(
                    "literev.api.statutes.cantonal_statute_coverage",
                    return_value=others,
                ),
                mock.patch(
                    "literev.api.statutes.commentary_coverage",
                    return_value=commentaries,
                ),
            ):
                response = self.client.get(reverse("api-statute-coverage"))
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            self.assertEqual(
                response.json(),
                {
                    "statutes": found,
                    "geneva_statutes": local,
                    "cantonal_statutes": others,
                    "commentaries": commentaries,
                },
            )
