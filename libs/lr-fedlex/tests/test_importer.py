"""import_act / resolve_acts with a fake Fedlex client and real fixtures."""

from __future__ import annotations

import datetime as dt

from pathlib import Path

import pytest

from lr_fedlex import (
    CATALOGUE,
    ActCatalogue,
    FedlexAct,
    FedlexError,
    FedlexManifestation,
    default_catalogue,
    find_act,
    import_act,
    rebuild_refusal,
    resolve_acts,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _file(
    lang: str,
    file_format: str = "xml",
    version_date: str = "2025-04-01",
    act_uri: str = "",
    valid_until: str = "2026-12-31",
) -> FedlexManifestation:
    return FedlexManifestation(
        sr="312.0",
        lang=lang,
        act_uri=act_uri or "https://fedlex.data.admin.ch/eli/cc/2010/267",
        version_date=version_date,
        format=file_format,
        url=f"https://fedlex.data.admin.ch/filestore/cpp-{lang}.{file_format}",
        valid_until=valid_until,
    )


class FakeFedlex:
    def __init__(
        self,
        files: dict[str, dict[str, FedlexManifestation]] | Exception,
        content: dict[str, bytes | Exception],
    ) -> None:
        self.files = files
        self.content = content
        self.dates: list[dt.date | None] = []
        self.downloads: list[str] = []

    def current_files(
        self, sr: str, *, on: dt.date | None = None
    ) -> dict[str, dict[str, FedlexManifestation]]:
        self.dates.append(on)
        if isinstance(self.files, Exception):
            raise self.files
        return self.files

    def download(self, url: str) -> bytes:
        self.downloads.append(url)
        content = self.content[url]
        if isinstance(content, Exception):
            raise content
        return content


def _cpp() -> FedlexAct:
    act = find_act("CPP")
    assert act is not None
    return act


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_import_cpp_in_two_languages() -> None:
    fake = FakeFedlex(
        {"fr": {"xml": _file("fr")}, "de": {"xml": _file("de")}},
        {
            _file("fr").url: _fixture("cpp_fr_title10.xml"),
            _file("de").url: _fixture("cpp_de_title10.xml"),
        },
    )
    results = import_act(
        fake,  # type: ignore[arg-type]
        _cpp(),
        ["fr", "de"],
        on=dt.date(2026, 11, 30),
    )
    assert fake.dates == [dt.date(2026, 11, 30)]
    french, german = results
    assert french.ok and german.ok
    assert (french.lang, french.version_date) == ("fr", "2025-04-01")
    assert french.valid_until == "2026-12-31"
    assert len(french.documents) == 8
    assert len(german.documents) == 4
    assert "312.0:fr:429" in french.doc_ids
    assert german.documents[0]["act_abbr"] == "StPO"
    assert german.documents[0]["valid_until"] == "2026-12-31"
    # Without an HTML manifestation the text is used as parsed, with a note.
    assert french.warnings == (
        "no HTML of this version to check the XML text",
    )


def test_words_glued_in_the_xml_are_split_from_the_html() -> None:
    fake = FakeFedlex(
        {"fr": {"xml": _file("fr"), "html": _file("fr", "html")}},
        {
            _file("fr").url: _fixture("cpp_fr_329.xml"),
            _file("fr", "html").url: _fixture("cpp_fr_329_html.txt"),
        },
    )
    (result,) = import_act(fake, _cpp(), ["fr"])  # type: ignore[arg-type]
    assert result.repairs == ("art_329: sil -> si l",)
    assert result.warnings == ()
    (document,) = result.documents
    assert "si l\u2019acte" in document["text"]
    assert "sil\u2019acte" not in document["text"]


def test_html_failures_only_warn() -> None:
    fake = FakeFedlex(
        {
            "fr": {"xml": _file("fr"), "html": _file("fr", "html")},
            "de": {
                "xml": _file("de"),
                "html": _file("de", "html", version_date="2024-07-01"),
            },
        },
        {
            _file("fr").url: _fixture("cpp_fr_title10.xml"),
            _file("fr", "html").url: FedlexError("HTTP 503"),
            _file("de").url: _fixture("cpp_de_title10.xml"),
        },
    )
    french, german = import_act(fake, _cpp(), ["fr", "de"])  # type: ignore[arg-type]
    assert french.ok and german.ok
    assert french.warnings == ("HTML check skipped: HTTP 503",)
    assert german.warnings == (
        "no HTML of this version to check the XML text",
    )


def test_missing_language_and_download_errors_are_reported() -> None:
    fake = FakeFedlex(
        {
            "fr": {"xml": _file("fr")},
            "de": {"xml": _file("de")},
            "it": {"html": _file("it", "html")},
        },
        {
            _file("fr").url: FedlexError("HTTP 503"),
            _file("de").url: b"<not xml",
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
        {"fr": {"xml": _file("fr")}, "de": {"xml": _file("de")}},
        {
            _file("fr").url: _fixture("cedh_fr_art5.xml"),
            _file("de").url: _fixture("cpp_fr_title10.xml"),
        },
    )
    french, german = import_act(fake, _cpp(), ["fr", "de"])  # type: ignore[arg-type]
    assert french.error == "file is SR 0.101, expected 312.0"
    assert german.error == "file is in fr, expected de"


def test_warnings_for_lagging_language_and_changed_eli() -> None:
    fake = FakeFedlex(
        {
            "fr": {"xml": _file("fr", version_date="2026-01-01")},
            "de": {
                "xml": _file(
                    "de",
                    act_uri="https://fedlex.data.admin.ch/eli/cc/2099/1",
                )
            },
        },
        {
            _file("fr").url: _fixture("cpp_fr_title10.xml"),
            _file("de").url: _fixture("cpp_de_title10.xml"),
        },
    )
    french, german = import_act(fake, _cpp(), ["fr", "de"])  # type: ignore[arg-type]
    assert any("file says version 2025-04-01" in w for w in french.warnings)
    assert any("not published in de" in w for w in german.warnings)
    assert any("eli/cc/2099/1" in w for w in german.warnings)
    assert german.documents[0]["url"].startswith(
        "https://www.fedlex.admin.ch/eli/cc/2099/1/de?version=20250401#"
    )


def test_resolve_acts() -> None:
    # The whole catalogue: the curated acts, then the generated ones.
    acts = list(default_catalogue().acts)
    assert resolve_acts(None) == acts
    assert resolve_acts(["", " "]) == acts
    acts = resolve_acts(["CPP", "StPO", "0.101", "cst"])
    assert [act.sr for act in acts] == ["312.0", "0.101", "101"]
    with pytest.raises(ValueError, match="LPAC, XYZ"):
        resolve_acts(["CPP", "XYZ", "LPAC"])


def test_resolve_acts_refuses_ambiguous_abbreviations() -> None:
    lmi = [
        FedlexAct(
            sr=sr,
            eli=f"eli/cc/2000/{sr}",
            abbreviations=(("fr", "LMI"),),
            titles=(("fr", "Loi"),),
            kind="act",
        )
        for sr in ("943.02", "999.1")
    ]
    catalogue = ActCatalogue(CATALOGUE, lmi)
    assert resolve_acts(None, catalogue)[-2:] == lmi
    assert resolve_acts(["999.1"], catalogue) == [lmi[1]]
    with pytest.raises(
        ValueError, match="several acts or withheld, give the SR number: LMI"
    ):
        resolve_acts(["LMI"], catalogue)
    with pytest.raises(ValueError, match="XYZ; abbreviation of several"):
        resolve_acts(["XYZ", "LPA"], catalogue)


def test_indexed_versions_are_not_downloaded_again() -> None:
    fake = FakeFedlex(
        {"fr": {"xml": _file("fr")}, "de": {"xml": _file("de")}},
        {_file("de").url: _fixture("cpp_de_title10.xml")},
    )
    french, german = import_act(
        fake,  # type: ignore[arg-type]
        _cpp(),
        ["fr", "de"],
        indexed={
            "fr": ("2025-04-01", "2026-12-31"),
            # The end date changed since the import: imported again.
            "de": ("2025-04-01", ""),
        },
    )
    assert french.ok and french.unchanged and french.documents == ()
    assert (french.version_date, french.valid_until) == (
        "2025-04-01",
        "2026-12-31",
    )
    assert german.ok and not german.unchanged
    assert fake.downloads == [_file("de").url]
    # Every document records how many articles the version has.
    assert {doc["version_articles"] for doc in german.documents} == {
        len(german.documents)
    }


def test_rebuild_refusal() -> None:
    cpp = _cpp()
    ordinance = FedlexAct(
        sr="832.102",
        eli="eli/cc/1995/3867_3867_3867",
        abbreviations=(("fr", "OAMal"),),
        titles=(("fr", "Ordonnance sur l'assurance-maladie"),),
        kind="ordinance",
    )
    assert rebuild_refusal([], 0) == ""
    assert rebuild_refusal([(ordinance, "it")], 100) == ""
    assert rebuild_refusal([(ordinance, "it")], 10) == (
        "1 of 10 imports failed, more than 5%"
    )
    assert rebuild_refusal([(ordinance, "it")], 10, max_share=0.1) == ""
    assert rebuild_refusal([(cpp, "de"), (ordinance, "it")], 1000) == (
        "curated act(s) failed: StPO (SR 312.0) de"
    )
