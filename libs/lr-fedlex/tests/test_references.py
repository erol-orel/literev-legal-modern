from __future__ import annotations

import pytest

from lr_fedlex import extract_references, format_reference, parse_reference


def _fields(text: str) -> tuple[object, ...]:
    reference = parse_reference(text)
    assert reference is not None, text
    return (
        reference.act,
        reference.sr,
        reference.article,
        reference.paragraph,
        reference.letter,
        reference.number,
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # French
        ("art. 429 al. 1 let. c CPP", ("CPP", "312.0", "429", "1", "c", None)),
        ("Art. 429 al. 1 let. c CPP", ("CPP", "312.0", "429", "1", "c", None)),
        ("art. 8 Cst.", ("Cst.", "101", "8", None, None, None)),
        ("art. 8 cst", ("cst", "101", "8", None, None, None)),
        ("art. 7 ch. 2 CP", ("CP", "311.0", "7", None, None, "2")),
        ("art. 5 par. 5 CEDH", ("CEDH", "0.101", "5", "5", None, None)),
        ("art. 5 § 1 let. c CEDH", ("CEDH", "0.101", "5", "1", "c", None)),
        ("art. 6 ch. 1 CEDH", ("CEDH", "0.101", "6", "1", None, None)),
        (
            "art. 6 par. 1 de la CEDH",
            ("CEDH", "0.101", "6", "1", None, None),
        ),
        ("art. 335 bis CP", ("CP", "311.0", "335bis", None, None, None)),
        ("art. 64abis LEI", ("LEI", "142.20", "64abis", None, None, None)),
        ("art. 12 al 3 CPP", ("CPP", "312.0", "12", "3", None, None)),
        (
            "art. 29 al. 2, 1re phrase, Cst.",
            ("Cst.", "101", "29", "2", None, None),
        ),
        (
            "art. 14 par. 3 let. g Pacte ONU II",
            ("Pacte ONU II", "0.103.2", "14", "3", "g", None),
        ),
        (
            "art. 1 Tit. fin. CC",
            ("CC", "210", "1 Tit. fin.", None, None, None),
        ),
        (
            "art. 82 al. 1bis LTF",
            ("LTF", "173.110", "82", "1bis", None, None),
        ),
        # German
        (
            "Art. 429 Abs. 1 lit. c StPO",
            ("StPO", "312.0", "429", "1", "c", None),
        ),
        (
            "Art. 429 Abs. 1 Bst. c StPO",
            ("StPO", "312.0", "429", "1", "c", None),
        ),
        ("Art. 5 Ziff. 5 EMRK", ("EMRK", "0.101", "5", "5", None, None)),
        (
            "Art. 6 Ziff. 3 lit. c EMRK",
            ("EMRK", "0.101", "6", "3", "c", None),
        ),
        ("Art. 29 Abs. 2 Satz 1 BV", ("BV", "101", "29", "2", None, None)),
        ("Art. 269bis StPO", ("StPO", "312.0", "269bis", None, None, None)),
        ("Art. 1 SchlT ZGB", ("ZGB", "210", "1 Tit. fin.", None, None, None)),
        (
            "Art. 14 Abs. 3 lit. g UNO-Pakt II",
            ("UNO-Pakt II", "0.103.2", "14", "3", "g", None),
        ),
        (
            "Art. 5 Abs. 1 bis 3 StPO",
            ("StPO", "312.0", "5", "1", None, None),
        ),
        # Italian
        (
            "art. 429 cpv. 1 lett. c CPP",
            ("CPP", "312.0", "429", "1", "c", None),
        ),
        ("art. 6 n. 1 CEDU", ("CEDU", "0.101", "6", "1", None, None)),
        ("art. 12 del CP", ("CP", "311.0", "12", None, None, None)),
        ("articolo 8 Cost.", ("Cost.", "101", "8", None, None, None)),
        # Unknown acts are kept, without SR number.
        ("art. 20 LPAC", ("LPAC", None, "20", None, None, None)),
        ("art. 5 LPA/GE", ("LPA/GE", None, "5", None, None, None)),
        ("Art. 5 StPO/ZH", ("StPO/ZH", None, "5", None, None, None)),
        ("art. 12 aCP", ("aCP", None, "12", None, None, None)),
        # No act at all.
        ("l'art. 5 de la loi", (None, None, "5", None, None, None)),
        ("Art. 8 BGE 140 III 86", (None, None, "8", None, None, None)),
        # Bare citations accepted by parse_reference.
        ("429 al. 1 let. c CPP", ("CPP", "312.0", "429", "1", "c", None)),
        ("CPP 429", ("CPP", "312.0", "429", None, None, None)),
        ("StPO Art. 429 Abs. 1", ("StPO", "312.0", "429", "1", None, None)),
    ],
)
def test_parse_reference(text: str, expected: tuple[object, ...]) -> None:
    assert _fields(text) == expected


def test_following_articles() -> None:
    for text in ("art. 41 ss CO", "Art. 41 ff. OR", "art. 41 segg. CO"):
        reference = parse_reference(text)
        assert reference is not None
        assert (reference.sr, reference.article, reference.following) == (
            "220",
            "41",
            True,
        )


