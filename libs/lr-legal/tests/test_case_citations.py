from __future__ import annotations

import pytest

from lr_legal import (
    build_citation_edges,
    docket_phrase,
    extract_citations,
    find_citation_spans,
    format_citation,
    search_phrase,
)


def _keys(text: str) -> list[str]:
    return [c.key for c in extract_citations(text)]


def test_extracts_atf_french() -> None:
    [citation] = extract_citations("Cf. ATF 145 III 72 consid. 3.2.")
    assert citation.kind == "ATF"
    assert citation.key == "ATF_145_III_72"
    assert format_citation(citation) == "ATF 145 III 72"


def test_atf_bge_dtf_normalise_to_the_same_key() -> None:
    # All three language collections denote the same series.
    assert _keys("BGE 145 III 72") == ["ATF_145_III_72"]
    assert _keys("DTF 145 III 72") == ["ATF_145_III_72"]


def test_extracts_federal_docket_numbers() -> None:
    assert _keys("arrêt 4A_123/2020 du Tribunal fédéral") == ["TF_4A_123/2020"]
    assert _keys("Urteil 6B_1234/2019") == ["TF_6B_1234/2019"]
    assert _keys("2C_44/2021") == ["TF_2C_44/2021"]


def test_deduplicates_and_preserves_order() -> None:
    text = (
        "ATF 130 III 28 ... puis 4A_5/2018 ... et de nouveau ATF 130 III 28."
    )
    assert _keys(text) == ["ATF_130_III_28", "TF_4A_5/2018"]


def test_ignores_malformed_references() -> None:
    # Not a Roman part, missing page, or not a docket shape.
    assert extract_citations("ATF 145 Z 72") == []
    assert extract_citations("art. 271 CO") == []
    assert extract_citations("no citation here at all") == []


def test_roman_part_with_suffix() -> None:
    assert _keys("ATF 120 Ia 31") == ["ATF_120_Ia_31"]


def test_build_citation_edges_drops_self_and_shapes_rows() -> None:
    records = [
        # Cites ATF 145 III 72, and cites itself (ATF 130 III 28) — the
        # self-edge must be dropped.
        ("ATF_130_III_28", "renvoie à ATF 145 III 72 et à ATF 130 III 28"),
        ("some_ata_key", "voir arrêt 4A_123/2020"),
    ]
    edges = build_citation_edges(records)
    assert {
        "source": "ATF_130_III_28",
        "target": "ATF_145_III_72",
        "kind": "ATF",
    } in edges
    assert {
        "source": "some_ata_key",
        "target": "TF_4A_123/2020",
        "kind": "TF",
    } in edges
    # The self-citation ATF_130_III_28 -> ATF_130_III_28 is dropped.
    assert all(not (e["source"] == e["target"]) for e in edges)
    assert len(edges) == 2


def _spans(text: str) -> list[tuple[str, str]]:
    return [
        (text[span.start : span.end], span.citation.key)
        for span in find_citation_spans(text)
    ]


def test_spans_cover_every_occurrence_in_order() -> None:
    text = "Voir ATF 143 IV 339 et 6B_478/2016; à nouveau ATF 143 IV 339."
    assert _spans(text) == [
        ("ATF 143 IV 339", "ATF_143_IV_339"),
        ("6B_478/2016", "TF_6B_478/2016"),
        ("ATF 143 IV 339", "ATF_143_IV_339"),
    ]


def test_spans_follow_a_list_of_leading_decisions() -> None:
    # Real citing passages (bundesgericht, bundesstrafgericht, ju_tpi).
    text = (
        "(ATF 146 IV 231 consid. 2.3.1; 143 IV 339 consid. 3.1; arrêt "
        "6B_104/2024 du 5 février 2025 consid. 5.1). (BGE 143 IV 339 E. 3.1; "
        "117 IV 124 E. 4e; Urteil 6B_660/2016). (ATF 143 IV 339, consid. "
        "3.1 ; 141 III 97, consid. 11.2 ; 130 III 699)"
    )
    assert [key for _, key in _spans(text)] == [
        "ATF_146_IV_231",
        "ATF_143_IV_339",
        "TF_6B_104/2024",
        "ATF_143_IV_339",
        "ATF_117_IV_124",
        "TF_6B_660/2016",
        "ATF_143_IV_339",
        "ATF_141_III_97",
        "ATF_130_III_699",
    ]
    assert ("143 IV 339", "ATF_143_IV_339") in _spans(text)


