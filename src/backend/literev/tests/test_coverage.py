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
    commentary_coverage,
    refresh_commentary_coverage,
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
        doctrine: dict[str, Any] = {
            "commentaries": 403,
            "mapped": 390,
            "acts": 24,
            "paragraphs": 15800,
            "latest_date": "2026-12-08",
            "built_on": "2026-12-12",
        }
        for found, commentaries in ((figures, doctrine), (None, None)):
            with (
                mock.patch(
                    "literev.api.statutes.statute_coverage",
                    return_value=found,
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
                {"statutes": found, "commentaries": commentaries},
            )
