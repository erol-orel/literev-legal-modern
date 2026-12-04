"""Tests for ``split_decision`` on trimmed real decisions.

``fixtures/structure_cases.json`` holds decisions cut down to the regions
around their part boundaries (federal, cantonal and ECtHR; French, German,
Italian and English), each with the expected start of every part and the
text that follows the operative part. The full decisions split the same way.
"""

from __future__ import annotations

import json
import time

from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from lr_legal import DecisionParts, split_decision

_FR = "Le prévenu conteste avoir agi intentionnellement dans cette affaire. "

CASES: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent / "fixtures" / "structure_cases.json").read_text(
        encoding="utf-8"
    )
)
PARTS = ("facts", "reasoning", "operative")


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_split_decision_finds_the_headed_parts(case: dict[str, Any]) -> None:
    text = case["text"]
    expected = case["expected"]
    parts = split_decision(text)
    if expected is None:
        assert parts is None
        return
    assert parts is not None
    for name in PARTS:
        span = getattr(parts, name)
        if expected[name] is None:
            assert span is None, name
        else:
            assert span is not None, name
            assert text[span[0] :].startswith(expected[name]), name
    if parts.operative is not None:
        assert text[parts.operative[1] :].startswith(
            expected["after_operative"]
        )


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_split_decision_spans_are_ordered(case: dict[str, Any]) -> None:
    text = case["text"]
    parts = split_decision(text)
    if parts is None:
        return
    spans = [
        span
        for span in (parts.facts, parts.reasoning, parts.operative)
        if span
    ]
    for start, end in spans:
        assert 0 <= start < end <= len(text)
    for (_, end), (start, _) in pairwise(spans):
        assert end <= start
    if parts.facts and parts.reasoning:
        assert parts.facts[1] == parts.reasoning[0]
    if parts.reasoning and parts.operative:
        assert parts.reasoning[1] == parts.operative[0]


def test_split_decision_without_text() -> None:
    assert split_decision("") is None
    assert split_decision("Le recours est rejeté.\n") is None


def test_running_text_is_not_a_heading() -> None:
    text = (
        "Le prévenu conteste les faits.\n\n"
        + "Il se trouvait à cet\nendroit\nce soir-là. " * 30
        + "\n\nPour ces motifs, le recours doit être rejeté.\n"
    )
    assert split_decision(text) is None


def test_as_dict_lists_only_found_parts() -> None:
    parts = DecisionParts(reasoning=(10, 50), operative=(50, 80))
    assert parts.as_dict() == {"reasoning": [10, 50], "operative": [50, 80]}
    assert DecisionParts().as_dict() == {}


def _starts(text: str, parts: DecisionParts | None) -> dict[str, str]:
    assert parts is not None
    return {
        name: text[span[0] : span[0] + 25]
        for name, span in parts.as_dict().items()
    }


def test_quoted_dispositif_of_the_lower_court_is_not_the_operative_part() -> (
    None
):
    text = (
        "ARRÊT\n\nEN FAIT\n\n"
        + _FR * 30
        + "\n\nEN DROIT\n\n1. "
        + _FR * 60
        + "\n\nLe premier juge a statué comme suit :\n\nPar ces motifs,\n"
        "le Tribunal de police :\n\n1. Condamne X à 30 jours-amende.\n\n2. "
        + _FR
        * 40
        + "\n\nPAR CES MOTIFS,\nLA CHAMBRE PÉNALE D'APPEL\n\n"
        "1. Rejette l'appel.\n\nLa Greffière\n\nA. B.\n"
    )
    assert _starts(text, split_decision(text))["operative"] == (
        "PAR CES MOTIFS,\nLA CHAMBR"
    )


def test_italian_pqm_opens_the_operative_part() -> None:
    text = (
        "SENTENZA\n\nIn fatto\n\n"
        + "Il ricorrente contesta i fatti accertati dal primo giudice. " * 20
        + "\n\nIn diritto\n\n1. "
        + "Il ricorso è infondato per i motivi esposti. " * 40
        + "\n\nP.Q.M.\n\nla Corte respinge il ricorso.\n\nIl Presidente\n"
    )
    parts = split_decision(text)
    assert _starts(text, parts)["operative"] == "P.Q.M.\n\nla Corte respinge"
    assert parts is not None and parts.operative is not None
    assert text[parts.operative[1] :].startswith("Il Presidente")


