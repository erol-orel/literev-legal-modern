"""The Zurich collection (Zürcher Gesetzessammlung): listing, act page, PDF.

The fixtures are real: a page of the listing of volume 1 trimmed to four
acts, the page of the Staatsbeitragsgesetz (LS 132.2) trimmed to its
download link and metadata, and the PDF of that act (6 pages: margin
headings left and right, paragraphs, letters, footnote calls, a repealed
article, « §§ 6 und 7 » repealed, endnotes).
"""

from __future__ import annotations

import json

from pathlib import Path
from typing import Any

import pytest

from lr_fedlex.cantonal import (
    CantonalClient,
    CantonalListing,
    CantonalNoArticle,
    CantonalParseError,
    import_cantonal_act,
)
from lr_fedlex.zhlex import (
    ZHLEX_HOSTS,
    ZHLEX_VOLUMES,
    ZhlexSource,
    _continue,
    parse_zhlex_listing,
    parse_zhlex_page,
    parse_zhlex_pdf,
    zhlex_abbreviation,
)

FIXTURES = Path(__file__).parent / "fixtures"
PAGE_PATH = (
    "/de/politik-staat/gesetze-beschluesse/gesetzessammlung/zhlex-ls/"
    "erlass-132_2-1990_04_01-1991_01_01-111.html"
)
PDF_URL = (
    "https://www.notes.zh.ch/appl/zhlex_r.nsf/WebView/"
    "CB54B46581CBA635C1258645002E31EC/$File/132.2_1.4.90_111.pdf"
)


def listing() -> Any:
    return json.loads((FIXTURES / "zhlex_listing_1_1.json").read_text("utf-8"))


def page() -> str:
    return (FIXTURES / "zhlex_132_2_page_html.txt").read_text("utf-8")


def pdf() -> bytes:
    return (FIXTURES / "zhlex_132_2.pdf").read_bytes()


@pytest.fixture(scope="module")
def act() -> Any:
    return parse_zhlex_pdf(
        pdf(),
        number="132.2",
        title="Staatsbeitragsgesetz",
        page=f"https://www.zh.ch{PAGE_PATH}",
        version_date="2021-01-01",
    )


def articles(parsed: Any) -> dict[str, Any]:
    ((lang, found),) = parsed.articles
    assert lang == "de"
    return {article.article: article for article in found}


def test_listing_reads_acts_and_pages() -> None:
    acts, pages = parse_zhlex_listing(listing())

    assert pages == 5
    assert [act.number for act in acts] == ["101", "131.1", "132.1", "132.2"]
    assert acts[1].title == "Gemeindegesetz (GG)"
    assert acts[0].key.endswith("erlass-101-2005_02_27-2006_01_01-129.html")
    assert all(act.structured for act in acts)


def test_listing_skips_withdrawn_acts_and_rejects_other_answers() -> None:
    payload = listing()
    payload["data"][0]["withdrawalDate"] = "31.12.2026"

    acts, _ = parse_zhlex_listing(payload)

    assert "101" not in [act.number for act in acts]
    with pytest.raises(CantonalParseError):
        parse_zhlex_listing({"results": []})


@pytest.mark.parametrize(
    ("title", "abbreviation"),
    [
        ("Planungs- und Baugesetz (PBG)", "PBG"),
        ("Gemeindegesetz (GG) ", "GG"),
        ("Einführungsgesetz zum ZGB (EG ZGB)", "EG ZGB"),
        ("Gesetz über X (Gemeindegesetz, GG)", "GG"),
        ("Staatsbeitragsgesetz", ""),
        ("Vertrag betreffend Urwerf (rechtsseitig) bis Langwiesen", ""),
        ("Beschluss (vom 1. April 1990)", ""),
    ],
)
def test_abbreviation_is_the_last_parenthesis(
    title: str, abbreviation: str
) -> None:
    assert zhlex_abbreviation(title) == abbreviation


def test_page_gives_version_date_and_direct_pdf_address() -> None:
    assert parse_zhlex_page(page()) == ("2021-01-01", PDF_URL)


def test_page_reads_a_file_name_with_parentheses() -> None:
    """Older acts name their PDF « …_(Vollversion)_115.pdf »."""
    docid = "1B03F228805ADD3BC1258781002FD7D4"
    link = (
        "https://www.notes.zh.ch/appl/zhlex_r.nsf/OpenAttachment?Open&amp;"
        f"docid={docid}&amp;file=412.138.1_20.10.03_(Vollversion)_115.pdf"
    )
    _, url = parse_zhlex_page(f'<a href="{link}">PDF</a>')
    assert url == (
        f"https://www.notes.zh.ch/appl/zhlex_r.nsf/WebView/{docid}/$File/"
        "412.138.1_20.10.03_%28Vollversion%29_115.pdf"
    )


