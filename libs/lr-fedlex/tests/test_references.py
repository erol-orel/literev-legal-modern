from __future__ import annotations

import time

import pytest

import lr_fedlex.catalogue as catalogue_module

from lr_fedlex import (
    CATALOGUE,
    ActCatalogue,
    FedlexAct,
    extract_references,
    format_reference,
    parse_reference,
)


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
        ("Art. 3 Abs. 1 KRK", ("KRK", "0.107", "3", "1", None, None)),
        # An annex's article is not the agreement's.
        (
            "Art. 5 Abs. 1 Anhang I FZA",
            ("FZA", "0.142.112.681", "5 annexe I", "1", None, None),
        ),
        (
            "art. 5 par. 1 de l'annexe I à l'ALCP",
            ("ALCP", "0.142.112.681", "5 annexe I", "1", None, None),
        ),
        ("art. 5 ALCP", ("ALCP", "0.142.112.681", "5", None, None, None)),
        (
            "Art. 68 VO Nr. 883/2004",
            ("VO Nr. 883/2004", "0.831.109.268.1", "68", None, None, None),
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


# --- Cases from the review ------------------------------------------------


@pytest.mark.parametrize(
    "citation",
    [
        "art. 36 Cst./GE",
        "art. 9 Cst-GE",
        "art. 24 Cst. GE",
        "art. 9 Cst./VD",
        "art. 8 Cost./TI",
        "art. 18 CPP-GE",
        "art. 9 Cst/GE",
        "art. 9 Cst. gen.",
        "art. 9 Cst. genevoise",
        "art. 8 Cost. cant.",
        "art. 1 al. 1 CPC/GE",
        "Art. 9 KV ZH",
        "art. 8 CC-GE",
    ],
)
def test_cantonal_acts_are_not_federal(citation: str) -> None:
    references = extract_references(citation)
    assert references
    assert all(reference.sr is None for reference in references)
    assert references[0].act is not None


def test_cantonal_and_federal_in_one_sentence() -> None:
    references = extract_references(
        "art. 6 par. 1 CEDH et 29 al. 2 Cst./GE; art. 24 Cst-GE et art. 8 Cst."
    )
    assert [(r.article, r.act, r.sr) for r in references] == [
        ("6", "CEDH", "0.101"),
        ("29", "Cst./GE", None),
        ("24", "Cst-GE", None),
        ("8", "Cst.", "101"),
    ]


@pytest.mark.parametrize(
    ("citation", "expected"),
    [
        # Paragraph lists are carried, not turned into articles.
        ("art. 3 al. 1 et 2 let. b LEI", [("3", ("1", "2"), ("b",))]),
        ("art. 41 al. 1 et 2 CO", [("41", ("1", "2"), ())]),
        ("art. 5 al. 1 et 6 CPP", [("5", ("1", "6"), ())]),
        ("art. 336c al. 1 let. c et al. 2 CO", [("336c", ("1", "2"), ("c",))]),
        ("art. 97 al. 1 let. a et al. 2 CP", [("97", ("1", "2"), ("a",))]),
        ("art. 3 al. 2 let. b à d LEI", [("3", ("2",), ("b", "c", "d"))]),
        ("Art. 5 Abs. 1-3 StPO", [("5", ("1", "2", "3"), ())]),
        # A number with its own paragraph is the next article.
        (
            "art. 5 al. 1 et 6 al. 2 CPP",
            [("5", ("1",), ()), ("6", ("2",), ())],
        ),
        (
            "art. 336c al. 1 let. c et 337 CO",
            [("336c", ("1",), ("c",)), ("337", (), ())],
        ),
    ],
)
def test_designation_lists(
    citation: str, expected: list[tuple[str, tuple[str, ...], tuple[str, ...]]]
) -> None:
    references = extract_references(citation)
    assert [
        (r.article, r.paragraphs, r.letters) for r in references
    ] == expected
    assert all(r.sr is not None for r in references)
    assert references[0].paragraph == (expected[0][1] or (None,))[0]


@pytest.mark.parametrize(
    "citation",
    [
        "art. 10 al. 3 in fine CPP",
        "art. 10 al. 3 i.f. CPP",
        "art. 10 al. 3 première phrase CPP",
        "art. 10 al. 3 2e phrase CPP",
        "Art. 10 Abs. 3 zweiter Satz StPO",
        "Art. 10 Abs. 3 Satz 2 StPO",
        "Art. 10 Abs. 3 S. 2 StPO",
        "art. 10 cpv. 3 secondo periodo CPP",
    ],
)
def test_sentence_designations_keep_the_act(citation: str) -> None:
    reference = parse_reference(citation)
    assert reference is not None
    assert (reference.sr, reference.article, reference.paragraph) == (
        "312.0",
        "10",
        "3",
    )
    assert reference.following is False


@pytest.mark.parametrize(
    ("citation", "article", "following"),
    [
        ("art. 41 e segg. CO", "41", True),
        ("art. 429s. CPP", "429", True),
        ("art. 1er al. 1 CC", "1", False),
        ("art. 1er CC", "1", False),
        ("article premier CC", "1", False),
        ("art. premier CC", "1", False),
    ],
)
def test_ordinals_and_following(
    citation: str, article: str, following: bool
) -> None:
    reference = parse_reference(citation)
    assert reference is not None
    assert reference.sr is not None
    assert (reference.article, reference.following) == (article, following)


def test_range_spelled_with_two_articles() -> None:
    reference = parse_reference("Art. 2 bis Art. 4 ZGB")
    assert reference is not None
    assert (reference.article, reference.article_end, reference.sr) == (
        "2",
        "4",
        "210",
    )
    assert parse_reference("art. 4 bis CC").article == "4bis"


def test_alinea_premier() -> None:
    reference = parse_reference("article 429 alinéa premier lettre c du CPP")
    assert reference is not None
    assert (reference.article, reference.paragraph, reference.letter) == (
        "429",
        "1",
        "c",
    )


@pytest.mark.parametrize(
    "text",
    [
        "art. 1" + " " * 4000,
        "art. 1 al." + " " * 4000,
        "art. 1" + " ," * 3000,
        "art. 1 al. 1" + " et 2" * 2000,
    ],
)
def test_runs_of_spaces_and_lists_are_linear(text: str) -> None:
    start = time.perf_counter()
    extract_references(text)
    assert time.perf_counter() - start < 0.5


@pytest.mark.parametrize(
    ("text", "lang", "expected"),
    [
        ("art. 140 ch. 1 al. 2 CP", "fr", "art. 140 ch. 1 al. 2 CP"),
        ("art. 140 ch. 1 al. 2 CP", "de", "Art. 140 Ziff. 1 Abs. 2 StGB"),
        ("art. 28a al. 1 ch. 2 CC", "fr", "art. 28a al. 1 ch. 2 CC"),
        ("Art. 1-4 SchlT ZGB", "de", "Art. 1-4 SchlT ZGB"),
        ("Art. 1-4 SchlT ZGB", "fr", "art. 1-4 Tit. fin. CC"),
        ("art. 1 disp. trans. CO", "de", "Art. 1 ÜBest. OR"),
        ("art. 1 disp. fin. CO", "de", "Art. 1 SchlB OR"),
        ("art. 41 al. 1 et 2 CO", "it", "art. 41 cpv. 1 e 2 CO"),
        (
            "art. 3 al. 2 let. b à d LEI",
            "de",
            "Art. 3 Abs. 2 Bst. b, c und d AIG",
        ),
        ("art. 36 Cst./GE", "de", "Art. 36 Cst./GE"),
    ],
)
def test_format_reference_keeps_order_and_lists(
    text: str, lang: str, expected: str
) -> None:
    reference = parse_reference(text)
    assert reference is not None
    assert format_reference(reference, lang) == expected


# Acts of the generated catalogue (lr_fedlex.inventory), resolved only when
# one act uses the abbreviation and only as written.
GENERATED = (
    ("241", {"fr": "LCD", "de": "UWG", "it": "LCSl"}),
    ("251", {"fr": "LCart", "de": "KG", "it": "LCart"}),
    ("455", {"fr": "LPA", "de": "TSchG", "it": "LPAn"}),
    ("748.0", {"fr": "LA", "de": "LFG", "it": "LNA"}),
    ("814.20", {"fr": "LEaux", "de": "GSchG", "it": "LPAc"}),
    ("822.111", {"fr": "OLT 1", "de": "ArGV 1", "it": "OLL 1"}),
    ("943.02", {"fr": "LMI", "de": "BGBM", "it": "LMI"}),
    ("999.1", {"fr": "LMI"}),
    ("999.2", {"fr": "CO", "de": "Ord. X"}),
    # The same once case and hyphens are dropped, four acts as written.
    ("142.201", {"fr": "OASA", "de": "VZAE", "it": "OASA"}),
    ("814.812.34", {"it": "OAS-A"}),
    ("832.112.31", {"fr": "OPAS", "de": "KLV", "it": "OPre"}),
    ("814.310.1", {"de": "KlV"}),
)


def _use(monkeypatch: pytest.MonkeyPatch, catalogue: ActCatalogue) -> None:
    """Make ``catalogue`` the default catalogue for one test."""
    monkeypatch.setattr(catalogue_module, "_path", "")
    monkeypatch.setattr(
        catalogue_module,
        "_current",
        catalogue_module.CatalogueSource(catalogue),
    )


@pytest.fixture
def generated_catalogue(monkeypatch: pytest.MonkeyPatch) -> ActCatalogue:
    acts = [
        FedlexAct(
            sr=sr,
            eli=f"eli/cc/2000/{sr}",
            abbreviations=tuple(abbreviations.items()),
            titles=(("fr", f"Acte {sr}"),),
            kind="act",
        )
        for sr, abbreviations in GENERATED
    ]
    catalogue = ActCatalogue(CATALOGUE, acts)
    _use(monkeypatch, catalogue)
    return catalogue


@pytest.mark.usefixtures("generated_catalogue")
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("art. 3 al. 1 let. a LCD", ("LCD", "241", "3", "1", "a", None)),
        ("Art. 3 Abs. 1 lit. a UWG", ("UWG", "241", "3", "1", "a", None)),
        ("art. 5 LCart", ("LCart", "251", "5", None, None, None)),
        ("Art. 7 Abs. 2 KG", ("KG", "251", "7", "2", None, None)),
        ("art. 13 al. 2 OLT 1", ("OLT 1", "822.111", "13", "2", None, None)),
        ("art. 3 de la LCD", ("LCD", "241", "3", None, None, None)),
        ("art. 3 LCD.", ("LCD", "241", "3", None, None, None)),
        ("Art. 2 Ord. X", ("Ord. X", "999.2", "2", None, None, None)),
        ("LCD 3 al. 1", ("LCD", "241", "3", "1", None, None)),
        ("UWG Art. 3", ("UWG", "241", "3", None, None, None)),
        # Curated abbreviations keep precedence and any case.
        ("art. 41 CO", ("CO", "220", "41", None, None, None)),
        ("art. 8 cst", ("cst", "101", "8", None, None, None)),
        # Generated ones match as written only.
        ("art. 5 LA", ("LA", "748.0", "5", None, None, None)),
        ("art. 3 lcd", (None, None, "3", None, None, None)),
        # The federal LPAc (Water Protection Act, in Italian) is not the
        # Geneva LPAC.
        ("art. 62 LPAc", ("LPAc", "814.20", "62", None, None, None)),
        ("art. 20 LPAC", ("LPAC", None, "20", None, None, None)),
        # Two acts use LMI; LPA is withheld: kept as written, unresolved.
        ("art. 2 LMI", ("LMI", None, "2", None, None, None)),
        ("art. 61 al. 1 LPA", ("LPA", None, "61", "1", None, None)),
        # Cantonal acts are never resolved.
        ("art. 3 LCD/GE", ("LCD/GE", None, "3", None, None, None)),
        ("art. 3 LCD-GE", ("LCD-GE", None, "3", None, None, None)),
        # An abbreviation not used without its number.
        ("art. 13 OLT", ("OLT", None, "13", None, None, None)),
        # Abbreviations that differ only by case or a hyphen.
        ("art. 31 al. 1 OASA", ("OASA", "142.201", "31", "1", None, None)),
        ("art. 2 OAS-A", ("OAS-A", "814.812.34", "2", None, None, None)),
        ("Art. 7 Abs. 2 KLV", ("KLV", "832.112.31", "7", "2", None, None)),
        ("Art. 3 KlV", ("KlV", "814.310.1", "3", None, None, None)),
    ],
)
def test_generated_acts_in_citations(
    text: str, expected: tuple[object, ...]
) -> None:
    assert _fields(text) == expected