@pytest.mark.parametrize(
    "sentence",
    [
        "Par ces motifs, le grief doit être rejeté.",
        "Pour ces motifs, on ne saurait, comme souhaité par l'appelant,",
        "Pour ces motifs, la Cour évalue à 180 le nombre raisonnable d'heures",
    ],
)
def test_reasons_clause_in_running_text_is_no_heading(sentence: str) -> None:
    text = (
        "EN FAIT\n\n"
        + _FR * 30
        + "\n\nEN DROIT\n\n"
        + _FR * 60
        + f"\n\n{sentence}\n"
        + _FR * 40
        + "\n\nPar ces motifs, la Cour prononce :\n\nRejette le recours.\n\n"
        "Lausanne, le 3 mars 2020\n"
    )
    parts = split_decision(text)
    assert _starts(text, parts)["operative"] == "Par ces motifs, la Cour p"
    assert parts is not None and parts.operative is not None
    assert text[parts.operative[1] :].startswith("Lausanne, le 3 mars 2020")


def test_separate_opinion_ends_the_judgment() -> None:
    text = (
        "PROCEDURE\n\n"
        + "The applicant complained. " * 80
        + "\n\nTHE LAW\n\n"
        + "The Court considers the complaint. " * 100
        + "\n\nFOR THESE REASONS, THE COURT, UNANIMOUSLY,\n\n"
        "1. Holds that there has been a violation of Article 6.\n\n"
        "Done in English, and notified in writing.\n\n"
        "DISSENTING OPINION OF JUDGE X\n\n"
        + "I disagree with the majority. " * 400
        + "\n\nFor these reasons, I voted against.\n\n"
        + "More reasons. " * 20
    )
    parts = split_decision(text)
    assert _starts(text, parts)["operative"] == "FOR THESE REASONS, THE CO"
    assert parts is not None and parts.reasoning is not None
    assert parts.reasoning[1] < text.index("DISSENTING OPINION")


def test_untitled_outline_is_skipped() -> None:
    headings = [
        "PROCÉDURE",
        "EN FAIT",
        "I. LES CIRCONSTANCES DE L'ESPÈCE",
        "A. Le requérant",
        "B. Les propos en cause",
        "C. La procédure pénale",
        "II. LE DROIT INTERNE PERTINENT",
        "EN DROIT",
        "I. SUR L'OBJET DU LITIGE",
        "II. SUR L'APPLICATION DE L'ARTICLE 10",
    ]
    outline = "\n\n".join(headings)
    body = "\n\n".join(
        f"{heading}\n\n" + "La Cour rappelle les principes applicables. " * 60
        for heading in headings
    )
    text = (
        f"ARRÊT\n\n{outline}\n\n{body}\n\n"
        "PAR CES MOTIFS, LA COUR, À L'UNANIMITÉ,\n\n"
        "Dit qu'il y a eu violation de l'article 10.\n\n"
        "Fait en français, puis communiqué par écrit.\n"
    )
    starts = _starts(text, split_decision(text))
    first_facts = text.index("PROCÉDURE", len(outline))
    first_law = text.index("EN DROIT", len(outline))
    parts = split_decision(text)
    assert parts is not None and parts.facts and parts.reasoning
    assert parts.facts[0] == first_facts
    assert parts.reasoning[0] == first_law
    assert starts["operative"] == "PAR CES MOTIFS, LA COUR, "


@pytest.mark.parametrize(
    "heading",
    ["Par ces motifs", "PAR CES MOTIFS, LA COUR", "Faits", "En droit", "1. "],
)
@pytest.mark.parametrize("blank", [" ", "\t", "\xa0", "\n"])
def test_long_blank_runs_split_quickly(heading: str, blank: str) -> None:
    text = "EN FAIT\n\n" + _FR * 10 + "\n\n" + heading + blank * 100_000 + "x"
    start = time.perf_counter()
    split_decision(text)
    assert time.perf_counter() - start < 1.0