def test_page_rejects_a_file_name_with_a_path() -> None:
    link = (
        "https://www.notes.zh.ch/appl/zhlex_r.nsf/OpenAttachment?Open&amp;"
        "docid=1B03F228805ADD3BC1258781002FD7D4&amp;file=../x.pdf"
    )
    with pytest.raises(CantonalParseError):
        parse_zhlex_page(f'<a href="{link}">PDF</a>')


def test_page_without_pdf_is_rejected() -> None:
    with pytest.raises(CantonalParseError):
        parse_zhlex_page("<html><dt>Publikationsdatum</dt><dd>-</dd></html>")


def test_pdf_reads_every_article_in_order(act: Any) -> None:
    found = articles(act)

    assert list(found) == [
        "1",
        "2",
        "2a",
        "3",
        "3a",
        "4",
        "5",
        "5a",
        "8",
        "9",
        "10",
        "11",
        "11a",
        "12",
        "13",
        "14",
        "15",
        "17",
        "17a",
        "18",
        "19",
        "20",
    ]
    # « § 16. » keeps only a footnote call; « §§ 6 und 7. » are listed.
    assert sorted(act.repealed) == ["16", "6", "7"]
    assert act.act.sr == "ZH 132.2"
    assert act.act.titles == (("de", "Staatsbeitragsgesetz"),)
    assert act.act.abbreviations == ()
    assert act.version_date == "2021-01-01"
    assert act.act.url("de") == f"https://www.zh.ch{PAGE_PATH}"


def test_pdf_paragraphs_headings_and_sections(act: Any) -> None:
    first = articles(act)["1"]

    assert first.heading == "Begriff"
    assert first.section_path == ("I. Allgemeines",)
    assert [paragraph.number for paragraph in first.paragraphs] == [
        "1",
        "2",
        "3",
        "4",
    ]
    # Footnote calls dropped, hyphenation undone, no stray space.
    assert first.paragraphs[1].text == (
        "Sie werden als Kostenanteile, Kostenbeiträge oder Subventionen "
        "ausgerichtet. Sie sind nicht oder bedingt rückzahlbar."
    )
    assert first.paragraphs[2].text == (
        "Auf Darlehen und Beteiligungen zu Vorzugsbedingungen, "
        "Bürgschaften und sonstige Garantieerklärungen sind die "
        "Bestimmungen dieses Gesetzes sinngemäss anwendbar."
    )
    assert first.paragraphs[3].text.endswith(
        "Lotteriefondsgesetz vom 2. November 2020."
    )


def test_pdf_unnumbered_paragraph_and_left_margin_heading(act: Any) -> None:
    found = articles(act)

    # Even page: the margin heading on the left.
    assert found["4"].heading == "Befristung"
    assert found["4"].section_path == ("I. Allgemeines",)
    (paragraph,) = found["4"].paragraphs
    assert paragraph.number == ""
    assert paragraph.text == (
        "Der Regierungsrat beschliesst über die Beitragsberechtigung "
        "Privater für die Dauer von längstens acht Jahren."
    )
    assert found["2a"].heading == "Kostenbeiträge"
    assert found["5"].section_path == ("II. Bemessung",)


def test_pdf_letters_and_multiline_heading(act: Any) -> None:
    found = articles(act)
    article = found["14"]

    assert article.heading == (
        "Unrechtmässig zugesicherte oder ausbezahlte Staatsbeiträge"
    )
    third = article.paragraphs[2]
    assert third.number == "3"
    assert third.text == "Auf die Rückforderung wird verzichtet,"
    assert [label for label, _ in third.letters] == ["a", "b"]
    assert third.letters[1][1] == (
        "wenn die Rechtsverletzung oder die unrichtige oder unvollständige "
        "Feststellung des Sachverhalts für den Empfänger nicht leicht "
        "erkennbar gewesen ist."
    )
    # Hyphenated margin heading, amounts with a thin space.
    assert found["17"].heading == "Strafbestimmung"
    assert found["17"].paragraphs[0].text == (
        "Mit Busse bis zu Fr. 20 000 wird bestraft,"
    )
    assert found["17"].paragraphs[1].text == (
        "Handelt der Täter aus Eigennutz, wird er mit einer Busse bis zu "
        "Fr. 50 000 bestraft."
    )


