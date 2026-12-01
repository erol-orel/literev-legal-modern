"""Repair of words the Akoma Ntoso file glued together, from the HTML."""

from __future__ import annotations

from pathlib import Path

from lr_contracts import StatuteParagraph
from lr_fedlex import (
    ParsedArticle,
    html_article_words,
    parse_act,
    repair_articles,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _article(eid: str, heading: str, *texts: str) -> ParsedArticle:
    return ParsedArticle(
        article=eid.removeprefix("art_"),
        eid=eid,
        heading=heading,
        paragraphs=tuple(
            StatuteParagraph(number=str(n), text=text)
            for n, text in enumerate(texts, 1)
        ),
    )


def _html(*articles: tuple[str, str]) -> str:
    body = "".join(
        f'<article id="{eid}"><h6>Art.</h6><div class="collapseable">'
        f"{content}</div></article>"
        for eid, content in articles
    )
    return f"<html><body>{body}</body></html>"


def test_real_cpp_article_329() -> None:
    act = parse_act((FIXTURES / "cpp_fr_329.xml").read_bytes())
    html = (FIXTURES / "cpp_fr_329_html.txt").read_bytes()
    (article,), report = repair_articles(act.articles, html)
    assert report == ["art_329: sil -> si l"]
    assert "a. si l\u2019acte d\u2019accusation" in article.text
    assert "sil\u2019acte" not in article.text
    words = html_article_words(html)["art_329"]
    # Footnote numbers and footnote texts are left out of the HTML words.
    assert "ro" not in words


def test_glued_words_are_split_where_the_html_has_two() -> None:
    article = _article(
        "art_2",
        "Champ beiStraftaten",
        "domicile dans un de ces Étatsque dans la mesure",
    )
    html = _html(
        (
            "art_2",
            "<p>Champ bei Straftaten</p>"
            "<p>domicile dans un de ces États que dans la mesure</p>",
        )
    )
    (fixed,), report = repair_articles((article,), html)
    assert fixed.heading == "Champ bei Straftaten"
    assert fixed.paragraphs[0].text == (
        "domicile dans un de ces États que dans la mesure"
    )
    assert report == [
        "art_2: beiStraftaten -> bei Straftaten",
        "art_2: Étatsque -> États que",
    ]


def test_a_glued_digit_is_split() -> None:
    article = _article("art_39", "", "giusta i capoversi1 e 2")
    html = _html(("art_39", "<p>giusta i capoversi 1 e 2</p>"))
    (fixed,), report = repair_articles((article,), html)
    assert fixed.paragraphs[0].text == "giusta i capoversi 1 e 2"
    assert report == ["art_39: capoversi1 -> capoversi 1"]


def test_container_headings_are_checked_against_the_html_sections() -> None:
    glued = "Vertretung verpfändeter Aktienund Stammanteile"
    article = ParsedArticle(
        article="905",
        eid="art_905",
        heading=glued,
        paragraphs=(StatuteParagraph(number="1", text="Text."),),
        section_path=("Zweite Abteilung: Die Fahrnispfandrechteund",),
        notes=("Pfandrecht an Forderungen", glued),
    )
    html = (
        '<section id="lvl_II"><div class="heading" role="heading">'
        "<a>II.<b></b> Vertretung verpfändeter Aktien<b> </b>und "
        'Stammanteile</a><sup><sup><a href="#fn-1">686</a></sup></sup></div>'
        '<div class="footnotes"><p>AS 1 2</p></div>'
        '<article id="art_905"><h6>Art. 905</h6>'
        '<div class="collapseable"><p>Text.</p></div></article></section>'
    )
    (fixed,), report = repair_articles((article,), html)
    split = "Vertretung verpfändeter Aktien und Stammanteile"
    assert (fixed.heading, fixed.notes[-1]) == (split, split)
    assert fixed.notes[0] == "Pfandrecht an Forderungen"
    # Not in any HTML heading: left as it is.
    assert fixed.section_path == article.section_path
    assert report == ["art_905: Aktienund -> Aktien und"]


def test_html_separator_is_kept() -> None:
    article = _article("art_26", "", "Öffentlichrechtliche Folgen")
    html = _html(("art_26", "<p>Öffentlich-rechtliche Folgen</p>"))
    (fixed,), _ = repair_articles((article,), html)
    assert fixed.paragraphs[0].text == "Öffentlich-rechtliche Folgen"


def test_no_false_splits() -> None:
    article = _article(
        "art_1",
        "Délais",
        "Les délais et des termes; Schadenersatz; od altro",
    )
    html = _html(
        # "délai(s)" and "de(s)" put a one-letter word after the stem.
        ("art_1", "<p>Le délai(s) de(s) terme(s); Schaden-ersatz; o d</p>"),
        # The compound appears elsewhere in the document.
        ("art_2", "<p>Schadenersatz</p>"),
    )
    (fixed,), report = repair_articles((article,), html)
    assert report == []
    assert fixed == article


def test_articles_absent_from_the_html_are_unchanged() -> None:
    article = _article("art_9", "", "Étatsque")
    assert repair_articles((article,), _html(("art_1", "x"))) == (
        (article,),
        [],
    )


def test_footnote_markers_and_texts_are_ignored() -> None:
    html = (
        '<article id="art_5"><p>Texte<sup><a href="#fn-1">12</a></sup> '
        'suivant<sup>bis</sup></p><div class="footnotes"><p>RO 2023 1</p>'
        "<div>inner</div></div><p>fin</p></article>"
    )
    assert html_article_words(html)["art_5"] == [
        "texte",
        "suivantbis",
        "fin",
    ]
