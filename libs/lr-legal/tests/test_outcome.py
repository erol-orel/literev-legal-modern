"""Tests of the decision outcome on trimmed real decisions.

``fixtures/outcome_cases.json`` holds decisions cut down to the start of
their reasoning and the region of their operative part: federal judgments
(1C, 4A, 5A, 6B in French, German and Italian), the Geneva administrative
chamber (with the court's own result label), the Geneva social insurance
chamber, Zurich, Vaud, Ticino and the ECtHR. The decisions of
``structure_cases.json`` are read too. ``outcome_formulas.json`` holds
operative parts alone (French, German, Italian, English), set in a
decision by ``TEMPLATES`` (federal, Geneva, Zurich, ECtHR): the reviews'
adversarial formulas and the regressions found on a sample of every
source.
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
FORMULAS: list[dict[str, Any]] = json.loads(
    (FIXTURES / "outcome_formulas.json").read_text(encoding="utf-8")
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
    "vs_tc": "dismissed",  # « Les appels … [dispositif quoted] … sont rejetés »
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
DE = (
    "Sachverhalt:\n\nA. Der Beschwerdeführer focht den Entscheid an. "
    + "Er erhob rechtzeitig Beschwerde. " * 5
    + "\n\nErwägungen:\n\n1. Die Beschwerde ist zulässig. "
    + "Das Bundesgericht prüft den Entscheid frei. " * 12
    + "\n\nDemnach erkennt das Bundesgericht:\n\n{ruling}\n\n"
    "Dieses Urteil wird den Parteien mitgeteilt.\n\n"
    "Lausanne, 1. Januar 2024\n"
)
IT = (
    "Fatti:\n\nA. Il ricorrente ha impugnato la decisione. "
    + "Ha interposto ricorso tempestivamente. " * 5
    + "\n\nDiritto:\n\n1. Il ricorso è ammissibile. "
    + "Il Tribunale esamina liberamente la decisione. " * 12
    + "\n\nPer questi motivi, il Tribunale federale pronuncia:\n\n"
    "{ruling}\n\nComunicazione alle parti.\n\n"
    "Losanna, 1° gennaio 2024\n"
)
# Geneva: the formula after « PAR CES MOTIFS » (``body``), lower-case
# rulings, no communication clause.
GE = (
    "EN FAIT\n\nA. A______ a recouru contre la décision. "
    + "Il a formé recours dans le délai. " * 5
    + "\n\nEN DROIT\n\n1. Le recours est recevable. "
    + "La décision attaquée est examinée librement. " * 12
    + "\n\n* * * * *\n\nPAR CES MOTIFS\n{body}\n\n{ruling}\n\n"
    "Siégeant : Madame X, présidente ; Messieurs Y et Z, juges.\n"
)
# Zurich: no formula, the rulings start with « Es wird beschlossen: » or
# « Es wird erkannt: ».
ZH = (
    "Sachverhalt:\n\nA. Die Klägerin erhob Klage. "
    + "Sie verlangte Schadenersatz. " * 5
    + "\n\nErwägungen:\n\n1. Die Berufung ist zulässig. "
    + "Das Obergericht prüft frei. " * 12
    + "\n\n{ruling}\n\nZürich, 1. Januar 2024\n\n"
    "OBERGERICHT DES KANTONS ZÜRICH\n"
)
EN = (
    "THE FACTS\n\n1. The applicant complained. "
    + "He lodged an application. " * 5
    + "\n\nTHE LAW\n\n1. The Court examines the complaint. "
    + "The Court considers the facts. " * 12
    + "\n\nFOR THESE REASONS, THE COURT, UNANIMOUSLY,\n\n{ruling}\n\n"
    "Done in English, and notified in writing on 1 January 2024.\n"
)
TEMPLATES = {"fr": FR, "de": DE, "it": IT, "fr-ge": GE, "de-zh": ZH, "en": EN}


def _outcome(text: str) -> str | None:
    ruling = decision_outcome(text)
    return ruling.outcome.value if ruling and ruling.outcome else None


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


@pytest.mark.parametrize(
    "case", FORMULAS, ids=[case["name"] for case in FORMULAS]
)
def test_outcome_formulas(case: dict[str, Any]) -> None:
    text = TEMPLATES[case["lang"]].format(
        ruling=case["ruling"], body=case.get("body", "")
    )
    assert _outcome(text) == case["expected"], case["note"]


def test_rulings_that_disagree_are_told_from_no_ruling() -> None:
    """Appeals ruled differently: a reading, no outcome (no label either)."""
    ruling = decision_outcome(
        FR.format(
            ruling="au fond :\n\nadmet le recours de A ;\n\n"
            "rejette celui de B ;"
        )
    )
    assert ruling is not None
    assert ruling.outcome is None
    assert "rejette celui de B" in ruling.passage
    assert (
        decision_outcome(
            FR.format(ruling="1. Les frais sont mis à la charge de l'État.")
        )
        is None
    )


def test_an_operative_part_cut_before_its_end_gives_no_outcome() -> None:
    """Past the window read, a later clause may rule on another appeal."""
    ruling = "1. Le recours de A est admis.\n\n" + "".join(
        f"{n}. X{n} est condamné à verser 1'000 fr. à Y{n}.\n\n"
        for n in range(2, 600)
    )
    text = (
        FR.format(ruling=ruling)
        .replace("Le présent arrêt est communiqué aux parties.", "")
        .replace(
            "1. Le recours est recevable. ",
            "1. Le recours est recevable. "
            + "La Cour examine librement. " * 1500,
        )
    )
    read = decision_outcome(text)
    assert read is not None
    assert read.outcome is None
    closed = decision_outcome(
        FR.format(ruling="1. Le recours de A est admis.")
    )
    assert closed is not None
    assert closed.outcome is DecisionOutcome.ADMITTED


def test_the_passage_stops_at_the_ruling() -> None:
    """« … limitatamente al punto 3. Comunicazione alle parti. »: not past."""
    ruling = decision_outcome(
        IT.format(ruling="1. Il ricorso è accolto limitatamente al punto 3.")
    )
    assert ruling is not None
    assert ruling.outcome is DecisionOutcome.PARTLY_ADMITTED
    assert ruling.passage == "Il ricorso è accolto limitatamente al punto 3."


def test_a_bare_ruling_comes_with_the_clause_naming_the_appeal() -> None:
    ruling = decision_outcome(
        FR.format(
            ruling="Reçoit l'appel formé par A contre le jugement JTCO/12/2023."
            "\n\nLe rejette."
        )
    )
    assert ruling is not None
    assert ruling.outcome is DecisionOutcome.DISMISSED
    assert ruling.passage.startswith("Reçoit l'appel formé par A")
    assert ruling.passage.endswith("Le rejette.")


@pytest.mark.parametrize(
    ("ruling", "passage"),
    [
        (
            "1. Le recours est admis.\n\n2. La décision est réformée en ce "
            "sens que la requête de mainlevée est rejetée.",
            "Le recours est admis. La décision est réformée en ce sens que "
            "la requête de mainlevée est rejetée.",
        ),
        (
            "I. L'appel est partiellement admis.\n\nII. Le jugement est "
            "modifié comme il suit à son chiffre I : « I. condamne A à "
            "une peine pécuniaire »",
            "L'appel est partiellement admis. Le jugement est modifié comme "
            "il suit à son chiffre I …",
        ),
    ],
)
def test_the_passage_ends_the_sentence_of_a_restatement(
    ruling: str, passage: str
) -> None:
    """The sentence restating a dispositif is shown to its colon, then « … »."""
    read = decision_outcome(FR.format(ruling=ruling))
    assert read is not None
    assert read.passage == passage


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
