"""import_act / resolve_acts with a fake Fedlex client and real fixtures."""

from __future__ import annotations

import datetime as dt
import json

from pathlib import Path

import pytest

from lr_fedlex import (
    CATALOGUE,
    ActCatalogue,
    FedlexAct,
    FedlexError,
    FedlexManifestation,
    PublishedFormats,
    default_catalogue,
    find_act,
    import_act,
    published_formats,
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
    """``files`` answers the versions query, ``formats`` the formats query
    (by default the formats of ``files``, a version of 2025-04-01)."""

    def __init__(
        self,
        files: dict[str, dict[str, FedlexManifestation]] | Exception,
        content: dict[str, bytes | Exception],
        formats: PublishedFormats | Exception | None = None,
    ) -> None:
        self.files = files
        self.content = content
        self.formats = formats
        self.dates: list[dt.date | None] = []
        self.downloads: list[str] = []
        self.format_queries = 0

    def current_files(
        self, sr: str, *, on: dt.date | None = None
    ) -> dict[str, dict[str, FedlexManifestation]]:
        self.dates.append(on)
        if isinstance(self.files, Exception):
            raise self.files
        return self.files

    def published_formats(
        self, sr: str, *, on: dt.date | None = None
    ) -> PublishedFormats:
        self.format_queries += 1
        if isinstance(self.formats, Exception):
            raise self.formats
        if self.formats is not None:
            return self.formats
        assert isinstance(self.files, dict)
        return PublishedFormats(
            sr=sr,
            version_date="2025-04-01",
            formats={
                lang: tuple(sorted(found))
                for lang, found in self.files.items()
            },
        )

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
    # Italian has an HTML file only: not published, which is no error.
    italian = results[2]
    assert italian.error == ""
    assert italian.unpublished == (
        "no Akoma Ntoso version in it on Fedlex (only html)"
    )
    assert italian.version_date == "2025-04-01"
    assert italian.documents == ()
    assert fake.format_queries == 1


def test_sparql_failure_fails_every_language() -> None:
    fake = FakeFedlex(FedlexError("SPARQL down"), {})
    results = import_act(fake, _cpp(), ["fr", "it"])  # type: ignore[arg-type]
    assert [(r.lang, r.error) for r in results] == [
        ("fr", "SPARQL down"),
        ("it", "SPARQL down"),
    ]
    assert not any(result.unpublished for result in results)
    assert fake.format_queries == 0


def test_an_act_without_akoma_ntoso_is_not_published() -> None:
    # Only PDF files: the versions query (XML and HTML) returns no row at
    # all, the formats query lists the act in force and its PDF files.
    ordinance = FedlexAct(
        sr="172.010.1",
        eli="eli/cc/1999/1",
        abbreviations=(),
        titles=(("fr", "Ordonnance"),),
        kind="ordinance",
    )
    fake = FakeFedlex(
        {},
        {},
        PublishedFormats(
            sr="172.010.1",
            version_date="2006-01-01",
            formats={"fr": ("pdf-a",), "de": ("pdf-a",)},
        ),
    )
    results = import_act(fake, ordinance, ["fr", "de", "it"])  # type: ignore[arg-type]
    assert [(r.lang, r.unpublished) for r in results] == [
        ("fr", "no Akoma Ntoso version in fr on Fedlex (only pdf-a)"),
        ("de", "no Akoma Ntoso version in de on Fedlex (only pdf-a)"),
        ("it", "no Akoma Ntoso version in it on Fedlex (no file in it)"),
    ]
    assert {r.version_date for r in results} == {"2006-01-01"}
    assert not any(r.ok or r.error for r in results)
    # One formats query for the act, whatever the number of languages.
    assert fake.format_queries == 1
    assert fake.downloads == []


def _no_file(sr: str) -> PublishedFormats:
    """The formats-query answer of an act in force without any file."""
    payload = json.loads(
        (FIXTURES / "sparql_formats_no_file.json").read_text()
    )
    rows = [
        {name: value["value"] for name, value in binding.items()}
        for binding in payload["results"]["bindings"]
    ]
    return published_formats(sr, rows)


@pytest.mark.parametrize("sr", ["172.010.1", "312.0"])
def test_an_act_in_force_without_any_file_is_not_published(sr: str) -> None:
    # Fedlex lists a version in force but no file in any format: nothing
    # to import, in every language. A curated act (CPP) gets the same
    # outcome here; import_fedlex fails it (a curated act must import).
    act = find_act(sr) or FedlexAct(
        sr=sr,
        eli="eli/cc/1999/1",
        abbreviations=(),
        titles=(("fr", "Ordonnance"),),
        kind="ordinance",
    )
    fake = FakeFedlex({}, {}, _no_file(sr))
    results = import_act(fake, act, ["fr", "de", "it"])  # type: ignore[arg-type]
    assert [(r.lang, r.unpublished, r.error) for r in results] == [
        (
            lang,
            f"no Akoma Ntoso version in {lang} on Fedlex (no file in {lang})",
            "",
        )
        for lang in ("fr", "de", "it")
    ]
    assert {r.version_date for r in results} == {"2008-01-01"}
    assert not any(r.ok for r in results)


@pytest.mark.parametrize(
    ("formats", "error"),
    [
        # A Fedlex outage while checking: an error, never "not published".
        (
            FedlexError("POST https://fedlex... failed: HTTP 503"),
            "no Akoma Ntoso file listed in it; checking what Fedlex "
            "publishes failed: POST https://fedlex... failed: HTTP 503",
        ),
        # No version of an act in force: repealed since the catalogue.
        (
            PublishedFormats(sr="312.0"),
            "Fedlex lists no version of SR 312.0 in force (repealed since "
            "the catalogue was built?)",
        ),
        # The two answers disagree: the versions query missed a file.
        (
            PublishedFormats(
                sr="312.0",
                version_date="2025-04-01",
                formats={"it": ("html", "xml")},
            ),
            "Fedlex lists an Akoma Ntoso file in it that the versions query "
            "did not return",
        ),
    ],
)
def test_a_missing_language_is_an_error_unless_fedlex_confirms_it(
    formats: PublishedFormats | Exception, error: str
) -> None:
    fake = FakeFedlex(
        {"fr": {"xml": _file("fr")}},
        {_file("fr").url: _fixture("cpp_fr_title10.xml")},
        formats,
    )
    french, italian = import_act(fake, _cpp(), ["fr", "it"])  # type: ignore[arg-type]
    assert french.ok
    assert italian.error == error
    assert italian.unpublished == ""
    assert not italian.ok


def test_no_formats_query_when_every_language_has_akoma_ntoso() -> None:
    fake = FakeFedlex(
        {"fr": {"xml": _file("fr")}},
        {_file("fr").url: _fixture("cpp_fr_title10.xml")},
        FedlexError("must not be asked"),
    )
    (french,) = import_act(fake, _cpp(), ["fr"])  # type: ignore[arg-type]
    assert french.ok
    assert fake.format_queries == 0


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


def test_another_act_than_the_catalogue_lists_is_refused() -> None:
    # Fedlex's current version belongs to an act enacted before the
    # catalogue's: the catalogue chose the wrong act of the SR number, whose
    # title and abbreviations would label this text. Nothing is downloaded.
    fake = FakeFedlex(
        {
            "fr": {
                "xml": _file(
                    "fr",
                    act_uri="https://fedlex.data.admin.ch/eli/cc/1972/1",
                )
            }
        },
        {},
    )
    (french,) = import_act(fake, _cpp(), ["fr"])  # type: ignore[arg-type]
    assert french.error == (
        "Fedlex's act under SR 312.0 is eli/cc/1972/1, the catalogue lists "
        "eli/cc/2010/267: rebuild the catalogue (build_fedlex_catalogue)"
    )
    assert fake.downloads == []


_NO_BODY = """<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
<act><meta><identification>
<FRBRWork><FRBRnumber value="312.0"/></FRBRWork>
<FRBRExpression><FRBRlanguage language="fr"/></FRBRExpression>
</identification></meta><preface><p>Approuvé par le Conseil fédéral</p>
</preface></act></akomaNtoso>""".encode()


def test_a_version_without_articles_is_not_published() -> None:
    # A regulation Fedlex publishes as its preface only: no article to
    # index, recorded like a version without Akoma Ntoso (no failure), so
    # --stale asks again only for a newer version.
    fake = FakeFedlex(
        {"fr": {"xml": _file("fr", version_date="2026-01-01")}},
        {_file("fr").url: _NO_BODY},
    )
    (french,) = import_act(fake, _cpp(), ["fr"])  # type: ignore[arg-type]
    assert french.unpublished == (
        "no article in the Akoma Ntoso file of version 2026-01-01"
    )
    assert french.version_date == "2026-01-01"
    assert not french.error and not french.ok and not french.documents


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
