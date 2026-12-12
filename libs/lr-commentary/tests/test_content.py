"""Splitting a commentary's HTML into margin paragraphs."""

from __future__ import annotations

from typing import Any

from lr_commentary.content import count_footnotes, parse_content


def test_original_paragraphs_headings_and_footnotes(
    detail_de: dict[str, Any],
) -> None:
    paragraphs = parse_content(detail_de["content"])

    assert [p.number for p in paragraphs] == [
        "1",
        "2",
        "3",
        "4",
        "5",
        "9",
        "10",
        "11",
    ]
    first = paragraphs[0]
    assert first.text.startswith(
        "Seit der erstmaligen Einführung im Jahr 1862 durch den Kanton Waadt"
    )
    # Footnotes are counted, not kept in the text.
    assert first.footnotes == 9
    assert "Botschaft 2011, S. 6024" not in first.text
    assert "im DBG und im StHG." in first.text
    assert first.headings == ("I. Entstehungsgeschichte",)
    assert first.anchor == "p1"
    tenth = next(p for p in paragraphs if p.number == "10")
    assert tenth.headings == (
        "IV. Subjektive Tatbestandselemente (Abs. 1 und 2)",
        "A. Natürliche Person als Steuersubjekt (Abs. 1)",
        "1. Keine Schweizer Staatsangehörigkeit (Abs. 1 lit. a)",
    )
    # The bibliography after the last numbered paragraph is left out.
    assert "Arter Oliver" not in paragraphs[-1].text
    assert count_footnotes(detail_de["content"]) == sum(
        p.footnotes for p in paragraphs
    )


def test_machine_translation_has_the_same_numbers_and_no_footnotes(
    detail_de: dict[str, Any], detail_fr: dict[str, Any]
) -> None:
    german = parse_content(detail_de["content"])
    french = parse_content(detail_fr["content"])

    assert [p.number for p in french] == [p.number for p in german]
    assert count_footnotes(detail_fr["content"]) == 0
    assert french[0].text.startswith("Depuis son introduction")
    assert french[0].headings == ("I. Historique",)


def test_unnumbered_blocks_belong_to_the_open_paragraph() -> None:
    html = (
        "<h2>I. Grundsatz</h2>"
        '<p id="p1"><span class="paragraph-nr">1 </span>Drei Fälle:</p>'
        '<ul><li>erstens;</li><li>zweitens<footnote data-content="x">'
        "<footnote>y</footnote>x</footnote> .</li></ul>"
        "<p>Ergänzung.</p>"
        '<p id="p2"><span class="paragraph-nr">2</span> Zweiter Absatz.</p>'
        "<h2>Literaturverzeichnis</h2><p>Autor, Titel, 2020.</p>"
    )

    paragraphs = parse_content(html)

    assert [p.number for p in paragraphs] == ["1", "2"]
    assert paragraphs[0].text == "Drei Fälle:\nerstens;\nzweitens.\nErgänzung."
    assert paragraphs[0].footnotes == 1
    assert paragraphs[1].text == "Zweiter Absatz."
    assert paragraphs[1].headings == ("I. Grundsatz",)


def test_the_number_span_opens_a_paragraph_whose_id_is_missing() -> None:
    # Ten paragraphs of the platform carry no id, one commentary ends
    # every id in a no-break space (December 2026).
    html = (
        '<p id="p1&nbsp;"><span class="paragraph-nr">1 </span>Erster.</p>'
        '<p><span class="paragraph-nr">2 </span> Zweiter.</p>'
        "<p>Ergänzung zum zweiten.</p>"
        '<p id="p3"><span class="paragraph-nr">3</span>Dritter.</p>'
        '<p>Kein <span class="paragraph-nr">4</span> Anfang.</p>'
    )

    paragraphs = parse_content(html)

    assert [p.number for p in paragraphs] == ["1", "2", "3"]
    assert paragraphs[1].text == "Zweiter.\nErgänzung zum zweiten."
    assert paragraphs[2].text == "Dritter.\nKein Anfang."


def test_commentary_without_margin_numbers_has_no_paragraphs() -> None:
    assert (
        parse_content("<h2>Einleitung</h2><p>Text ohne Randziffer.</p>") == []
    )
    assert parse_content("") == []


def test_invisible_characters_and_spaces_are_cleaned() -> None:
    html = (
        '<p id="p3"><span class="paragraph-nr">3</span>'
        "Steuer\N{SOFT HYPHEN}pflicht\xa0\xa0nach Art.\N{NARROW NO-BREAK SPACE}14"
        " ; voir art. 5 , al. 2 .</p>"
    )

    (paragraph,) = parse_content(html)

    assert paragraph.text == "Steuerpflicht nach Art. 14 ; voir art. 5, al. 2."