def test_article_ranges() -> None:
    for text in (
        "art. 429-431 CPP",
        "art. 429\u2013431 CPP",
        "Art. 429 bis 431 StPO",
        "articles 429 à 431 CPP",
    ):
        reference = parse_reference(text)
        assert reference is not None, text
        assert (reference.sr, reference.article, reference.article_end) == (
            "312.0",
            "429",
            "431",
        )


def test_list_takes_the_act_of_the_last_article() -> None:
    references = extract_references("art. 429 et 430 CPP")
    assert [(r.article, r.sr) for r in references] == [
        ("429", "312.0"),
        ("430", "312.0"),
    ]
    italian = extract_references("artt. 429 e 430 CPP")
    assert [(r.article, r.act) for r in italian] == [
        ("429", "CPP"),
        ("430", "CPP"),
    ]


def test_list_with_different_acts() -> None:
    references = extract_references("art. 29 al. 2 Cst. et 6 par. 1 CEDH")
    assert [(r.sr, r.article, r.paragraph) for r in references] == [
        ("101", "29", "2"),
        ("0.101", "6", "1"),
    ]


def test_related_provisions_share_the_act() -> None:
    text = "art. 429 al. 1 let. c en relation avec l'art. 431 CPP"
    references = extract_references(text)
    assert [(r.article, r.letter, r.sr) for r in references] == [
        ("429", "c", "312.0"),
        ("431", None, "312.0"),
    ]
    german = extract_references("Art. 8 Abs. 1 BV i.V.m. Art. 6 EMRK")
    assert [(r.article, r.sr) for r in german] == [
        ("8", "101"),
        ("6", "0.101"),
    ]


def test_paragraph_lists_are_not_articles() -> None:
    references = extract_references("art. 29 al. 1 et 2 Cst.")
    assert [(r.article, r.paragraph, r.sr) for r in references] == [
        ("29", "1", "101")
    ]
    references = extract_references("art. 5 al. 1, 6 al. 2 CPP")
    assert [(r.article, r.paragraph) for r in references] == [
        ("5", "1"),
        ("6", "2"),
    ]


def test_bare_numbers_after_a_citation_are_not_articles() -> None:
    references = extract_references("art. 5 CEDH et 10 jours plus tard")
    assert [(r.article, r.sr) for r in references] == [("5", "0.101")]


def test_offsets_and_text_point_into_the_original() -> None:
    text = "Selon l'art. 2 al. 2 CC; art. 8 CEDH, le juge statue."
    references = extract_references(text)
    assert [r.text for r in references] == ["art. 2 al. 2 CC", "art. 8 CEDH"]
    for reference in references:
        assert text[reference.start : reference.end] == reference.text


def test_sentence_final_dot_is_not_part_of_the_act() -> None:
    references = extract_references("Il est puni selon l'art. 111 CP.")
    assert [(r.act, r.text) for r in references] == [("CP", "art. 111 CP")]
    dotted = extract_references("Voir art. 8 Cst. Ensuite")
    assert dotted[0].act == "Cst."


def test_german_plural_marker_is_not_a_letter() -> None:
    reference = parse_reference("Artikel 178 Buchstaben c StPO")
    assert reference is not None
    assert (reference.article, reference.letter, reference.sr) == (
        "178",
        "c",
        "312.0",
    )


def test_transitional_provisions_are_not_confused_with_the_code() -> None:
    reference = parse_reference("art. 1 disp. trans. CO")
    assert reference is not None
    assert reference.article == "1 disp. trans."


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "art.",
        "art. abc",
        "Abs. 1 bis 3",
        "Art. 12345 StGB",
        "\x00art.﻿ 5",
        "§§§ art art art",
        12,
    ],
)
def test_odd_input_never_raises(text: object) -> None:
    assert parse_reference(text) is None  # type: ignore[arg-type]
    assert extract_references(text) == []  # type: ignore[arg-type]


def test_long_inputs_stay_fast() -> None:
    assert extract_references("art. " * 5000) == []
    many = extract_references("art. 5 CPP; " * 2000)
    assert len(many) == 2000
    assert all(r.sr == "312.0" for r in many)


@pytest.mark.parametrize(
    ("text", "lang", "expected"),
    [
        ("art. 429 al. 1 let. c CPP", "de", "Art. 429 Abs. 1 Bst. c StPO"),
        ("Art. 429 Abs. 1 lit. c StPO", "fr", "art. 429 al. 1 let. c CPP"),
        ("art. 429 al. 1 let. c CPP", "it", "art. 429 cpv. 1 lett. c CPP"),
        ("art. 5 par. 5 CEDH", "de", "Art. 5 Ziff. 5 EMRK"),
        ("art. 5 par. 5 CEDH", "it", "art. 5 par. 5 CEDU"),
        ("art. 41 ss CO", "de", "Art. 41 ff. OR"),
        ("art. 429-431 CPP", "fr", "art. 429-431 CPP"),
        ("Art. 1 SchlT ZGB", "fr", "art. 1 Tit. fin. CC"),
        ("art. 1 Tit. fin. CC", "de", "Art. 1 SchlT ZGB"),
        ("art. 20 LPAC", "de", "Art. 20 LPAC"),
        ("art. 7 ch. 2 CP", "xx", "art. 7 ch. 2 CP"),
    ],
)
def test_format_reference(text: str, lang: str, expected: str) -> None:
    reference = parse_reference(text)
    assert reference is not None
    assert format_reference(reference, lang) == expected
