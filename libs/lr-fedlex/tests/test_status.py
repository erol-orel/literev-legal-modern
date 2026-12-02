"""Indexed versions and their expiry."""

from __future__ import annotations

import datetime as dt

from typing import Any

import pytest

from lr_fedlex import IndexedVersion, indexed_versions, version_status
from lr_fedlex.status import _PAGE

TODAY = dt.date(2026, 12, 1)


@pytest.mark.parametrize(
    ("valid_until", "status"),
    [
        ("", "current"),
        ("not a date", "current"),
        ("2026-11-30", "expired"),
        ("2026-12-01", "expiring"),
        ("2026-12-31", "expiring"),
        ("2027-01-01", "current"),
    ],
)
def test_version_status(valid_until: str, status: str) -> None:
    assert version_status(valid_until, TODAY, days=30) == status


class FakeAggregations:
    """Answers composite aggregations page by page, like Elasticsearch."""

    def __init__(self, keys: list[dict[str, Any]]) -> None:
        self.keys = keys
        self.calls: list[dict[str, Any]] = []

    def search(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        composite = kwargs["aggs"]["versions"]["composite"]
        size = composite["size"]
        start = 0
        if "after" in composite:
            start = self.keys.index(composite["after"]) + 1
        page = self.keys[start : start + size]
        aggregation: dict[str, Any] = {
            "buckets": [{"key": key, "doc_count": 7} for key in page]
        }
        if page:
            aggregation["after_key"] = page[-1]
        return {"aggregations": {"versions": aggregation}}


def test_indexed_versions_pages_through_the_buckets() -> None:
    keys = [
        {
            "sr": f"{n}",
            "lang": "fr",
            "version_date": "2025-01-01",
            "valid_until": None if n % 2 else "2026-12-31",
        }
        for n in range(_PAGE + 3)
    ]
    fake = FakeAggregations(keys)
    versions = list(indexed_versions(fake, "fedlex_articles"))
    assert len(versions) == _PAGE + 3
    assert len(fake.calls) == 2
    assert fake.calls[0]["index"] == "fedlex_articles"
    assert fake.calls[0]["size"] == 0
    assert "after" not in fake.calls[0]["aggs"]["versions"]["composite"]
    second = fake.calls[1]["aggs"]["versions"]["composite"]
    assert second["after"] == keys[_PAGE - 1]
    assert versions[0] == IndexedVersion(
        "0", "fr", "2025-01-01", "2026-12-31", 7
    )
    # A version indexed without valid_until (a missing bucket) reads as "".
    assert versions[1].valid_until == ""


def test_indexed_versions_of_an_empty_index() -> None:
    assert list(indexed_versions(FakeAggregations([]), "x")) == []
