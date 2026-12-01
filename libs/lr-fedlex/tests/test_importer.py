"""import_act / resolve_acts with a fake Fedlex client and real fixtures."""

from __future__ import annotations

import datetime as dt

from pathlib import Path

import pytest

from lr_fedlex import (
    FedlexError,
    FedlexManifestation,
    find_act,
    import_act,
    resolve_acts,
)
from lr_fedlex.catalogue import CATALOGUE

FIXTURES = Path(__file__).parent / "fixtures"


def _manifestation(
    lang: str, version_date: str = "2025-04-01", act_uri: str = ""
) -> FedlexManifestation:
    return FedlexManifestation(
        sr="312.0",
        lang=lang,
        act_uri=act_uri or "https://fedlex.data.admin.ch/eli/cc/2010/267",
        version_date=version_date,
        format="xml",
        url=f"https://fedlex.data.admin.ch/filestore/cpp-{lang}.xml",
    )


class FakeFedlex:
    def __init__(
        self,
        versions: dict[str, FedlexManifestation] | Exception,
        files: dict[str, bytes | Exception],
    ) -> None:
        self.versions = versions
        self.files = files
        self.dates: list[dt.date | None] = []

    def current_versions(
        self, sr: str, *, on: dt.date | None = None
    ) -> dict[str, FedlexManifestation]:
        self.dates.append(on)
        if isinstance(self.versions, Exception):
            raise self.versions
        return self.versions

    def download(self, url: str) -> bytes:
        content = self.files[url]
        if isinstance(content, Exception):
            raise content
        return content


def _cpp() -> object:
    act = find_act("CPP")
    assert act is not None
    return act


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_import_cpp_in_two_languages() -> None:
    fake = FakeFedlex(
        {"fr": _manifestation("fr"), "de": _manifestation("de")},
        {
            _manifestation("fr").url: _fixture("cpp_fr_title10.xml"),
            _manifestation("de").url: _fixture("cpp_de_title10.xml"),
        },
    )
    results = import_act(
        fake,  # type: ignore[arg-type]
        _cpp(),  # type: ignore[arg-type]
        ["fr", "de"],
        on=dt.date(2026, 11, 30),
    )
    assert fake.dates == [dt.date(2026, 11, 30)]
    french, german = results
    assert french.ok and german.ok
    assert (french.lang, french.version_date) == ("fr", "2025-04-01")
    assert len(french.documents) == 8
    assert len(german.documents) == 4
    assert "312.0:fr:429" in french.doc_ids
    assert german.documents[0]["act_abbr"] == "StPO"
    assert french.warnings == ()


def test_missing_language_and_download_errors_are_reported() -> None:
    fake = FakeFedlex(
        {"fr": _manifestation("fr"), "de": _manifestation("de")},
        {
            _manifestation("fr").url: FedlexError("HTTP 503"),
            _manifestation("de").url: b"<not xml",
        },
    )
    results = import_act(fake, _cpp(), ["fr", "de", "it"])  # type: ignore[arg-type]
    assert [result.ok for result in results] == [False, False, False]
    assert "HTTP 503" in results[0].error
    assert "invalid XML" in results[1].error
    assert results[2].error == "no Akoma Ntoso version in it on Fedlex"


def test_sparql_failure_fails_every_language() -> None:
    fake = FakeFedlex(FedlexError("SPARQL down"), {})
    results = import_act(fake, _cpp(), ["fr", "it"])  # type: ignore[arg-type]
    assert [(r.lang, r.error) for r in results] == [
        ("fr", "SPARQL down"),
        ("it", "SPARQL down"),
    ]


def test_wrong_file_is_rejected() -> None:
    fake = FakeFedlex(
        {"fr": _manifestation("fr"), "de": _manifestation("de")},
        {
            _manifestation("fr").url: _fixture("cedh_fr_art5.xml"),
            _manifestation("de").url: _fixture("cpp_fr_title10.xml"),
        },
    )
    french, german = import_act(fake, _cpp(), ["fr", "de"])  # type: ignore[arg-type]
    assert french.error == "file is SR 0.101, expected 312.0"
    assert german.error == "file is in fr, expected de"


def test_warnings_for_lagging_language_and_changed_eli() -> None:
    fake = FakeFedlex(
        {
            "fr": _manifestation("fr", "2026-01-01"),
            "de": _manifestation(
                "de",
                "2025-04-01",
                act_uri="https://fedlex.data.admin.ch/eli/cc/2099/1",
            ),
        },
        {
            _manifestation("fr").url: _fixture("cpp_fr_title10.xml"),
            _manifestation("de").url: _fixture("cpp_de_title10.xml"),
        },
    )
    french, german = import_act(fake, _cpp(), ["fr", "de"])  # type: ignore[arg-type]
    assert any("file says version 2025-04-01" in w for w in french.warnings)
    assert any("not published in de" in w for w in german.warnings)
    assert any("eli/cc/2099/1" in w for w in german.warnings)
    assert german.documents[0]["url"].startswith(
        "https://www.fedlex.admin.ch/eli/cc/2099/1/de#"
    )


def test_resolve_acts() -> None:
    assert resolve_acts(None) == list(CATALOGUE)
    assert resolve_acts(["", " "]) == list(CATALOGUE)
    acts = resolve_acts(["CPP", "StPO", "0.101", "cst"])
    assert [act.sr for act in acts] == ["312.0", "0.101", "101"]
    with pytest.raises(ValueError, match="LPAC, XYZ"):
        resolve_acts(["CPP", "XYZ", "LPAC"])
