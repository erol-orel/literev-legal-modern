"""Regression tests for the text and legal-reference parsing of the audit.

Each test pins one finding of the peer audit of the research engine (Lot 1:
considérant headings, German durations, numbered items of an article,
source markers, ATF lists, pinpoints and Italian rates). The decision texts
are trimmed to the layout the audit quotes from the real decisions.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from research_fixtures import FakeStatutes

from lr_contracts.research import StatuteArticle, StatuteParagraph
from lr_research.citations import PINPOINT_RE, find_decision_citations
from lr_research.markers import MarkerReport, normalize_markers
from lr_research.model import Plan, PlannedBasis, PlannedIssue
from lr_research.references import parse_references
from lr_research.statutes import check_subdivision, resolve_statutes
from lr_research.text import (
    durations_by_unit,
    heading_before,
    percent_values,
    pinpoint_found,
)
from lr_research.verifying import (
    Grounds,
    SourceIndex,
    StatuteSource,
    VerificationInput,
    verify_memo,
)

NBSP = "\N{NO-BREAK SPACE}"
INDENT = NBSP * 6

# Considérant headings (C3) ---------------------------------------------------

# Geneva writes a considérant's first part on the line of its number, after
# no-break spaces: « 3.      3.1. À teneur de l'art. 429 al. 1 CPP ».
ACPR_22_2023 = (
    "EN DROIT :\n\n"
    f"1.{INDENT} Le recours est recevable.\n\n"
    f"3.{INDENT} 3.1. À teneur de l'art. 429 al. 1 CPP, le prévenu acquitté "
    "a droit à une indemnité pour la détention injustifiée.\n\n"
    "3.2. En l'espèce, la détention a duré 30 jours.\n\n"
    f"4.{INDENT} Fondé, le recours est admis.\n"
)
AARP_110_2025 = (
    "EN DROIT :\n\n"
    f"5.{INDENT} 5.1. Selon l'art. 431 CPP, le prévenu a droit à une "
    "réparation.\n\n5.2. La détention a été ordonnée.\n\n5.3. Elle a été "
    "levée.\n\n5.4. Une indemnité de CHF 200 par jour est allouée.\n"
)
# The parts of a part: « 2.      2.1.    2.1.1. ».
AARP_328_2015 = (
    "EN DROIT :\n\n"
    f"2.{INDENT} 2.1.{NBSP * 4} 2.1.1. Selon la jurisprudence, le montant "
    "est fixé à 200 fr. par jour.\n\n2.1.2. Le juge en tient compte.\n\n"
    "2.2. En l'espèce, la détention a duré 50 jours.\n"
)
# Consid. 4.6 has no heading of its own, only its parts 4.6.1 and 4.6.2.
ACPR_604_2022 = (
    "EN DROIT :\n\n"
    f"4.{INDENT} 4.1. Le recours est recevable.\n\n"
    f"4.4.{NBSP * 4} 4.4.1. Selon la jurisprudence, le tort moral se "
    "calcule par jour.\n\n4.4.2. En l'espèce.\n\n4.5. Il suit de là.\n\n"
    "4.6.1. La détention a duré 24 jours.\n\n4.6.2. Une indemnité de "
    "5'600 fr. est allouée.\n\n5. Le recours est admis.\n"
)
# Ticino indents its considérant numbers with no-break spaces.
TICINO = (
    "Considerando\n\n"
    f"{NBSP * 4} 2.3.{NBSP} Il ricorrente chiede un'indennità.\n\n"
    f"{NBSP * 4} 2.4.{NBSP} La Corte ritiene adeguata un'indennità di fr. 200 "
    "al giorno.\n\n"
    f"{NBSP * 4} 3.{NBSP} Il ricorso è respinto.\n"
)


@pytest.mark.parametrize(
    ("text", "pinpoint", "needle", "heading"),
    [
        (ACPR_22_2023, "consid. 3.1\N{EN DASH}3.2", "À teneur", "3.1"),
        (AARP_110_2025, "consid. 5.1 et 5.4", "Selon l'art. 431", "5.1"),
        (AARP_328_2015, "consid. 2.1.1 et 2.2", "Selon la", "2.1.1"),
        (ACPR_604_2022, "consid. 4.4", "Selon la", "4.4.1"),
        (TICINO, "consid. 2.4", "La Corte", "2.4"),
    ],
)
def test_a_part_on_its_parents_line_or_indented_is_a_heading(
    text: str, pinpoint: str, needle: str, heading: str
) -> None:
    # 7 of 7 « pinpoint dropped » warnings of the audit were false; the
    # reader pinned the same passages to the parent (« consid. 3 »).
    assert pinpoint_found(pinpoint, text)
    assert heading_before(text, text.index(needle), paragraphs=False) == (
        heading
    )


def test_a_considerant_whose_parts_alone_are_headed_is_found() -> None:
    # ACPR/604/2022: « consid. 4.6 » was dropped; the text heads 4.6.1, 4.6.2.
    assert pinpoint_found("consid. 4.4 et 4.6", ACPR_604_2022)
    assert pinpoint_found("consid. 4.6", ACPR_604_2022)
    assert not pinpoint_found("consid. 4.7", ACPR_604_2022)
    assert not pinpoint_found("consid. 4.6.3", ACPR_604_2022)


def test_a_number_after_another_heading_is_still_no_heading() -> None:
    # Only a part of the heading just before opens the line: « 4. 3.1. »
    # is no heading 3.1, nor is « consid. 3. 3.1 » after an abbreviation.
    assert not pinpoint_found("consid. 3.1", f"\n4.{INDENT} 3.1. Texte.\n")
    assert not pinpoint_found(
        "consid. 3.1", "Voir le consid. 3. 3.1 Le texte.\n"
    )


def test_a_letter_heading_followed_by_a_sub_letter_is_a_heading() -> None:
    # ATF 121 III 156: « consid. 1c » was dropped, read as a lower-case list
    # (« c) aa) Pour clarifier »).
    text = (
        "Erwägungen:\n\n1.- a) Le recours en réforme est recevable.\n\n"
        "b) Le Tribunal fédéral examine librement.\n\n"
        "c) aa) Pour clarifier la question, il faut examiner le contrat.\n\n"
        "bb) Ensuite, la cour cantonale a jugé.\n\n2.- Rejet.\n"
    )
    assert pinpoint_found("consid. 1c", text)
    assert not pinpoint_found("consid. 1d", text)


def test_letter_headings_indented_with_no_break_spaces_are_found() -> None:
    # ARMP.2013.69: « consid. 2a-2b », b) indented with no-break spaces.
    text = (
        f"2.{NBSP * 3} a) Le recourant soutient que la détention était "
        f"injustifiée.\n\n{INDENT} b) La Cour retient une indemnité.\n\n"
        "3. Le recours est rejeté.\n"
    )
    assert pinpoint_found("consid. 2a\N{EN DASH}2b", text)


# German durations (C4) ---------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("während dreier Monate", {"month": {3.0}}),
        ("innert zweier Jahre", {"year": {2.0}}),
        ("innert einer Woche", {"week": {1.0}}),
        ("binnen Monatsfrist", {"month": {1.0}}),
        ("innert Jahresfrist", {"year": {1.0}}),
        ("die Dreimonatsfrist ist eingehalten", {"month": {3.0}}),
        ("die 3-Monatsfrist", {"month": {3.0}}),
        ("auf das Ende einer Woche", {}),
        ("einer der Monate", {}),
    ],
)
def test_german_declined_numbers_and_one_word_time_limits(
    text: str, expected: dict[str, set[float]]
) -> None:
    assert durations_by_unit(text) == expected


ART_209_ZPO = StatuteArticle(
    sr="272",
    act_abbr="ZPO",
    act_title="Schweizerische Zivilprozessordnung",
    lang="de",
    article="209",
    heading="Klagebewilligung",
    text=(
        "3 Nach Eröffnung berechtigt die Klagebewilligung während dreier "
        "Monate zur Einreichung der Klage beim Gericht.\n4 In "
        "Streitigkeiten aus Miete und Pacht von Wohn- und Geschäftsräumen "
        "sowie aus landwirtschaftlicher Pacht beträgt die Klagefrist 30 "
        "Tage."
    ),
    url="",
)


def _memo(**overrides: Any) -> dict[str, Any]:
    memo: dict[str, Any] = {
        "title": "Titel",
        "short_answer": "",
        "facts": {"summary": "", "assumptions": [], "missing_facts": []},
        "issues": [],
        "amounts": {"summary": "", "items": []},
        "arguments": {"for": [], "against": []},
        "procedure": [],
        "court_preparation": {
            "checklist": [],
            "evidence": [],
            "client_questions": [],
            "pleading_outline": [],
        },
        "risks": [],
        "follow_up_questions": [],
        "case_law": [],
    }
    memo.update(overrides)
    return memo


def _verify(memo: dict[str, Any], *articles: StatuteArticle) -> list[str]:
    verify_memo(
        memo,
        VerificationInput(
            language="de",
            index=SourceIndex(
                [],
                [
                    StatuteSource(f"L{n}", article)
                    for n, article in enumerate(articles, start=1)
                ],
            ),
            issue_status={"I1": "retained"},
            grounds=Grounds(
                money=frozenset(), days=frozenset(), question=frozenset()
            ),
            warnings=[],
        ),
    )
    return list(memo["verification"]["warnings"])


@pytest.mark.parametrize(
    ("deadline", "flagged"),
    [("innert drei Monaten", False), ("innert vier Monaten", True)],
)
def test_the_three_months_of_art_209_zpo_are_its_own(
    deadline: str, flagged: bool
) -> None:
    # 6 of 6 « (zu überprüfen) » flags of the audit were false: the text
    # « während dreier Monate » yielded no duration.
    memo = _memo(
        procedure=[
            {
                "step": "Klage beim Gericht",
                "details": "",
                "deadline": f"{deadline} nach Eröffnung der "
                "Klagebewilligung [L1]",
                "citations": ["L1"],
            }
        ]
    )
    warnings = _verify(memo, ART_209_ZPO)
    assert memo["procedure"][0]["deadline"].endswith("(zu überprüfen)") is (
        flagged
    )
    assert any("Frist" in w and "L1" in w for w in warnings) is flagged


# Numbered items of an article (C5) ---------------------------------------------

# The statute index stores the items of art. 128 CO as the list items of its
# unnumbered paragraph, and those of art. 83 let. c LTF in the letter's text.
ART_128_OR = StatuteArticle(
    sr="220",
    act_abbr="OR",
    act_title="Obligationenrecht",
    lang="de",
    article="128",
    heading="Fünf Jahre",
    text=(
        "Mit Ablauf von fünf Jahren verjähren die Forderungen: 1. für Miet-, "
        "Pacht- und Kapitalzinse sowie für andere periodische Leistungen; "
        "2. aus Lieferung von Lebensmitteln, für Beköstigung und für "
        "Wirtsschulden; 3. aus Handwerksarbeit, Kleinverkauf von Waren, "
        "ärztlicher Besorgung, Berufsarbeiten von Anwälten, Rechtsagenten, "
        "Prokuratoren und Notaren sowie aus dem Arbeitsverhältnis von "
        "Arbeitnehmern."
    ),
    url="",
    paragraphs=(
        StatuteParagraph(
            "",
            "Mit Ablauf von fünf Jahren verjähren die Forderungen:",
            (
                (
                    "1",
                    "für Miet-, Pacht- und Kapitalzinse sowie für andere "
                    "periodische Leistungen;",
                ),
                (
                    "2",
                    "aus Lieferung von Lebensmitteln, für Beköstigung und "
                    "für Wirtsschulden;",
                ),
                (
                    "3",
                    "aus Handwerksarbeit, Kleinverkauf von Waren, ärztlicher "
                    "Besorgung, Berufsarbeiten von Anwälten, Rechtsagenten, "
                    "Prokuratoren und Notaren sowie aus dem "
                    "Arbeitsverhältnis von Arbeitnehmern.",
                ),
            ),
        ),
    ),
)
ART_83_BGG = StatuteArticle(
    sr="173.110",
    act_abbr="BGG",
    act_title="Bundesgerichtsgesetz",
    lang="de",
    article="83",
    heading="Ausnahmen",
    text="Die Beschwerde ist unzulässig gegen: …",
    url="",
    paragraphs=(
        StatuteParagraph(
            "",
            "Die Beschwerde ist unzulässig gegen:",
            (
                (
                    "a",
                    "Entscheide über die innere oder äussere Sicherheit des "
                    "Landes;",
                ),
                ("b", "Entscheide über die ordentliche Einbürgerung;"),
                (
                    "c",
                    "Entscheide auf dem Gebiet des Ausländerrechts "
                    "betreffend: 1. die Einreise, 2. Bewilligungen, auf die "
                    "weder das Bundesrecht noch das Völkerrecht einen "
                    "Anspruch einräumt, 3. die vorläufige Aufnahme,",
                ),
            ),
        ),
    ),
)
# Art. 197 Cst.: its numbered points are stored as paragraphs.
ART_197_CST = StatuteArticle(
    sr="101",
    act_abbr="Cst.",
    act_title="Constitution fédérale",
    lang="fr",
    article="197",
    heading="Dispositions transitoires",
    text="1 Adhésion de la Suisse à l'ONU … 2 Disposition transitoire …",
    url="",
    paragraphs=(
        StatuteParagraph("1", "Adhésion de la Suisse à l'ONU"),
        StatuteParagraph("2", "Disposition transitoire"),
    ),
)


def test_a_numbered_item_is_no_paragraph() -> None:
    [wages] = parse_references("Art. 128 Ziff. 3 OR")
    assert (wages.paragraph, wages.letter, wages.item) == ("", "", "3")
    [appeal] = parse_references("Art. 83 lit. c Ziff. 2 BGG")
    assert (appeal.paragraph, appeal.letter, appeal.item) == ("", "c", "2")
    # A treaty's « Ziff. » is a paragraph, and « al. » wins over « ch. ».
    [convention] = parse_references("Art. 5 Ziff. 5 EMRK")
    assert (convention.paragraph, convention.item) == ("5", "")
    [robbery] = parse_references("art. 140 ch. 1 al. 1 CP")
    assert (robbery.paragraph, robbery.item) == ("1", "")


def test_the_unnumbered_paragraphs_of_a_treaty_are_counted() -> None:
    text = "L'autorité ordonne son retour. Elle peut aussi l'ordonner après."
    treaty = StatuteArticle(
        sr="0.211.230.02",
        act_abbr="CLaH80",
        act_title="Convention",
        lang="fr",
        article="12",
        heading="",
        text=text,
        url="",
        paragraphs=(StatuteParagraph("", text, (("a", "le retour"),)),),
    )
    assert check_subdivision(treaty, "2", "") == ("2", "", False)
    assert check_subdivision(treaty, "1", "a") == ("1", "a", False)
    assert check_subdivision(treaty, "1", "c") == ("1", "", True)
    # No more than its sentences, and never in a Swiss act.
    assert check_subdivision(treaty, "3", "") == ("", "", True)
    act = replace(treaty, sr="210", act_abbr="CC")
    assert check_subdivision(act, "2", "") == ("", "", True)


def test_check_subdivision_finds_items() -> None:
    assert check_subdivision(ART_128_OR, "", "", "3") == ("", "", False)
    assert check_subdivision(ART_128_OR, "", "", "4") == ("", "", True)
    assert check_subdivision(ART_83_BGG, "", "c", "2") == ("", "c", False)
    assert check_subdivision(ART_83_BGG, "", "c", "7") == ("", "c", True)
    assert check_subdivision(ART_83_BGG, "", "z", "2") == ("", "", True)
    # Points stored as paragraphs stay the paragraph, as before.
    assert check_subdivision(ART_197_CST, "", "", "2") == ("2", "", False)


def test_the_statutes_stage_keeps_an_item_of_a_letter() -> None:
    # rep36/G5: « Art. 83 lit. c Ziff. 2 BGG » was reduced to « Art. 83 BGG »
    # with a « subdivision not found » warning.
    plan = Plan(
        "de",
        "",
        "",
        [],
        [],
        [
            PlannedIssue(
                "I1",
                "Beschwerde in öffentlich-rechtlichen Angelegenheiten",
                bases=[
                    PlannedBasis("Art. 83 lit. c Ziff. 2 BGG", "Ausnahme.")
                ],
                queries={"de": ["Ausländerrecht Bewilligung Anspruch"]},
            )
        ],
        [],
        [],
    )
    result = resolve_statutes(
        plan,
        FakeStatutes([ART_83_BGG]),
        languages=["de"],
        on_step=lambda done, total: None,
    )
    [entry] = result.entries
    assert (entry.paragraph, entry.letter) == ("", "c")
    assert not any("Unterteilung" in w for w in result.warnings)


def test_a_sentence_citing_an_item_of_a_retrieved_article_stays() -> None:
    # rep36/G2: « Satz entfernt: «Art. 128 Ziff. 3 OR» entspricht keiner
    # gefundenen Quelle », although art. 128 OR was retrieved.
    sentence = (
        "Lohnforderungen verjähren nach fünf Jahren (Art. 128 Ziff. 3 OR) "
        "[L1]."
    )
    memo = _memo(short_answer=sentence)
    warnings = _verify(memo, ART_128_OR)
    assert sentence in memo["short_answer"]
    assert not any("Art. 128" in w for w in warnings)


# Source markers (C8) -----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Il a été libéré (après 267 jours de détention) [S1].",
        "La jurisprudence est constante (dès 2011) [S1].",
    ],
)
def test_a_word_ending_in_s_before_a_number_is_no_marker(text: str) -> None:
    report = MarkerReport()
    assert normalize_markers(text, {"S1"}, lambda *_: True, report) == text
    assert report.dropped == []


# ATF lists and pinpoints (S6, 2-F10) -----------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # 6B_528/2021.
        "(ATF 143 IV 469 consid. 4.1 p. 472; 142 IV 129 consid. 4.5 p. 136; "
        "141 IV 132 consid. 3.4.3)",
        "(BGE 143 IV 469 E. 4.1 S. 472 f.; 142 IV 129 E. 4.5 mit Hinweisen; "
        "141 IV 132 E. 3.4.3)",
        "(DTF 143 IV 469 consid. 4.1 pag. 472 seg.; 142 IV 129 consid. 4.5 "
        "con rinvii; 141 IV 132)",
        "(ATF 143 IV 469 consid. 4 ss; 142 IV 129 et les références citées; "
        "141 IV 132)",
        "ATF 143 IV 469 consid. 4.1 et 142 IV 129 consid. 4.5 et 141 IV 132",
    ],
)
def test_every_atf_of_a_list_with_pages_is_found(text: str) -> None:
    assert [c.key for c in find_decision_citations(text)] == [
        "atf:143:IV:469",
        "atf:142:IV:129",
        "atf:141:IV:132",
    ]


def test_a_page_number_is_no_atf() -> None:
    assert [
        c.key for c in find_decision_citations("ATF 143 IV 469 p. 472 et 2018")
    ] == ["atf:143:IV:469"]


def test_a_pinpoint_range_ends_before_a_docket_or_an_atf() -> None:
    citations = find_decision_citations(
        "arrêt 6B_1/2020 consid. 1.3 et 6B_472/2012 consid. 2"
    )
    assert [(c.key, c.pinpoint) for c in citations] == [
        ("docket:6B:1:2020", "consid. 1.3"),
        ("docket:6B:472:2012", "consid. 2"),
    ]
    [first, _] = find_decision_citations(
        "ATF 143 IV 469 consid. 4.1 et 142 IV 129"
    )
    assert first.pinpoint == "consid. 4.1"
    # A range of considérants is still one pinpoint.
    [atf] = find_decision_citations("ATF 143 IV 339 consid. 3.1 et 3.2a")
    assert atf.pinpoint == "consid. 3.1 et 3.2a"


def test_c_and_n_are_no_pinpoints_inside_a_word() -> None:
    assert PINPOINT_RE.search("inc. 11.2021.101") is None
    assert PINPOINT_RE.search("Fn. 4") is None
    assert PINPOINT_RE.match(" c. 3").group("pin") == "c. 3"


# Italian rates (3-R10) ---------------------------------------------------------


def test_an_italian_elided_rate_is_read() -> None:
    assert percent_values("ridotta all'80%") == {80.0}
    assert percent_values("pari dell'80 % dello stipendio") == {80.0}
    # An apostrophe after a digit still groups thousands.
    assert percent_values("12'5%") == set()