@pytest.mark.usefixtures("generated_catalogue")
def test_generated_acts_in_running_text() -> None:
    text = (
        "Selon l'art. 5 la loi s'applique; voir les art. 2 et 3 LCD ainsi "
        "que l'art. 13 OLT 1 et l'art. 5 al. 1 let. a LCart."
    )
    found = [
        (ref.act, ref.sr, ref.article) for ref in extract_references(text)
    ]
    assert found == [
        (None, None, "5"),
        ("LCD", "241", "2"),
        ("LCD", "241", "3"),
        ("OLT 1", "822.111", "13"),
        ("LCart", "251", "5"),
    ]


@pytest.mark.usefixtures("generated_catalogue")
def test_format_reference_of_a_generated_act() -> None:
    reference = parse_reference("art. 3 al. 1 let. a LCD")
    assert reference is not None
    assert format_reference(reference, "de") == "Art. 3 Abs. 1 Bst. a UWG"
    assert format_reference(reference, "it") == "art. 3 cpv. 1 lett. a LCSl"


LPERS = FedlexAct(
    sr="172.220.1",
    eli="eli/cc/2001/123",
    abbreviations=(("fr", "LPers"), ("de", "BPG"), ("it", "LPers")),
    titles=(
        ("fr", "Loi sur le personnel de la Confédération"),
        ("de", "Bundespersonalgesetz"),
    ),
    kind="act",
)


