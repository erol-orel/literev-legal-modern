"""Neuchâtel's systematic collection (RSN) on rsn.ne.ch.

The fixtures are real pages of ``rsn.ne.ch/DATA/program/books/rsne/``,
trimmed and kept in their encoding, windows-1252 (Word's style sheet
removed): a few rows of the systematic table (``rsn_toc_html.txt``), the act
on the communes (171.1, LCo: old, amended, with repealed articles and
groups, sub-notes, numbered and nested items, transitional provisions
and its table of contents after the articles) and the act on
administrative procedure (152.130, LPA: sections, an article in another
style, a marginal note in a Word text frame, an annex amending other
acts).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lr_fedlex.cantonal import (
    CantonalClient,
    CantonalListing,
    CantonalNoArticle,
    CantonalParseError,
    CantonalSourceError,
    import_cantonal_act,
)
from lr_fedlex.rsn import (
    RSN_HOST,
    RSN_INDEX_URL,
    RsnSource,
    parse_rsn_act,
    parse_rsn_listing,
    rsn_page,
)

FIXTURES = Path(__file__).parent / "fixtures"


def raw(name: str) -> bytes:
    return (FIXTURES / f"rsn_{name}_html.txt").read_bytes()


def page(name: str) -> str:
    return raw(name).decode("cp1252")


def by_number(name: str, number: str) -> Any:
    parsed = parse_rsn_act(page(name), number)
    return parsed, {a.article: a for a in parsed.articles[0][1]}


def test_the_listing_keeps_the_rows_linking_to_an_act() -> None:
    acts = parse_rsn_listing(page("toc"))
    assert [act.number for act in acts] == [
        "101",
        "131.0",
        "152.112",
        "152.113",
        "152.130",
    ]
    assert acts[0].title == (
        "Constitution de la République et Canton de Neuchâtel (Cst. NE), "
        "du 24 septembre 2000"
    )
    assert acts[4] == CantonalListing(
        number="152.130",
        title="Loi sur la procédure administrative (LPA), du 18 mars 2025",
    )
    # Categories (152.13) and references (« Voir sous 152.130 ») have no
    # link: they are not acts. 131.0 is listed once, from its linked row
    # (the table repeats it as a heading row without a link).
    with pytest.raises(CantonalParseError):
        parse_rsn_listing("<html><body><p>Rien</p></body></html>")


def test_an_act_reads_its_header_version_and_articles() -> None:
    parsed, articles = by_number("171_1", "171.1")
    act = parsed.act
    assert act.sr == "NE 171.1"
    assert act.languages == ("fr",)
    assert act.title("fr") == "Loi sur les communes (LCo), du 21 décembre 1964"
    assert act.abbreviation("fr") == "LCo"
    assert act.all_abbreviations == ("LCo", "LCo/NE")
    assert act.kind == "act"
    assert (
        act.url("fr")
        == rsn_page("171.1")
        == ("https://rsn.ne.ch/DATA/program/books/rsne/htm/171.1.htm")
    )
    # « Etat au 1er janvier 2026 »
    assert (parsed.version_date, parsed.valid_until) == ("2026-01-01", "")
    assert list(articles) == [
        "1",
        "2",
        "3",
        "4",
        "14",
        "15",
        "16",
        "16a",
        "17",
        "18",
        "19",
        "22",
        "23",
        "24",
        "25",
        "26",
        "49",
        "60",
        "61",
        "63",
        "91",
        "92",
        "93",
    ]


def test_article_premier_paragraphs_and_footnote_calls() -> None:
    _, articles = by_number("171_1", "171.1")
    first = articles["1"]
    assert first.heading == "Division administrative"
    assert first.section_path == ("TITRE PREMIER Dispositions générales",)
    # The footnote call « [1] » after the label is dropped.
    assert first.text == "Le canton est composé de vingt-sept communes."
    paragraphs = articles["16a"].paragraphs
    assert [p.number for p in paragraphs] == ["1", "2"]
    assert paragraphs[0].text.startswith("Les communes peuvent prévoir")
    # A footnote call inside a paragraph (« fiduciaire[7]. ») goes too.
    assert all("[" not in a.text for a in articles.values())
    # An unnumbered paragraph after an unnumbered one is kept apart.
    assert [p.text[:13] for p in articles["2"].paragraphs] == [
        "Les communes ",
        "Boudry, Brot-",
    ]


def test_headings_sections_and_sub_notes() -> None:
    _, articles = by_number("171_1", "171.1")
    absolute, relative = articles["17"], articles["18"]
    assert absolute.section_path == (
        "TITRE II Autorités communales",
        "CHAPITRE 2 Incompatibilités, exclusions",
    )
    # « Incompatibilités », then the sub-notes « A. absolues » / « B. ... ».
    assert (absolute.heading, absolute.notes) == (
        "A. absolues",
        ("Incompatibilités",),
    )
    assert relative.heading_full == "Incompatibilités / B. relatives"
    assert articles["19"].heading_full == "Exclusions"
    # A footnote call in a heading (« CHAPITRE 5[22] ») is dropped.
    assert articles["60"].section_path == (
        "TITRE V Gestion communale",
        "CHAPITRE 5 Comptes",
    )
    assert articles["93"].section_path == ("TITRE VIII Dispositions finales",)


def test_letters_numbered_items_and_repealed_parts() -> None:
    _, articles = by_number("171_1", "171.1")
    letters = articles["18"].paragraphs[0].letters
    assert [label for label, _ in letters] == ["a", "b", "c", "d"]
    assert letters[1][1] == (
        "une personne à laquelle il est ou a été lié par un partenariat "
        "enregistré fédéral ou cantonal;"
    )
    # « 3. abrogé » is left out of the list.
    assert [label for label, _ in articles["14"].paragraphs[0].letters] == [
        "1",
        "2",
        "4",
    ]
    # Paragraphs 4 and 5 « Abrogé » are left out.
    assert [p.number for p in articles["17"].paragraphs] == ["1", "2", "3"]
    # « 1 Abrogé. » leaves paragraph 2 alone.
    assert [p.number for p in articles["61"].paragraphs] == ["2"]
    # Nested items (xRetrait2a) are written into their item.
    item, text = articles["25"].paragraphs[0].letters[0]
    assert item == "1"
    assert text.startswith("Il élit au scrutin secret")
    assert "a. son bureau pour un an;" in text
    assert "b. les membres du Conseil communal" in text


def test_repealed_articles_and_groups_are_listed() -> None:
    parsed, articles = by_number("171_1", "171.1")
    # Art. 20 and 21 keep a label and a footnote (21 without its anchor);
    # « Art. 42 à Art. 48 » and « Art. 57 et Art. 58 » are groups; the
    # label of Art. 62 is split (« Art. » / « 62 »). « Art. 59 et Art. 60 »
    # is repealed, but Art. 60 is in force again.
    assert parsed.repealed == (
        "20",
        "21",
        "42",
        "43",
        "44",
        "45",
        "46",
        "47",
        "48",
        "57",
        "58",
        "59",
        "62",
        "64",
    )
    assert articles["60"].text.startswith("Les comptes communaux")


def test_text_after_the_articles_is_not_an_article() -> None:
    _, articles = by_number("171_1", "171.1")
    # The promulgation and the transitional provisions of amending acts
    # (unnumbered) follow Art. 93; the table of contents ends the act.
    assert articles["93"].text == (
        "Le Conseil d'Etat est chargé de pourvoir, s'il y a lieu, après "
        "les formalités du référendum, à la promulgation et à l'exécution "
        "de la présente loi et fixera la date de son entrée en vigueur."
    )


def test_a_recent_act_with_sections_frames_and_an_annex() -> None:
    parsed, articles = by_number("152_130", "152.130")
    # The adoption year sits in another style than the day and month.
    assert parsed.act.title("fr") == (
        "Loi sur la procédure administrative (LPA), du 18 mars 2025"
    )
    assert parsed.act.abbreviation("fr") == "LPA"
    # « État au 1er janvier 2026 »
    assert parsed.version_date == "2026-01-01"
    assert parsed.repealed == ()
    assert list(articles) == [
        "1",
        "2",
        "19",
        "25",
        "26",
        "27",
        "28",
        "29",
        "90",
        "91",
        "92",
        "135",
        "136",
    ]
    assert articles["1"].heading == "Champ d\u2019application"
    assert [p.number for p in articles["1"].paragraphs] == ["1", "2"]
    assert articles["19"].section_path[-1] == (
        "Section 1 : Forme des actes, tenue des dossiers et protection des "
        "données"
    )
    # An article without a marginal note.
    assert articles["25"].heading == ""
    # Art. 26 is a paragraph of another style (MsoNormal).
    assert articles["26"].heading == "1. autorités en charge de la procédure"
    assert [label for label, _ in articles["26"].paragraphs[0].letters] == [
        "a",
        "b",
        "c",
    ]
    # Art. 91's marginal note is a Word text frame.
    assert articles["91"].heading == "Demande reconventionnelle"
    assert (
        articles["91"]
        .paragraphs[1]
        .text.startswith(
            "Les dispositions du Code de procédure civile suisse (CPC), du 19 "
            "décembre 2008, concernant"
        )
    )
    # Unlabelled nested items (« - ») join their item.
    first = articles["28"].paragraphs[0].letters[0][1]
    assert first.startswith("une plateforme qui permet :")
    assert "l\u2019identification de la partie" in first
    # The promulgation and the annex (amended articles of other acts) are
    # not part of the last article.
    assert [p.number for p in articles["136"].paragraphs] == ["1", "2"]
    assert all("nouvelle teneur" not in a.text for a in articles.values())


def test_pages_that_are_no_act() -> None:
    with pytest.raises(CantonalParseError):
        parse_rsn_act("<html><body><p>Erreur</p></body></html>", "1")
    empty = page("152_130").split("<p class=xTitre", 1)[0]
    with pytest.raises(CantonalNoArticle):
        parse_rsn_act(empty + "</body></html>", "152.130")


class _Response:
    def __init__(self, status: int, body: bytes = b"") -> None:
        self.status_code = status
        self.content = body
        self.encoding = "ISO-8859-1"


class _Session:
    """Answers each URL from ``answers``."""

    def __init__(self, answers: dict[str, _Response]) -> None:
        self.answers = answers
        self.urls: list[str] = []

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Any:
        self.urls.append(url)
        return self.answers[url]


def source(answers: dict[str, _Response]) -> tuple[RsnSource, _Session]:
    session = _Session(answers)
    client = CantonalClient(
        [RSN_HOST],
        session=session,  # type: ignore[arg-type]
        delay=0,
        backoff=0,
        sleep=lambda _: None,
    )
    return RsnSource(client), session


def test_the_source_reads_the_table_and_an_act_in_windows_1252() -> None:
    act_url = "https://rsn.ne.ch/DATA/program/books/rsne/htm/152.130.htm"
    rsn, session = source(
        {
            RSN_INDEX_URL: _Response(200, raw("toc")),
            act_url: _Response(200, raw("152_130")),
        }
    )
    listing = rsn.fetch_index("NE")
    assert len(listing) == 5
    entry = listing[4]
    parsed = import_cantonal_act(rsn, "NE", entry)
    assert session.urls == [RSN_INDEX_URL, act_url]
    # The table's title (with the adoption date) names the act.
    assert parsed.act.title("fr") == entry.title
    documents = dict(parsed.documents)["fr"]
    assert documents[0]["sr"] == "NE 152.130"
    assert documents[0]["act_abbrs"] == ["LPA", "LPA/NE"]
    assert documents[0]["url"] == act_url
    assert documents[0]["version_date"] == "2026-01-01"
    assert documents[0]["heading"] == "Champ d\u2019application"


def test_the_source_serves_neuchatel_only_and_reports_errors() -> None:
    rsn, _ = source({RSN_INDEX_URL: _Response(500)})
    with pytest.raises(CantonalSourceError):
        rsn.fetch_index("VD")
    with pytest.raises(CantonalSourceError):
        rsn.fetch_index("NE")