def test_pdf_drops_endnotes(act: Any) -> None:
    texts = [
        paragraph.text
        for article in articles(act).values()
        for paragraph in article.paragraphs
    ]

    assert not any("Fassung gemäss" in text for text in texts)
    assert not any("In Kraft seit" in text for text in texts)
    assert articles(act)["20"].paragraphs[0].text == (
        "Dieses Gesetz untersteht der Volksabstimmung. Der Regierungsrat "
        "bestimmt den Zeitpunkt des Inkrafttretens."
    )
    assert articles(act)["17a"].section_path == (
        "IVa. Staatsbeitragscontrolling",
    )


def test_pdf_errors() -> None:
    with pytest.raises(CantonalParseError):
        parse_zhlex_pdf(b"not a pdf", number="1", title="X")


@pytest.mark.parametrize(
    ("text", "line", "joined"),
    [
        ("der Be-", "siedlung dienen.", "der Besiedlung dienen."),
        ("Planungs-", "und Baugesetz", "Planungs- und Baugesetz"),
        ("die UNO-", "Generalversammlung", "die UNO-Generalversammlung"),
        (
            "des schweizerisch-",
            "italienischen Liceo",
            ("des schweizerisch-italienischen Liceo"),
        ),
        ("ist verpflich-", "tet", "ist verpflichtet"),
        ("Satz.", "Weiter", "Satz. Weiter"),
    ],
)
def test_lines_are_joined(text: str, line: str, joined: str) -> None:
    assert _continue(text, line) == joined


class _Response:
    def __init__(self, body: Any = None, content: bytes = b"") -> None:
        self.status_code = 200
        self._body = body
        self.content = content
        self.encoding = "utf-8"

    def json(self) -> Any:
        return self._body


class _Session:
    def __init__(self, answers: dict[str, _Response]) -> None:
        self.answers = answers
        self.urls: list[str] = []

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Any:
        self.urls.append(url)
        return self.answers[url]


def _client(answers: dict[str, _Response]) -> tuple[CantonalClient, _Session]:
    session = _Session(answers)
    client = CantonalClient(
        ZHLEX_HOSTS,
        session=session,  # type: ignore[arg-type]
        delay=0,
        sleep=lambda _: None,
    )
    return client, session


def test_source_fetches_every_volume_and_page() -> None:
    first = listing()
    second = {
        "data": [dict(first["data"][3], referenceNumber="132.21")],
        "numberOfResultPages": 2,
    }
    first["numberOfResultPages"] = 2
    empty = {"data": [], "numberOfResultPages": 0}
    base = (
        "https://www.zh.ch/de/politik-staat/gesetze-beschluesse/"
        "gesetzessammlung/_jcr_content/main/lawcollectionsearch_312548694."
        "zhweb-zhlex-ls.zhweb-cache.json"
    )
    answers = {
        f"{base}?fileNumber=1&page=1": _Response(first),
        f"{base}?fileNumber=1&page=2": _Response(second),
        **{
            f"{base}?fileNumber={volume}&page=1": _Response(empty)
            for volume in ZHLEX_VOLUMES[1:]
        },
    }
    client, session = _client(answers)

    acts = ZhlexSource(client).fetch_index("ZH")

    assert [act.number for act in acts] == [
        "101",
        "131.1",
        "132.1",
        "132.2",
        "132.21",
    ]
    assert len(session.urls) == 15


def test_source_fetches_page_then_pdf() -> None:
    client, session = _client(
        {
            f"https://www.zh.ch{PAGE_PATH}": _Response(
                content=page().encode("utf-8")
            ),
            PDF_URL: _Response(content=pdf()),
        }
    )
    entry = CantonalListing(
        number="132.2", title="Staatsbeitragsgesetz", key=PAGE_PATH
    )

    parsed = import_cantonal_act(ZhlexSource(client), "ZH", entry)

    assert session.urls == [f"https://www.zh.ch{PAGE_PATH}", PDF_URL]
    assert parsed.version_date == "2021-01-01"
    ((lang, documents),) = parsed.documents
    assert lang == "de"
    first = documents[0]
    assert first["sr"] == "ZH 132.2"
    assert first["article"] == "1"
    assert first["heading"] == "Begriff"
    assert first["url"] == f"https://www.zh.ch{PAGE_PATH}"
    assert first["version_articles"] == 22


def test_source_rejects_an_entry_without_page() -> None:
    client, _ = _client({})
    with pytest.raises(CantonalParseError):
        ZhlexSource(client).fetch_act(
            "ZH", CantonalListing(number="1", title="X")
        )


def test_no_article_is_reported() -> None:
    assert issubclass(CantonalNoArticle, CantonalParseError)