@pytest.mark.parametrize(
    ("text", "federal", "sr"),
    [
        # A federal text: the generated act.
        ("art. 12 LPers", True, "172.220.1"),
        # A cantonal decision: the canton's own staff act.
        ("art. 12 LPers", False, None),
        ("Art. 12 BPG", False, None),
        # Unless the text designates the federal act: SR number or title.
        ("art. 12 LPers (RS 172.220.1)", False, "172.220.1"),
        ("art. 12 LPers (SR\u00a0172.220.1)", False, "172.220.1"),
        ("art. 12 LPers (RS 172.220.10)", False, None),
        (
            "La loi sur le personnel de la Confédération s'applique "
            "(art. 12 LPers).",
            False,
            "172.220.1",
        ),
        (
            "Gemäss Art. 12 BPG (Bundespersonalgesetz)",
            False,
            "172.220.1",
        ),
        # Curated acts resolve in every text.
        ("art. 429 CPP", False, "312.0"),
    ],
)
def test_generated_acts_in_a_text_that_is_not_federal(
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    federal: bool,
    sr: str | None,
) -> None:
    _use(monkeypatch, ActCatalogue(CATALOGUE, [LPERS]))
    (reference,) = extract_references(text, federal=federal)
    assert reference.sr == sr
    parsed = parse_reference(text, federal=federal)
    assert parsed is not None and parsed.sr == sr


