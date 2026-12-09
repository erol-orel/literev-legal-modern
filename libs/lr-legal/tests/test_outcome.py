"""Tests of the decision outcome on trimmed real decisions.

``fixtures/outcome_cases.json`` holds decisions cut down to the start of
their reasoning and the region of their operative part: federal judgments
(1C, 4A, 5A, 6B in French, German and Italian), the Geneva administrative
chamber (with the court's own result label), the Geneva social insurance
chamber, Zurich, Vaud, Ticino and the ECtHR. The decisions of
``structure_cases.json`` are read too.
"""

from __future__ import annotations

import json

from pathlib import Path
from typing import Any

import pytest

from lr_legal import (
    DecisionOutcome,
    decision_outcome,
    outcome_from_label,
    split_decision,
)

FIXTURES = Path(__file__).parent / "fixtures"
CASES: list[dict[str, Any]] = json.loads(
    (FIXTURES / "outcome_cases.json").read_text(encoding="utf-8")
)
STRUCTURE_CASES: list[dict[str, Any]] = json.loads(
    (FIXTURES / "structure_cases.json").read_text(encoding="utf-8")
)
# What the operative part of each structure fixture says.
STRUCTURE_OUTCOMES: dict[str, str | None] = {
    "bger_fr": "dismissed",  # rejeté dans la mesure où il est recevable
    "bger_de": "dismissed",
    "bger_it": "dismissed",  # nella misura in cui è ammissibile, respinto
    "atf_fr": None,  # a published extract has no operative part
    "bstger_de": "dismissed",
    "vd_tc": "dismissed",  # then the dispositif it confirms, not read
    "ge_tp": None,  # a first-instance judgment: convictions
    "ju_tc": None,
    "ju_tpi": None,
    "ne_tc": "partly_admitted",  # three appeals, all (partly) admitted
    "vs_tc": None,
    "zh_og": None,  # « Es wird festgestellt … wie folgt in Rechtskraft »
    "so_og": None,
    "sz_kg": "admitted",  # In Gutheissung der Berufung
    "be_og": None,
    "zg_og": "admitted",  # In Gutheissung der Beschwerde
    "ti_carp": None,  # one appeal respinto, the others accolti
    "ti_tpc": None,
    "echr_en": None,  # admissible, no violation: no appeal outcome
    "echr_fr": None,  # recevable, irrecevable pour le surplus
    "echr_commission": None,  # « REQUÉTEIRRECEVABLE »: OCR, not read
    "ar_extract": None,
    "echr_toc": None,  # inadmissible through the Government's objection
    "bstger_toc": None,
    "vd_tc_running": "partly_admitted",
    "bstger_running": None,
    "echr_bilingual": None,  # « REOUÉTE »: OCR, not read
    "echr_inline": None,
    "echr_those": None,
}

FR = (
    "Faits : A. Le recourant a contesté la décision de l'autorité. "
    + "Il a formé recours dans le délai. " * 5
    + "\n\nEn droit :\n\n1. Le recours est recevable. "
    + "La décision attaquée est examinée librement par la Cour. " * 12
    + "\n\nPar ces motifs,\nla Cour\n\nprononce :\n\n{ruling}\n\n"
    "Le présent arrêt est communiqué aux parties.\n\n"
    "Au nom de la Cour\n"
)


def _outcome(text: str) -> str | None:
    ruling = decision_outcome(text)
    return ruling.outcome.value if ruling else None


def test_the_structure_fixtures_are_all_listed() -> None:
    assert {case["name"] for case in STRUCTURE_CASES} == set(
        STRUCTURE_OUTCOMES
    )


@pytest.mark.parametrize(
    "case", STRUCTURE_CASES, ids=[case["name"] for case in STRUCTURE_CASES]
)
def test_structure_fixtures(case: dict[str, Any]) -> None:
    assert _outcome(case["text"]) == STRUCTURE_OUTCOMES[case["name"]]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_outcome_fixtures(case: dict[str, Any]) -> None:
    assert _outcome(case["text"]) == case["expected"], case["note"]


@pytest.mark.parametrize(
    "case",
    [case for case in CASES if case.get("label")],
    ids=[case["name"] for case in CASES if case.get("label")],
)
def test_geneva_label_agrees_when_an_outcome_is_read(
    case: dict[str, Any],
) -> None:
    """The court's own result label never contradicts the reading."""
    read = _outcome(case["text"])
    label = outcome_from_label(case["label"])
    assert read is None or (label is not None and read == label.value)