def test_spans_skip_page_pinpoints_and_stop_at_other_numbers() -> None:
    text = "BGE 142 IV 237 S. 242; 145 IV 94. Art. 429 StPO; 10 IV 5 Fr."
    assert _spans(text) == [
        ("BGE 142 IV 237", "ATF_142_IV_237"),
        ("145 IV 94", "ATF_145_IV_94"),
    ]
    # A list needs a separator: an amount after a citation is not one.
    assert _spans("ATF 145 IV 94 1000 V 3") == [
        ("ATF 145 IV 94", "ATF_145_IV_94")
    ]


def test_spans_follow_a_list_after_double_pinpoints() -> None:
    text = "(ATF 136 IV 55 consid. 1 p. 206; 137 IV 352 consid. 2.6.4 p. 361)"
    assert [key for _, key in _spans(text)] == [
        "ATF_136_IV_55",
        "ATF_137_IV_352",
    ]


def test_a_one_figure_volume_is_not_a_list_item() -> None:
    # Paragraph and page numbers ("; 2 III 5") are not leading decisions.
    assert _spans("ATF 143 IV 339; 2 III 5.") == [
        ("ATF 143 IV 339", "ATF_143_IV_339")
    ]


def test_dotted_and_joined_dockets() -> None:
    assert _spans("arrêt 6S.317/2006 du 21 décembre 2006") == [
        ("6S.317/2006", "TF_6S.317/2006")
    ]
    assert [key for _, key in _spans("(1B_516/2020/1B_520/2020)")] == [
        "TF_1B_516/2020",
        "TF_1B_520/2020",
    ]
    # Not a docket: part of a cantonal case number.
    assert _spans("ARMP.6S.317/2006") == []


def test_search_phrase() -> None:
    [atf, docket] = extract_citations("BGE 143 IV 339 et 6B_478/2016")
    assert search_phrase(atf) == "143 IV 339"
    assert search_phrase(docket) == "6B_478/2016"


@pytest.mark.parametrize(
    ("reference", "expected"),
    [
        ("ARMP.2023.167", "ARMP.2023.167"),
        ("SB170195", "SB170195"),
        ("CREP 30 septembre  2021/924", "CREP 30 septembre 2021/924"),
        ("501 2017 35", "501 2017 35"),
        ("2020/12", None),
        ("12345", None),
        ("ABCDEF", None),
        (
            "X c. Suisse, n° 12345/19, 12 janvier 2021, et autres requérants",
            None,
        ),
        ("", None),
    ],
)
def test_docket_phrase(reference: str, expected: str | None) -> None:
    assert docket_phrase(reference) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "ATF 145 III 72 consid. 2.1 et 143 III 10 consid. 3",
            ["ATF_145_III_72", "ATF_143_III_10"],
        ),
        (
            "BGE 145 III 72 E. 2.1 und 143 III 10 E. 3",
            ["ATF_145_III_72", "ATF_143_III_10"],
        ),
        (
            "DTF 140 III 86 consid. 2 e 139 III 120",
            ["ATF_140_III_86", "ATF_139_III_120"],
        ),
        ("ATF 145 III 72 et 143 III 10", ["ATF_145_III_72", "ATF_143_III_10"]),
        # A pinpoint joined by "et" stays a pinpoint.
        (
            "ATF 145 III 72 consid. 2 et 3; 143 III 10",
            [
                "ATF_145_III_72",
                "ATF_143_III_10",
            ],
        ),
        ("ATF 145 III 72 consid. 2 et 3 p. 75", ["ATF_145_III_72"]),
    ],
)
def test_leading_decisions_joined_by_and(
    text: str, expected: list[str]
) -> None:
    spans = find_citation_spans(text)
    assert [span.citation.key for span in spans] == expected
    assert text[spans[-1].start : spans[-1].end].endswith(
        expected[-1].split("_", 2)[2].replace("_", " ")
    )
