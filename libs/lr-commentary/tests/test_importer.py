"""Importing commentaries work by work, over a fake client."""

from __future__ import annotations

from typing import Any, Callable

from lr_commentary.client import OnlineKommentarError
from lr_commentary.importer import ImportReport, import_commentaries
from lr_commentary.works import Listed


class FakeClient:
    """Serves the recorded list pages and details; other details fail."""

    def __init__(
        self,
        listing: dict[str, list[dict[str, Any]]],
        details: dict[str, dict[str, Any]],
        original: str | None = None,
    ) -> None:
        self.listing = listing
        self.details = details
        self.original = original
        self.fetched: list[str] = []
        self.pages: list[str] = []

    def iter_listing(self, language: str) -> Any:
        yield from self.listing[language]

    def fetch_detail(self, item: dict[str, Any]) -> dict[str, Any]:
        self.fetched.append(item["id"])
        if item["id"] not in self.details:
            raise OnlineKommentarError(f"{item['link']} answered HTTP 500")
        return self.details[item["id"]]

    def fetch_original_language(self, html_link: str) -> str | None:
        self.pages.append(html_link)
        return self.original


def _run(
    client: FakeClient, **options: Any
) -> tuple[list[list[dict[str, Any]]], ImportReport]:
    report = ImportReport()
    works = list(
        import_commentaries(
            client,  # type: ignore[arg-type]
            report=report,
            **options,
        )
    )
    return works, report


def test_original_found_by_footnotes_and_act_mapped(
    listing: dict[str, list[dict[str, Any]]],
    detail_de: dict[str, Any],
    detail_fr: dict[str, Any],
    fake_find: Callable[[str], Any],
) -> None:
    client = FakeClient(
        listing, {detail_de["id"]: detail_de, detail_fr["id"]: detail_fr}
    )
    progress: list[tuple[int, int]] = []

    works, report = _run(
        client,
        languages=("de", "fr"),
        find=fake_find,
        on_work=lambda done, total: progress.append((done, total)),
    )

    (documents,) = works
    assert len(documents) == 16
    german = [d for d in documents if d["language"] == "de"]
    french = [d for d in documents if d["language"] == "fr"]
    assert all(d["original"] and not d["translated"] for d in german)
    assert all(not d["original"] and d["translated"] for d in french)
    assert {d["original_id"] for d in documents} == {detail_de["id"]}
    assert {d["original_language"] for d in documents} == {"de"}
    assert {d["sr"] for d in documents} == {"642.11"}
    assert client.pages == []  # footnotes were enough
    assert report.listed == {"de": 2, "fr": 2}
    assert report.works == 2
    assert report.fetched == 2
    assert report.documents == 16
    assert report.documents_by_language == {"de": 8, "fr": 8}
    assert report.works_by_act == {"642.11": 1}
    assert report.originals == {"de": 1}
    # The commentary on Art. 68 StPO could not be fetched: reported, skipped.
    assert len(report.failed) == 2
    assert all("Art. 68" in line for line in report.failed)
    assert progress == [(1, 2), (2, 2)]


def test_original_from_the_page_when_no_version_has_footnotes(
    listing: dict[str, list[dict[str, Any]]],
    detail_fr: dict[str, Any],
    fake_find: Callable[[str], Any],
) -> None:
    client = FakeClient(listing, {detail_fr["id"]: detail_fr}, original="de")

    works, report = _run(
        client, languages=("de", "fr"), find=fake_find, limit=1
    )

    (documents,) = works
    # The German original failed: the French version stands for the work,
    # still marked as a translation of the German original.
    assert {d["language"] for d in documents} == {"fr"}
    assert all(d["translated"] for d in documents)
    assert client.pages == ["https://onlinekommentar.ch/de/kommentare/dbg14"]
    assert report.pages == 1
    assert report.originals == {"de": 1}


def test_unmapped_act_and_unknown_original_are_reported(
    listing: dict[str, list[dict[str, Any]]],
    detail_fr: dict[str, Any],
) -> None:
    client = FakeClient(listing, {detail_fr["id"]: detail_fr}, original=None)

    works, report = _run(
        client, languages=("fr",), find=lambda abbreviation: None, limit=1
    )

    (documents,) = works
    assert {d["sr"] for d in documents} == {""}
    assert {d["original"] for d in documents} == {True}
    assert {d["translated"] for d in documents} == {False}
    assert report.original_unknown == [f"Art. 14 LIFD (fr, {detail_fr['id']})"]
    assert report.unmapped == {
        "LIFD (Federal Act on Direct Federal Tax)": {"LIFD"}
    }


def test_unchanged_versions_are_reused_and_refreshed(
    listing: dict[str, list[dict[str, Any]]],
    detail_de: dict[str, Any],
    detail_fr: dict[str, Any],
    fake_find: Callable[[str], Any],
) -> None:
    client = FakeClient(
        listing, {detail_de["id"]: detail_de, detail_fr["id"]: detail_fr}
    )
    (first,), _ = _run(client, languages=("de", "fr"), find=fake_find, limit=1)
    stored = {
        language: [
            {**d, "sr": "", "original": False}
            for d in first
            if d["language"] == language
        ]
        for language in ("de", "fr")
    }

    def reuse(listed: Listed) -> list[dict[str, Any]] | None:
        return stored[listed.language] if listed.language == "de" else None

    client.fetched.clear()
    (again,), report = _run(
        client, languages=("de", "fr"), find=fake_find, reuse=reuse, limit=1
    )

    assert client.fetched == [detail_fr["id"]]
    assert report.reused == 1
    assert report.fetched == 1
    german = [d for d in again if d["language"] == "de"]
    # Work fields come from this run, not from the stored copy.
    assert {d["sr"] for d in german} == {"642.11"}
    assert {d["original"] for d in german} == {True}
    assert len(again) == 16