def test_a_geneva_text_reads_every_federal_act_no_geneva_act_bears(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The whole rsGE is known: « LPers », which no Geneva act bears, is the
    # federal act in a Geneva decision; « LPA » stays the Geneva act.
    _use(monkeypatch, ActCatalogue(CATALOGUE, [LPERS]))
    (federal,) = extract_references(
        "art. 12 LPers", federal=False, canton="GE"
    )
    assert (federal.sr, federal.canton) == ("172.220.1", None)
    (local,) = extract_references("art. 62 LPA", federal=False, canton="GE")
    assert (local.cantonal_sr, local.canton) == ("E 5 10", "GE")
    # Another canton's collection is not known: the act stays unresolved.
    (other,) = extract_references("art. 12 LPers", federal=False, canton="VD")
    assert other.sr is None


LAMAL = FedlexAct(
    sr="832.10",
    eli="eli/cc/1995/1328_1328_1328",
    abbreviations=(("fr", "LAMal"), ("de", "KVG"), ("it", "LAMal")),
    titles=(
        ("fr", "Loi fédérale sur l'assurance-maladie"),
        ("de", "Bundesgesetz über die Krankenversicherung"),
        ("it", "Legge federale sull'assicurazione malattie"),
    ),
    kind="act",
)


@pytest.mark.parametrize(
    ("text", "sr"),
    [
        # The title as acts are cited: with their enactment date inside.
        (
            "La loi fédérale du 18 mars 1994 sur l'assurance-maladie "
            "(LAMal) prévoit à l'art. 32 LAMal",
            "832.10",
        ),
        (
            "La loi fédérale sur l'assurance-maladie du 18 mars 1994 "
            "(LAMal), art. 32 LAMal",
            "832.10",
        ),
        (
            "Das Bundesgesetz vom 18.\u00a0März 1994 über die "
            "Krankenversicherung (KVG) sieht in Art. 32 KVG vor",
            "832.10",
        ),
        (
            "La legge federale del 18 marzo 1994 sull\u2019assicurazione "
            "malattie (LAMal), art. 32 LAMal",
            "832.10",
        ),
        # Without the title or the SR number, the canton's act.
        ("Selon l'art. 32 LAMal du 18 mars 1994", None),
    ],
)
def test_titles_with_their_date_designate_the_act(
    monkeypatch: pytest.MonkeyPatch, text: str, sr: str | None
) -> None:
    _use(monkeypatch, ActCatalogue(CATALOGUE, [LAMAL]))
    (reference,) = extract_references(text, federal=False)
    assert reference.sr == sr


def test_bare_citations_of_generated_acts_in_a_text_that_is_not_federal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use(monkeypatch, ActCatalogue(CATALOGUE, [LPERS]))
    for text in ("LPers 12", "12 LPers", "LPers Art. 12"):
        federal = parse_reference(text)
        cantonal = parse_reference(text, federal=False)
        assert federal is not None and federal.sr == "172.220.1", text
        assert cantonal is not None and cantonal.sr is None, text
        assert cantonal.act == "LPers"


def test_a_large_catalogue_keeps_parsing_fast(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    acts = [
        FedlexAct(
            sr=f"9{n // 100}.{n % 100}",
            eli=f"eli/cc/2000/{n}",
            abbreviations=(("fr", f"LX{n}"), ("de", f"XG {n}")),
            titles=(("fr", f"Loi {n}"),),
            kind="act",
        )
        for n in range(3000)
    ]
    _use(monkeypatch, ActCatalogue(CATALOGUE, acts))
    text = "Vu l'art. 429 al. 1 let. c CPP et l'art. 2 LX2999. " * 2000
    start = time.perf_counter()
    references = extract_references(text)
    assert time.perf_counter() - start < 5
    assert len(references) == 4000
    assert {ref.sr for ref in references} == {"312.0", "929.99"}
    assert _fields("Art. 4 XG 17") == ("XG 17", "90.17", "4", None, None, None)