def test_passage_starts_at_the_ruling() -> None:
    case = next(c for c in CASES if c["name"] == "bger_fr_partly_for_the_rest")
    ruling = decision_outcome(case["text"])
    assert ruling is not None
    assert ruling.passage.startswith("Le recours est partiellement admis")
    assert "Pour le surplus, le recours est rejeté" in ruling.passage


def test_the_parts_of_the_caller_are_used() -> None:
    text = FR.format(ruling="1. Le recours est admis.")
    parts = split_decision(text)
    assert parts is not None
    ruling = decision_outcome(text, parts)
    assert ruling is not None
    assert ruling.outcome is DecisionOutcome.ADMITTED


@pytest.mark.parametrize(
    ("ruling", "expected"),
    [
        # Geneva Cour de justice, civil chamber (ACJC): annulled on appeal.
        (
            "A la forme :\n\nDéclare recevable l'appel interjeté le 6 mai "
            "2022 par A______ contre le jugement JTPI/5000/2022 rendu le 4 "
            "avril 2022 par le Tribunal de première instance dans la cause "
            "C/1234/2021-1.\n\nAu fond :\n\nAnnule ce jugement.\n\nStatuant "
            "à nouveau :\n\nCondamne B______ à verser 1'000 fr. à A______.\n\n"
            "Déboute les parties de toutes autres conclusions.",
            "admitted",
        ),
        # ACJC: the judgment upheld.
        (
            "A la forme :\n\nDéclare recevable l'appel interjeté le 6 mai "
            "2022 par A______ contre le jugement JTPI/5000/2022.\n\nAu fond "
            ":\n\nConfirme ce jugement.\n\nDéboute les parties de toutes "
            "autres conclusions.",
            "dismissed",
        ),
        # Geneva criminal appeal chamber (AARP): « Le rejette. »
        (
            "Reçoit l'appel formé par A______ contre le jugement "
            "JTCO/12/2023 rendu le 3 mars 2023 par le Tribunal correctionnel "
            "dans la procédure P/1234/2022.\n\nLe rejette.\n\nCondamne "
            "A______ aux frais de la procédure d'appel.",
            "dismissed",
        ),
        # AARP: « L'admet partiellement. Annule ce jugement … »
        (
            "Reçoit l'appel formé par A______ contre le jugement "
            "JTDP/45/2023 rendu le 3 mars 2023 par le Tribunal de police "
            "dans la procédure P/1234/2022.\n\nL'admet partiellement.\n\n"
            "Annule ce jugement dans la mesure où il condamne A______ pour "
            "injure.\n\nEt statuant à nouveau :\n\nAcquitte A______ "
            "d'injure.",
            "partly_admitted",
        ),
        ("1. Le recours est irrecevable.", "inadmissible"),
        ("1. Le recours est devenu sans objet.", "moot"),
        (
            "1. La demande d'assistance judiciaire est rejetée.\n\n"
            "2. Le recours est admis.",
            "admitted",
        ),
        (
            "1. Le recours de A______ est rejeté.\n\n"
            "2. Le recours de B______ est admis.",
            None,
        ),
        ("1. Les frais sont mis à la charge de l'État.", None),
    ],
    ids=[
        "acjc-annulled",
        "acjc-confirmed",
        "aarp-rejected",
        "aarp-partly",
        "inadmissible",
        "moot",
        "side-request",
        "two-appellants",
        "no-ruling",
    ],
)
def test_geneva_formulas_and_edge_cases(
    ruling: str, expected: str | None
) -> None:
    assert _outcome(FR.format(ruling=ruling)) == expected


def test_no_operative_part_no_outcome() -> None:
    assert decision_outcome("Le recours est rejeté.") is None
    assert decision_outcome("") is None


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("ADMIS", DecisionOutcome.ADMITTED),
        ("PARTIELMNT ADMIS", DecisionOutcome.PARTLY_ADMITTED),
        ("REJETE", DecisionOutcome.DISMISSED),
        ("IRRECEVABLE", DecisionOutcome.INADMISSIBLE),
        ("SANS OBJET", DecisionOutcome.MOOT),
        (" sans  objet ", DecisionOutcome.MOOT),
        ("REFUSE", None),
        ("ACCORDE", None),
        ("RETIRE", None),
        ("", None),
        (None, None),
    ],
)
def test_outcome_from_label(
    label: str | None, expected: DecisionOutcome | None
) -> None:
    assert outcome_from_label(label) is expected
