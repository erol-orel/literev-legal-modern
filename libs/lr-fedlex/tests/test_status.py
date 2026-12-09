"""Indexed versions and their expiry."""

from __future__ import annotations

import datetime as dt

from typing import Any

import pytest

from lr_fedlex import (
    CATALOGUE,
    IndexedVersion,
    IndexSize,
    article_count,
    index_size,
    indexed_versions,
    obsolete_srs,
    prune_refusal,
    settled_version,
    shrink_refusal,
    version_status,
    versions_by_act,
)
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


def test_indexed_versions_know_whether_they_are_complete() -> None:
    keys = [
        {
            "sr": "312.0",
            "lang": "fr",
            "version_date": "2025-04-01",
            "valid_until": None,
            "version_articles": articles,
            "act_entry": "e1" if articles else None,
        }
        for articles in (7, 9, None)
    ]
    whole, partial, unknown = indexed_versions(FakeAggregations(keys), "x")
    assert (whole.act_entry, unknown.act_entry) == ("e1", "")
    assert (whole.version_articles, whole.complete, whole.incomplete) == (
        7,
        True,
        False,
    )
    assert (partial.complete, partial.incomplete) == (False, True)
    assert (unknown.version_articles, unknown.complete) == (0, False)
    assert not unknown.incomplete


def _version(
    sr: str = "312.0",
    lang: str = "fr",
    version_date: str = "2025-04-01",
    articles: int = 7,
    version_articles: int = 7,
    entry: str = "e1",
) -> IndexedVersion:
    return IndexedVersion(
        sr, lang, version_date, "", articles, version_articles, entry
    )


def test_settled_versions() -> None:
    old, new = _version(version_date="2024-01-01"), _version()
    grouped = versions_by_act([old, new, _version(lang="de")])
    assert grouped[("312.0", "fr")] == [new, old]
    # Documents of two versions: an update stopped half-way.
    assert settled_version(grouped[("312.0", "fr")]) is None
    assert settled_version(grouped[("312.0", "de")]) == _version(lang="de")
    # Articles missing: a first import stopped half-way.
    assert settled_version([_version(articles=3)]) is None
    assert settled_version([_version(version_articles=0)]) is None
    assert settled_version([]) is None
    # Built from another catalogue entry (the act was renamed since).
    assert settled_version([_version()], "e1") == _version()
    assert settled_version([_version()], "e2") is None
    assert settled_version([_version(entry="")], "e1") is None


def test_obsolete_acts_and_pruning() -> None:
    assert obsolete_srs(["312.0", "999.1", "", "999.1"], CATALOGUE) == [
        "999.1"
    ]
    assert prune_refusal([], 0) == ""
    # Repeals come a few at a time: up to 25 acts, whatever the share.
    assert prune_refusal([str(n) for n in range(25)], 30) == ""
    refusal = prune_refusal([str(n) for n in range(26)], 5000)
    assert refusal == (
        "26 of 5000 indexed acts are not in the catalogue, more than 25; is "
        "the catalogue file up to date (`manage.py fedlex_status` names it)? "
        "If they really left it, run again with --max-pruned 26"
    )
    assert prune_refusal([str(n) for n in range(26)], 30, max_acts=26) == ""
    assert prune_refusal(["1"], 30, max_acts=0).startswith("1 of 30")


def test_index_size_counts_acts_and_articles() -> None:
    keys = [
        {"sr": sr, "lang": lang, "version_date": "2025-01-01"}
        for sr in ("101", "210")
        for lang in ("fr", "de")
    ]
    # Every bucket of the fake holds 7 documents.
    assert index_size(FakeAggregations(keys), "x") == IndexSize(2, 28)
    assert index_size(FakeAggregations([]), "x") == IndexSize(0, 0)


def test_shrink_refusal() -> None:
    served = IndexSize(acts=5000, articles=200000)
    assert shrink_refusal(IndexSize(4500, 180000), served) == ""
    assert shrink_refusal(IndexSize(5200, 210000), served) == ""
    assert shrink_refusal(IndexSize(30, 9000), served) == (
        "the rebuilt index holds 30 acts instead of 5000 and 9000 articles "
        "instead of 200000 in the served one (less than 90%)"
    )
    assert shrink_refusal(IndexSize(5000, 150000), served) == (
        "the rebuilt index holds 150000 articles instead of 200000 in the "
        "served one (less than 90%)"
    )
    assert shrink_refusal(IndexSize(30, 9000), served, min_share=0) == ""
    # Nothing served yet: nothing to shrink.
    assert shrink_refusal(IndexSize(0, 0), IndexSize(0, 0)) == ""


def test_article_count_counts_each_article_once() -> None:
    versions = [
        # The CPP in three languages and two versions (one upcoming).
        _version(lang="fr", articles=460),
        _version(lang="de", articles=460),
        _version(lang="it", articles=458),
        _version(version_date="2027-01-01", articles=461),
        _version(sr="101", articles=197),
    ]
    size = article_count(versions)
    assert (size.acts, size.articles) == (2, 461 + 197)
    assert (article_count([]).acts, article_count([]).articles) == (0, 0)
