"""Gathering the language versions of each commentary."""

from __future__ import annotations

import dataclasses

from typing import Any

from lr_commentary.works import Listed, group_works, original_by_footnotes


def _all(listing: dict[str, list[dict[str, Any]]]) -> list[Listed]:
    return [
        Listed.from_item(item) for items in listing.values() for item in items
    ]


def test_list_item_is_read(listing: dict[str, list[dict[str, Any]]]) -> None:
    listed = Listed.from_item(listing["fr"][0])

    assert listed.language == "fr"
    assert listed.title == "Art. 14 LIFD"
    assert listed.parts.articles == ("14",)
    assert listed.parts.act_abbr == "LIFD"
    assert listed.authors == ("Jeremias Bentele", "Peter Hongler")
    assert listed.editors == ("Peter Hongler", "Fabian Sutter")
    assert listed.act_title == "Federal Act on Direct Federal Tax"
    assert listed.html_link == "https://onlinekommentar.ch/fr/kommentare/dbg14"
    assert len(listed.date) == 10


def test_four_language_versions_make_one_work(
    listing: dict[str, list[dict[str, Any]]],
) -> None:
    works = group_works(_all(listing))

    assert len(works) == 2
    for work in works:
        assert sorted(work.versions) == ["de", "en", "fr", "it"]
    titles = {work.versions["de"].title: work for work in works}
    dbg = titles["Art. 14 DBG"]
    assert dbg.versions["en"].title == "Art. 14 FDTA"
    assert dbg.original is None
    dbg.original_language = "de"
    assert dbg.original is dbg.versions["de"]
    assert dbg.first() is dbg.versions["de"]


def test_work_key_ignores_the_language_but_not_the_part_commented(
    listing: dict[str, list[dict[str, Any]]],
) -> None:
    german = Listed.from_item(listing["de"][0])
    french = Listed.from_item(listing["fr"][0])
    paragraph = dataclasses.replace(
        german,
        parts=dataclasses.replace(german.parts, subdivision="Abs. 2"),
    )

    assert german.work_key == french.work_key
    assert paragraph.work_key != german.work_key


def test_duplicate_version_keeps_the_most_recent(
    listing: dict[str, list[dict[str, Any]]],
) -> None:
    current = Listed.from_item(listing["de"][0])
    older = dataclasses.replace(current, id="older", date="2020-01-01")

    (work,) = group_works([older, current])

    assert work.versions["de"].id == current.id


def test_original_is_the_only_version_with_footnotes() -> None:
    assert original_by_footnotes({"de": 165, "fr": 0, "it": 0}) == "de"
    assert original_by_footnotes({"de": 0, "fr": 0}) == ""
    assert original_by_footnotes({"de": 3, "fr": 2}) == ""
