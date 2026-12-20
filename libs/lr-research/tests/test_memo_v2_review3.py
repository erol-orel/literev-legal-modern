"""The memo v2 rules the third review found too broad or too narrow.

Each test names the defect it guards against (docs/legal-research.md,
"Memo v2 fields"): case law said from memory, the figures the calculation
protects, the durations a statute sets for the client, the costs of a
proceeding. Fixtures are trimmed and anonymised: no test calls a model.
"""

from __future__ import annotations

import copy

from typing import Any

import pytest

from research_fixtures import ART_429, ATF_TEXT, GE_TEXT, without_families

from lr_research.content_rules import (
    CalculationSources,
    check_calculation,
    service_years,
)
from lr_research.model import Plan, PlannedBasis, PlannedIssue
from lr_research.procedure import add_procedural_bases
from lr_research.reading import amount_kind
from lr_research.text import durations_by_unit, find_money, pinpoint_found
from lr_research.verifying import (
    DecisionSource,
    Grounds,
    SourceIndex,
    StatuteSource,
    VerificationInput,
    _Log,
    calculation_sources,
    remove_case_law_sentences,
    verify_memo,
)

G1_QUESTION = (
    "Éventuelle indemnisation d'une personne qui a fait 4,5 mois de "
    "détention préventive à Genève : sur quelles bases, pour quels montants ?"
)
G2_QUESTION = (
    "Unser Mandant (Lagerist, 8 Dienstjahre, Monatslohn CHF 5'600) wurde am "
    "3. März fristlos entlassen, weil er am 12. Februar Arbeitszeiten falsch "
    "erfasst haben soll. Welche Ansprüche hat er?"
)
ART_335C_DE = (
    "1 Das Arbeitsverhältnis kann im ersten Dienstjahr beidseitig mit einer "
    "Kündigungsfrist von einem Monat, im zweiten bis und mit dem neunten "
    "Dienstjahr mit einer Frist von zwei Monaten und nachher mit einer Frist "
    "von drei Monaten je auf das Ende eines Monats gekündigt werden."
)
ART_335C_FR = (
    "1 Le contrat peut être résilié pour la fin d'un mois moyennant un délai "
    "de congé d'un mois pendant la première année de service, de deux mois "
    "de la deuxième à la neuvième année de service, de trois mois "
    "ultérieurement."
)
ART_335C_IT = (
    "1 Il rapporto di lavoro può essere disdetto per la fine di un mese con "
    "un termine di disdetta di un mese nel primo anno di servizio, di due "
    "mesi dal secondo al nono anno di servizio compreso e di tre mesi in "
    "seguito."
)
ART_336C_FR = (
    "c. pendant une incapacité de travail totale ou partielle résultant "
    "d'une maladie ou d'un accident non imputables à la faute du "
    "travailleur, et cela, durant 30 jours au cours de la première année de "
    "service, durant 90 jours de la deuxième à la cinquième année de service "
    "et durant 180 jours à partir de la sixième année de service;"
)
ART_337C_DE = (
    "3 Der Richter kann den Arbeitgeber verpflichten, dem Arbeitnehmer eine "
    "Entschädigung zu bezahlen, die er nach freiem Ermessen unter Würdigung "
    "aller Umstände festlegt; diese Entschädigung darf jedoch den Lohn des "
    "Arbeitnehmers für sechs Monate nicht übersteigen."
)
ART_243_CPC = (
    "1 La procédure simplifiée s'applique aux affaires patrimoniales dont la "
    "valeur litigieuse ne dépasse pas 30 000 francs."
)
RATE = "200 fr. par jour de détention"
CEILING_DE = "Entschädigung, höchstens sechs Monatslöhne"


def _no(key: str, **values: object) -> None:
    return None


def _component(
    quantity: float,
    rate: float,
    *,
    unit: str = "day",
    high: float | None = None,
    rate_ids: list[str] | None = None,
    ids: list[str] | None = None,
    stated: tuple[float, float] | None = None,
) -> dict[str, Any]:
    low_figure, high_figure = stated or (None, None)
    return {
        "label": "",
        "basis": "",
        "quantity": quantity,
        "quantity_high": high,
        "unit": unit,
        "rate": {
            "amount": rate,
            "currency": "CHF",
            "unit": "per_month" if unit == "month" else "per_day",
            "citations": rate_ids or [],
        },
        "low_rate": None,
        "low": low_figure,
        "high": high_figure,
        "citations": ids or [],
    }


def _calc_memo(
    components: list[dict[str, Any]],
    short_answer: str = "",
    total: tuple[float, float] | None = None,
) -> dict[str, Any]:
    low, high = total or (None, None)
    return {
        "short_answer": short_answer,
        "amounts": {
            "calculation": {
                "text": "",
                "components": components,
                "low": low,
                "high": high,
                "currency": "CHF",
                "interest": "",
                "citations": [],
            }
        },
    }


def _g1_check(
    short_answer: str,
    *,
    total: float = 30000,
    quantity: float = 137,
    rate_text: str = RATE,
    sources: dict[str, list[str]] | None = None,
    amounts: dict[str, frozenset[float]] | None = None,
    question: str = G1_QUESTION,
) -> tuple[dict[str, Any], list[str]]:
    """A G1 calculation (137 days at CHF 200 [S3]: CHF 27'400) whose model
    wrote ``total``, checked; the memo and the warnings."""
    memo = _calc_memo(
        [
            _component(
                quantity,
                200,
                rate_ids=["S3"],
                ids=["S3"],
                stated=(total, total),
            )
        ],
        short_answer,
        (total, total),
    )
    memo["amounts"]["calculation"]["citations"] = ["S3"]
    warnings: list[str] = []
    check_calculation(
        memo,
        CalculationSources(
            {"S3": [rate_text], **(sources or {})}, question, amounts or {}
        ),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    return memo, warnings


# N1: case law said from memory -------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        # A statute's rule, with its article and marker.
        "Le juge fixe librement le montant de l'indemnité (art. 337c al. 3 "
        "CO) [L2].",
        "Der Richter setzt die Entschädigung nach freiem Ermessen fest "
        "(Art. 337c Abs. 3 OR) [L2].",
        "Il giudice fissa liberamente l'indennità (art. 337c cpv. 3 CO) [L2].",
        "Das Gericht spricht eine Entschädigung von höchstens sechs "
        "Monatslöhnen zu (Art. 337c Abs. 3 OR) [L2].",
        "La Cour accorde à la partie lésée une satisfaction équitable, sous "
        "forme d'indemnité (art. 41 CEDH) [L5].",
        "Der Richter kürzt die Genugtuung bei Selbstverschulden (Art. 44 OR) "
        "[L3].",
        "Le tribunal fixe les dépens selon le tarif cantonal (art. 96 CPC) "
        "[L4].",
        "L'autorité de recours, soit la Chambre pénale de recours, fixe "
        "l'indemnité du défenseur d'office (art. 135 CPP) [L4].",
        "En cas d'acquittement, le tribunal alloue une indemnité (art. 429 "
        "al. 1 CPP) [L4].",
        "Le juge est tenu d'allouer une indemnité au prévenu acquitté "
        "(art. 429 CPP) [L4].",
        "Der Richter hat die Entschädigung von Amtes wegen festzusetzen "
        "(Art. 429 Abs. 2 StPO) [L4].",
        # Mutant M13: a court of case law that may do something states the
        # statute's power.
        "Le Tribunal fédéral peut allouer une indemnité (art. 68 LTF) [L4].",
        "Les tribunaux peuvent réduire l'indemnité (art. 430 CPP) [L4].",
        # The client's own case: a fact.
        "Le Tribunal de police vous a alloué CHF 5'000 pour 137 jours de "
        "détention.",
        "Das Arbeitsgericht hat Ihrem Mandanten CHF 11'200 zugesprochen.",
        "Il Pretore ha riconosciuto al cliente un'indennità di fr. 8'000.",
        "Le Tribunal des prud'hommes a retenu un salaire mensuel de CHF 5'600 "
        "dans son jugement du 3 mai 2024.",
        # Mutant N1a: the client's case told in the present.
        "Das Arbeitsgericht spricht Ihrem Mandanten CHF 11'200 zu.",
        "Le Tribunal de police vous alloue CHF 5'000 pour 137 jours de "
        "détention.",
        "Il Pretore riconosce al cliente fr. 8'000.",
    ],
)
def test_a_statute_rule_or_the_clients_case_is_no_holding(
    sentence: str,
) -> None:
    # Review 3 (N1): 16 of 21 such sentences were removed as case law.
    assert (
        remove_case_law_sentences(sentence, _Log("fr"), statute_backed=True)
        == sentence
    )


@pytest.mark.parametrize(
    "sentence",
    [
        "Die Gerichte gewähren in der Regel CHF 200 pro Tag (Art. 429 StPO) "
        "[L4].",
        "I tribunali riconoscono di regola fr. 200 al giorno (art. 429 CPP) "
        "[L4].",
        "Les juridictions allouent généralement CHF 200 par jour (art. 429 "
        "CPP) [L4].",
        "Die kantonalen Instanzen sprechen regelmässig Fr. 200.\N{EN DASH} pro "
        "Tag zu "
        "(Art. 429 StPO) [L4].",
        "Le juge peut allouer 200 fr. par jour, comme le fait régulièrement le "
        "Tribunal fédéral (art. 429 CPP) [L4].",
        "Le Tribunal fédéral peut réduire l'indemnité de moitié, ce qu'il "
        "fait régulièrement (art. 430 CPP) [L4].",
    ],
)
def test_a_courts_practice_goes_without_a_decision(sentence: str) -> None:
    # Review 3 (N1): these practice statements were kept.
    assert (
        remove_case_law_sentences(
            sentence, _Log("fr"), statute_backed=True
        ).strip()
        == ""
    )


def test_a_court_in_a_condition_holds_nothing() -> None:
    # Mutant M14: the condition check of court_holds was not tested.
    sentence = (
        "Si le tribunal alloue moins de CHF 200 par jour, un recours est "
        "ouvert (art. 398 CPP)."
    )
    assert remove_case_law_sentences(sentence, _Log("fr")) == sentence


def _verify_issue(analysis: str) -> dict[str, Any]:
    issue = {
        "id": "I1",
        "question": "Q",
        "analysis": analysis,
        "conclusion": "",
        "confidence": "medium",
        "citations": ["L1"],
    }
    memo = _memo(issues=[issue], case_law=[])
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            index=SourceIndex([], [StatuteSource("L1", ART_429)]),
            issue_status={"I1": "none"},
            grounds=Grounds(
                money=frozenset({200.0}),
                days=frozenset(),
                question=frozenset(),
            ),
            warnings=[],
        ),
    )
    return issue


def test_a_statute_rule_keeps_the_issues_confidence() -> None:
    # Review 3 (N1): a removed statute sentence dragged the issue to low.
    rule = (
        "Le juge est tenu d'allouer une indemnité au prévenu acquitté "
        "(art. 429 al. 1 let. c CPP) [L1]."
    )
    issue = _verify_issue(rule)
    assert rule in issue["analysis"]
    assert issue["confidence"] == "medium"
    practice = _verify_issue(
        "Les juridictions allouent généralement CHF 200 par jour (art. 429 "
        "CPP) [L1]."
    )
    assert "juridictions" not in practice["analysis"]
    assert practice["confidence"] == "low"


# N2: the figures the calculation protects ----------------------------------------


@pytest.mark.parametrize(
    ("sources", "amounts"),
    [
        # A sum another decision awarded, a statute's threshold, another
        # decision's text: none is cited by the sentence.
        ({}, {"S9": frozenset({30000.0})}),
        ({"L9": [ART_243_CPC]}, {}),
        ({"S4": ["CHF 30000 — tort moral pour 150 jours"]}, {}),
    ],
)
def test_a_sum_elsewhere_does_not_protect_a_wrong_total(
    sources: dict[str, list[str]],
    amounts: dict[str, frozenset[float]],
) -> None:
    # Review 3 (N2): any sum of any full text or statute kept 30'000.
    memo, warnings = _g1_check(
        "Le tort moral serait de CHF 30'000 [S3].",
        sources=sources,
        amounts=amounts,
    )
    assert memo["short_answer"] == "Le tort moral serait de CHF 27'400 [S3]."
    assert "warn.calculation_figure_kept" not in warnings


def test_a_statute_sum_protects_only_where_the_statute_is_cited() -> None:
    memo, warnings = _g1_check(
        "La procédure simplifiée vaut jusqu'à CHF 30'000 [L9].",
        sources={"L9": [ART_243_CPC]},
    )
    assert "30'000" in memo["short_answer"]
    assert "warn.calculation_figure_kept" in warnings


def test_a_decisions_own_sum_protects_where_the_sentence_speaks_of_it() -> (
    None
):
    # Mutant M25: the sums the reading found protect a figure of a sentence
    # speaking of the decision (here S3, which the calculation rests on):
    # pointing at it, or giving the sum for another duration.
    for sentence in (
        "Dans cet arrêt, CHF 30'000 étaient en jeu [S3].",
        "Le comparable retient CHF 30'000 pour 150 jours [S3].",
    ):
        memo, warnings = _g1_check(
            sentence, amounts={"S3": frozenset({30000.0})}
        )
        assert memo["short_answer"] == sentence
        assert "warn.calculation_figure_kept" in warnings


def test_a_decisions_sum_does_not_protect_the_clients_estimate() -> None:
    # Review 4 (C4): its marker alone does not make the sentence speak of
    # the decision; nor does a sum for the client's own 137 days.
    for sentence, expected in (
        (
            "L'indemnité serait de CHF 30'000 [S3].",
            "L'indemnité serait de CHF 27'400 [S3].",
        ),
        (
            "Pour 137 jours, l'indemnité est de CHF 30'000 [S3].",
            "Pour 137 jours, l'indemnité est de CHF 27'400 [S3].",
        ),
        (
            "L'indemnité est de CHF 30'000 pour 137 jours [S3].",
            "L'indemnité est de CHF 27'400 pour 137 jours [S3].",
        ),
    ):
        memo, _ = _g1_check(sentence, amounts={"S3": frozenset({30000.0})})
        assert memo["short_answer"] == expected


def test_a_figure_of_the_question_stays_and_is_reported() -> None:
    # Mutant M4b: the client's own figure (her salary) is never rewritten.
    memo, warnings = _g1_check(
        "Le tort moral serait de CHF 6'500 [S3].",
        total=6500,
        question=G1_QUESTION + " Elle gagnait 6'500 fr. par mois.",
    )
    assert memo["short_answer"] == "Le tort moral serait de CHF 6'500 [S3]."
    assert "warn.calculation_figure_kept" in warnings


def test_an_item_citing_another_decision_too_is_corrected() -> None:
    # Review 3 (N2): a scenario citing S3 and S4 kept the wrong total.
    memo = _calc_memo(
        [
            _component(
                137, 200, rate_ids=["S3"], ids=["S3"], stated=(30000, 30000)
            )
        ],
        total=(30000, 30000),
    )
    scenario = {"amount_range": "CHF 30'000", "citations": ["S3", "S4"]}
    memo["assessment"] = {"scenarios": [scenario]}
    check_calculation(
        memo, CalculationSources({"S3": [RATE]}, G1_QUESTION), _no, "fr"
    )
    assert scenario["amount_range"] == "CHF 27'400"


def test_an_item_citing_a_statute_protects_only_with_its_marker() -> None:
    # Mutant N2c: a scenario citing a statute that writes 30 000 francs,
    # without its marker in the sentence, kept the wrong total.
    memo = _calc_memo(
        [
            _component(
                137, 200, rate_ids=["S3"], ids=["S3"], stated=(30000, 30000)
            )
        ],
        total=(30000, 30000),
    )
    scenario = {"amount_range": "CHF 30'000", "citations": ["L9", "S3"]}
    memo["assessment"] = {"scenarios": [scenario]}
    check_calculation(
        memo,
        CalculationSources({"S3": [RATE], "L9": [ART_243_CPC]}, G1_QUESTION),
        _no,
        "fr",
    )
    assert scenario["amount_range"] == "CHF 27'400"


@pytest.mark.parametrize(
    "text",
    [
        "Déposer une demande en paiement de CHF 30'000 [S3].",
        "Dire que la demande est fondée et allouer CHF 30'000 [S3].",
        "Es sind CHF 30'000 Genugtuung geltend zu machen [S3].",
        "Déposer une nouvelle demande de CHF 30'000 [S3].",
    ],
)
def test_a_noun_or_an_infinitive_is_no_claim(text: str) -> None:
    # Review 3 (N2): « demande » and « geltend zu machen » protected the
    # memo's own wrong figure as the client's claim.
    memo, _ = _g1_check(text)
    assert "27'400" in memo["short_answer"]
    assert "30'000" not in memo["short_answer"]


def test_a_finite_claim_verb_keeps_the_clients_claim() -> None:
    memo, warnings = _g1_check("La cliente réclame CHF 30'000 [S3].")
    assert memo["short_answer"] == "La cliente réclame CHF 30'000 [S3]."
    assert "warn.calculation_figure_kept" in warnings


def test_an_undetermined_figure_leaves_page_one_whatever_it_cites() -> None:
    # Review 3 (N2): an undetermined total equal to a decision's award
    # stayed on page 1 because the sentence cited that decision.
    memo, warnings = _g1_check(
        "Elle peut obtenir CHF 30'000 [S4]; la cliente réclame CHF 30'000.",
        rate_text="sans taux",
        sources={"S4": ["CHF 30000 — tort moral pour 150 jours"]},
        amounts={"S4": frozenset({30000.0})},
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert "30'000" not in memo["short_answer"]
    assert "warn.calculation_figure_kept" not in warnings


def test_the_clients_claim_from_the_question_stays_when_undetermined() -> None:
    memo, _ = _g1_check(
        "La cliente réclame CHF 30'000.",
        rate_text="sans taux",
        question=G1_QUESTION + " Elle réclame CHF 30'000.",
    )
    assert memo["short_answer"].startswith("La cliente réclame CHF 30'000.")


# N3: a statute's duration, by tier -----------------------------------------------


def _months(months: float, statute: str, question: str = G2_QUESTION) -> bool:
    memo = _calc_memo([_component(months, 5600, unit="month", ids=["L1"])])
    check_calculation(
        memo, CalculationSources({"L1": [statute]}, question), _no, "de"
    )
    determined: bool = memo["amounts"]["calculation"]["determined"]
    return determined


@pytest.mark.parametrize("statute", [ART_335C_DE, ART_335C_FR, ART_335C_IT])
def test_a_tier_of_art_335c_counts_only_for_the_clients_years(
    statute: str,
) -> None:
    # Review 3 (N3): 1, 2 and 3 months all passed whatever the years of
    # service; 8 years of service give two months.
    assert _months(2, statute)
    assert not _months(1, statute)
    assert not _months(3, statute)


def test_without_years_of_service_no_tier_counts() -> None:
    question = "Mein Mandant wurde fristlos entlassen, Monatslohn CHF 5'600."
    for months in (1, 2, 3):
        assert not _months(months, ART_335C_DE, question)


def test_the_first_year_of_service_gives_one_month() -> None:
    question = "Mein Mandant (im ersten Dienstjahr, Monatslohn CHF 5'600)."
    assert _months(1, ART_335C_DE, question)
    assert not _months(2, ART_335C_DE, question)


def test_years_on_a_tier_boundary_pin_no_tier() -> None:
    # 9 years done: the ninth year or the tenth, two tiers.
    question = "Monatslohn CHF 5'600, seit 9 Jahren angestellt."
    assert service_years(question) == {9.0, 10.0}
    assert not _months(2, ART_335C_DE, question)
    assert not _months(3, ART_335C_DE, question)


@pytest.mark.parametrize(
    ("question", "days"),
    [
        ("Employée depuis 3 ans, salaire journalier de CHF 100.", 90),
        ("Dans sa première année de service, salaire journalier CHF 100.", 30),
        ("Employée depuis 12 ans, salaire journalier de CHF 100.", 180),
    ],
)
def test_art_336c_days_follow_the_years_of_service(
    question: str, days: int
) -> None:
    for quantity in (30, 90, 180):
        memo = _calc_memo([_component(quantity, 100, ids=["L1"])])
        check_calculation(
            memo,
            CalculationSources({"L1": [ART_336C_FR]}, question),
            _no,
            "fr",
        )
        assert memo["amounts"]["calculation"]["determined"] is (
            quantity == days
        )


def test_a_provision_setting_one_duration_needs_no_years() -> None:
    statute = "Die Kündigungsfrist beträgt zwei Monate."
    question = "Mein Mandant wurde entlassen, Monatslohn CHF 5'600."
    assert _months(2, statute, question)


@pytest.mark.parametrize(
    "text",
    [
        "je auf das Ende eines Monats gekündigt werden",
        "pour la fin d'un mois",
        "per la fine di un mese",
    ],
)
def test_the_end_of_a_month_is_no_duration(text: str) -> None:
    assert durations_by_unit(text) == {}


def test_a_currency_before_a_number_is_no_duration() -> None:
    # Mutant M29: « CHF 5600 Monatslohn » is a salary, not 5'600 months.
    assert durations_by_unit("CHF 5600 Monatslohn") == {}


# N4: a range with equal ends -------------------------------------------------------


def test_a_range_with_equal_ends_is_one_quantity() -> None:
    # Review 3 (N4): 274..274 days citing S4 (another person's detention)
    # was determined at CHF 54'800: the round-1 G1 defect.
    memo = _calc_memo(
        [_component(274, 200, high=274, rate_ids=["S3"], ids=["S4"])],
        short_answer="Elle peut obtenir CHF 54'800 [S4].",
        total=(54800, 54800),
    )
    check_calculation(
        memo,
        CalculationSources(
            {
                "S3": [RATE],
                "S4": ["CHF 54800 — tort moral pour 274 jours de détention"],
            },
            G1_QUESTION,
        ),
        _no,
        "fr",
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert "54'800" not in memo["short_answer"]


def test_a_decisions_duration_never_ends_the_clients_range() -> None:
    # Follow-up of review 3: 137 to 274 days citing S4 (another person's
    # 274 days) was determined at CHF 27'400 to 54'800.
    memo = _calc_memo(
        [_component(137, 200, high=274, rate_ids=["S3"], ids=["S3", "S4"])],
        short_answer="Elle peut obtenir de CHF 27'400 à 54'800 [S4].",
        total=(27400, 54800),
    )
    check_calculation(
        memo,
        CalculationSources(
            {
                "S3": [RATE],
                "S4": ["CHF 54800 — tort moral pour 274 jours de détention"],
            },
            G1_QUESTION,
        ),
        _no,
        "fr",
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert "54'800" not in memo["short_answer"]


def test_a_range_of_the_questions_duration_is_one_figure() -> None:
    # 137 to 137 days, from the question's 4,5 months: CHF 27'400.
    memo = _calc_memo(
        [_component(137, 200, high=137, rate_ids=["S3"], ids=["S3"])],
        short_answer="Le tort moral se situe entre CHF 20'000 et 30'000 [S3].",
        total=(20000, 30000),
    )
    check_calculation(
        memo, CalculationSources({"S3": [RATE]}, G1_QUESTION), _no, "fr"
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is True
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert memo["short_answer"] == "Le tort moral se situe à CHF 27'400 [S3]."


@pytest.mark.parametrize(
    ("label", "basis", "ids", "determined"),
    [
        # The statute's maximum, the line saying it is one.
        (CEILING_DE, "", ["L2"], True),
        (
            "Entschädigung",
            "Art. 337c Abs. 3 OR, höchstens sechs Monate",
            ["L2"],
            True,
        ),
        ("Indemnité, au plus six mois de salaire", "", ["L2"], True),
        ("Indennità, al massimo sei mesi", "", ["L2"], True),
        ("Entschädigung (max. 6 Monatslöhne)", "", ["L2"], True),
        # The same range as an estimate, or a decision's six months.
        ("Entschädigung", "Art. 337c Abs. 3 OR", ["L2"], False),
        (CEILING_DE, "", ["S1"], False),
    ],
)
def test_a_statutes_maximum_ends_a_range_said_to_be_a_ceiling(
    label: str, basis: str, ids: list[str], determined: bool
) -> None:
    component = _component(0, 5600, unit="month", high=6, ids=ids)
    component.update(label=label, basis=basis)
    memo = _calc_memo([component])
    check_calculation(
        memo,
        CalculationSources(
            {
                "L2": [ART_337C_DE],
                "S1": ["Die Entschädigung beträgt sechs Monatslöhne"],
            },
            G2_QUESTION,
        ),
        _no,
        "de",
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is determined
    if determined:
        assert (calculation["low"], calculation["high"]) == (0, 33600)


def test_six_to_six_months_is_a_single_quantity() -> None:
    memo = _calc_memo([_component(6, 5600, unit="month", high=6, ids=["L2"])])
    check_calculation(
        memo, CalculationSources({"L2": [ART_337C_DE]}, G2_QUESTION), _no, "de"
    )
    assert memo["amounts"]["calculation"]["determined"] is False


# N5: the writer's own facts --------------------------------------------------------


def test_the_writers_facts_never_ground_a_quantity() -> None:
    # Review 3 (N5): « La détention a duré 274 jours » in facts.summary
    # made 274 days the client's.
    memo = _calc_memo(
        [_component(274, 200, rate_ids=["S3"], ids=["S3"])],
        short_answer="Elle peut obtenir CHF 54'800 [S3].",
        total=(54800, 54800),
    )
    memo["facts"] = {"summary": "La détention a duré 274 jours."}
    memo["case_law"] = [
        {
            "id": "S3",
            "quote": RATE,
            "quote_verified": True,
            "points": [],
            "amounts": [],
        }
    ]
    sources = calculation_sources(
        memo, SourceIndex([], [StatuteSource("L1", ART_429)]), G1_QUESTION
    )
    check_calculation(memo, sources, _no, "fr")
    assert memo["amounts"]["calculation"]["determined"] is False
    assert "54'800" not in memo["short_answer"]


def test_a_decisions_claimed_and_awarded_sums_protect_it() -> None:
    memo = {
        "case_law": [
            {
                "id": "S3",
                "quote": "",
                "quote_verified": False,
                "points": [],
                "amounts": [
                    {
                        "amount": 14000,
                        "currency": "CHF",
                        "context": "tort moral",
                        "kind": "awarded",
                    },
                    {
                        "amount": 30000,
                        "currency": "CHF",
                        "context": "réclamé",
                        "kind": "claimed",
                    },
                    {
                        "amount": 1500,
                        "currency": "CHF",
                        "context": "frais",
                        "kind": "costs",
                    },
                ],
            }
        ]
    }
    sources = calculation_sources(memo, SourceIndex([], []), G1_QUESTION)
    assert sources.amounts == {"S3": frozenset({14000.0, 30000.0})}


# N6: the costs of a proceeding -----------------------------------------------------


@pytest.mark.parametrize(
    "context",
    [
        "Medikamentenkosten",
        "Krankheitskosten",
        "Betreuungskosten",
        "Umschulungskosten",
        "Bewerbungskosten",
        "Wiederbeschaffungskosten des Fahrzeugs",
        "Kosten der Heilbehandlung",
        "Kosten für die Ersatzwohnung",
        "Entschädigung für das Strafverfahren (Art. 429 Abs. 1 lit. a StPO)",
        "Entschädigung für das eingestellte Strafverfahren",
        "Verteidigungskosten (Art. 429 Abs. 1 lit. a StPO)",
        "frais de défense (art. 429 al. 1 let. a CPP)",
        "Die Kosten des Verfahrens trägt der Staat; Genugtuung CHF 5'000",
        # Mutant M18: a negated cost is no cost.
        "Keine Gerichtskosten; Genugtuung CHF 5'000",
    ],
)
def test_a_damage_head_or_a_criminal_indemnity_is_no_cost(
    context: str,
) -> None:
    # Review 3 (N6): « kosten » and « \w+kosten » made damage heads costs.
    assert amount_kind("awarded", context) == "awarded"


@pytest.mark.parametrize(
    "context",
    [
        "Verfahrenskosten",
        "Gerichtskosten des Berufungsverfahrens",
        "Parteikosten",
        "Anwaltskosten",
        "Kosten des Verfahrens",
        "Kosten",
        "Gebühr für den Entscheid",
        "Entschädigung für das Berufungsverfahren",
        "frais judiciaires",
        "dépens",
        "spese processuali",
        "ripetibili",
        "Die Gerichtskosten von CHF 2'000 werden dem Beschwerdeführer "
        "auferlegt",
    ],
)
def test_the_costs_of_a_proceeding_stay_costs(context: str) -> None:
    assert amount_kind("awarded", context) == "costs"


# L1, L2, L3: rewriting figures ------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # French.
        (
            "Le tort moral se situe entre CHF 20'000 et 30'000 [S3].",
            "Le tort moral se situe à CHF 27'400 [S3].",
        ),
        (
            "Le tort moral peut être estimé entre CHF 20'000 et 30'000 [S3].",
            "Le tort moral peut être estimé à CHF 27'400 [S3].",
        ),
        (
            "Le tort moral est compris entre CHF 20'000 et 30'000 [S3].",
            "Le tort moral est de CHF 27'400 [S3].",
        ),
        (
            "Elle peut obtenir entre CHF 20'000 et 30'000 [S3].",
            "Elle peut obtenir CHF 27'400 [S3].",
        ),
        (
            "Une indemnité entre CHF 20'000 et 30'000 est réaliste [S3].",
            "Une indemnité de CHF 27'400 est réaliste [S3].",
        ),
        (
            "Le tort moral va de CHF 20'000 à 30'000 [S3].",
            "Le tort moral s'élève à CHF 27'400 [S3].",
        ),
        (
            "Les indemnités comparables vont de CHF 20'000 à CHF 30'000 [S3].",
            "Les indemnités comparables s'élèvent à CHF 27'400 [S3].",
        ),
        (
            "Une indemnité de CHF 20'000 à 30'000 est réaliste [S3].",
            "Une indemnité de CHF 27'400 est réaliste [S3].",
        ),
        (
            "Montant estimé : entre CHF 20'000 et 30'000 [S3].",
            "Montant estimé : CHF 27'400 [S3].",
        ),
        (
            "Le tort moral: CHF 20'000 - 30'000 [S3].",
            "Le tort moral: CHF 27'400 [S3].",
        ),
        # German.
        (
            "Die Genugtuung liegt zwischen CHF 20'000 und 30'000 [S3].",
            "Die Genugtuung liegt bei CHF 27'400 [S3].",
        ),
        (
            "Die Genugtuung liegt zwischen 20'000 und CHF 30'000 [S3].",
            "Die Genugtuung liegt bei CHF 27'400 [S3].",
        ),
        (
            "Die Genugtuung dürfte zwischen CHF 20'000 und 30'000 liegen "
            "[S3].",
            "Die Genugtuung dürfte bei CHF 27'400 liegen [S3].",
        ),
        (
            "Die Genugtuung beträgt zwischen CHF 20'000 und 30'000 [S3].",
            "Die Genugtuung beträgt CHF 27'400 [S3].",
        ),
        (
            "Die Genugtuung ist zwischen CHF 20'000 und 30'000 geschätzt "
            "[S3].",
            "Die Genugtuung ist auf CHF 27'400 geschätzt [S3].",
        ),
        (
            "Die Genugtuung wird auf zwischen CHF 20'000 und 30'000 "
            "geschätzt [S3].",
            "Die Genugtuung wird auf CHF 27'400 geschätzt [S3].",
        ),
        (
            "Sie kann zwischen CHF 20'000 und 30'000 fordern [S3].",
            "Sie kann CHF 27'400 fordern [S3].",
        ),
        (
            "Eine Genugtuung von CHF 20'000 bis 30'000 ist realistisch [S3].",
            "Eine Genugtuung von CHF 27'400 ist realistisch [S3].",
        ),
        (
            "Die Genugtuung reicht von CHF 20'000 bis 30'000 [S3].",
            "Die Genugtuung beträgt CHF 27'400 [S3].",
        ),
        # Italian.
        (
            "L'indennità è tra fr. 20'000 e 30'000 [S3].",
            "L'indennità è di fr. 27'400 [S3].",
        ),
        (
            "L'indennità è stimata tra fr. 20'000 e 30'000 [S3].",
            "L'indennità è stimata in fr. 27'400 [S3].",
        ),
        (
            "L'indennità si situa tra fr. 20'000 e 30'000 [S3].",
            "L'indennità ammonta a fr. 27'400 [S3].",
        ),
        (
            "Può ottenere tra fr. 20'000 e 30'000 [S3].",
            "Può ottenere fr. 27'400 [S3].",
        ),
        (
            "Un'indennità da fr. 20'000 a 30'000 è realistica [S3].",
            "Un'indennità di fr. 27'400 è realistica [S3].",
        ),
        (
            "Le indennità vanno da fr. 20'000 a fr. 30'000 [S3].",
            "Le indennità ammontano a fr. 27'400 [S3].",
        ),
        # English.
        (
            "The award lies between CHF 20'000 and 30'000 [S3].",
            "The award amounts to CHF 27'400 [S3].",
        ),
        (
            "An award of between CHF 20'000 and 30'000 [S3].",
            "An award of CHF 27'400 [S3].",
        ),
    ],
)
def test_a_range_recomputed_to_one_sum_reads_as_one_sum(
    text: str, expected: str
) -> None:
    # Review 3 (L1): « entre CHF 20'000 et 30'000 » became « entre CHF
    # 27'400 »; then « se situe CHF 27'400 », « va CHF 27'400 ».
    memo = _calc_memo(
        [
            _component(
                137, 200, rate_ids=["S3"], ids=["S3"], stated=(20000, 30000)
            )
        ],
        short_answer=text,
        total=(20000, 30000),
    )
    check_calculation(
        memo, CalculationSources({"S3": [RATE]}, G1_QUESTION), _no, "fr"
    )
    assert memo["short_answer"] == expected


def test_a_determined_lines_wrong_figure_is_corrected_when_undetermined() -> (
    None
):
    # Review 3 (L2): « Lohnersatz CHF 11'000 » (2 x 5'600 = 11'200) stayed
    # when another line failed.
    wages = _component(
        2, 5600, unit="month", ids=["L1"], stated=(11000, 11000)
    )
    indemnity = _component(6, 5600, unit="month", ids=["L2"])
    memo = _calc_memo(
        [wages, indemnity],
        short_answer="Lohnersatz CHF 11'000 [L1]; Entschädigung CHF 33'600 "
        "[L2].",
    )
    warnings: list[str] = []
    check_calculation(
        memo,
        CalculationSources(
            {"L1": [ART_335C_DE], "L2": [ART_337C_DE]}, G2_QUESTION
        ),
        lambda key, **values: warnings.append(key),
        "de",
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert memo["short_answer"].startswith(
        "Lohnersatz CHF 11'200 [L1]; Entschädigung [Betrag zu beziffern] [L2]."
    )
    assert "warn.calculation_recomputed" in warnings


def test_a_determined_lines_figure_is_no_undetermined_target() -> None:
    # Mutant M5: the undetermined line's product (2 x 5'600) equals the
    # determined line's figure, which stays.
    wages = _component(2, 5600, unit="month", ids=["L1"])
    indemnity = _component(2, 5600, unit="month", ids=["L2"])
    memo = _calc_memo(
        [wages, indemnity], short_answer="Lohnersatz CHF 11'200 [L1]."
    )
    check_calculation(
        memo,
        CalculationSources(
            {"L1": [ART_335C_DE], "L2": [ART_337C_DE]}, G2_QUESTION
        ),
        _no,
        "de",
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert memo["short_answer"] == "Lohnersatz CHF 11'200 [L1]."


@pytest.mark.parametrize(
    "text",
    [
        "Klage über CHF 28'000 beim Arbeitsgericht einreichen",
        "Bei einem Streitwert über CHF 30'000 gilt das ordentliche Verfahren",
        "Ab einem Streitwert von mehr als CHF 30'000 ist ein Anwalt zu "
        "empfehlen",
        "La procédure ordinaire s'applique au-delà de plus de CHF 30'000",
    ],
)
def test_a_threshold_is_no_approximation(text: str) -> None:
    # Review 3 (L3): « über » and « mehr als » were approximation words:
    # « Klage über CHF 28'000 » lost « über », « Streitwert über CHF
    # 30'000 » was blanked as a rounding of 27'400.
    memo = _calc_memo(
        [_component(137, 200, rate_ids=["S3"], ids=["S3"])],
        short_answer=text,
        total=(28000, 28000),
    )
    check_calculation(
        memo,
        CalculationSources({"S3": ["sans taux"]}, G1_QUESTION),
        _no,
        "de",
    )
    kept = memo["short_answer"]
    if "28'000" in text:
        assert kept.startswith("Klage über [Betrag zu beziffern] beim")
    else:
        assert kept.startswith(text)


# The surviving mutants -------------------------------------------------------------


def test_a_quantity_rests_on_the_lines_citations_only() -> None:
    # Mutant M8: the calculation's art. 335c OR does not ground a line that
    # cites nothing.
    memo = _calc_memo([_component(2, 5600, unit="month")])
    memo["amounts"]["calculation"]["citations"] = ["L1"]
    check_calculation(
        memo, CalculationSources({"L1": [ART_335C_DE]}, G2_QUESTION), _no, "de"
    )
    assert memo["amounts"]["calculation"]["determined"] is False


def _g2_ranges(
    stated: tuple[float, float], short_answer: str
) -> dict[str, Any]:
    """G2's wages (two months, 11'200 [L1]) and an indemnity of at most six
    monthly wages (0 to 33'600 [L2]) whose model wrote ``stated``."""
    indemnity = _component(
        0, 5600, unit="month", high=6, ids=["L2"], stated=stated
    )
    indemnity["label"] = CEILING_DE
    memo = _calc_memo(
        [_component(2, 5600, unit="month", ids=["L1"]), indemnity],
        short_answer=short_answer,
    )
    check_calculation(
        memo,
        CalculationSources(
            {"L1": [ART_335C_DE], "L2": [ART_337C_DE]}, G2_QUESTION
        ),
        _no,
        "de",
    )
    assert memo["amounts"]["calculation"]["determined"] is True
    return memo


def test_a_range_with_one_wrong_end_is_not_rewritten() -> None:
    # Mutant M9: only a range whose two ends are the wrong pair is
    # rewritten; « 11'200 - 38'000 » is not the model's 11'200 - 40'000.
    memo = _g2_ranges(
        (11200, 40000), "Entschädigung CHF 11'200 - 38'000 [L2]."
    )
    assert memo["short_answer"] == "Entschädigung CHF 11'200 - 38'000 [L2]."


def test_a_wrong_figure_equal_to_a_right_one_is_no_wrong() -> None:
    # Mutant M26: the indemnity's high end was written 11'200 (33'600);
    # 11'200 is right as the wages and stays.
    memo = _g2_ranges((0, 11200), "Lohnersatz CHF 11'200 [L1].")
    assert memo["short_answer"] == "Lohnersatz CHF 11'200 [L1]."


def test_a_sum_before_a_day_of_the_month_is_no_range() -> None:
    # Mutant M28: « CHF 5'600 bis 31 » is the sum alone.
    (figure,) = find_money("Lohn CHF 5'600 bis 31")
    assert figure.values == (frozenset({5600.0}),)


def test_a_list_under_a_colon_has_no_letter_headings() -> None:
    # Mutant M30: items in capitals after « ; » are a list, not b).
    modern = (
        "Considérant en droit :\n\n2.\nLe recourant invoque deux griefs :\n"
        "a) La détention était injustifiée ;\nb) L'atteinte était grave.\n\n"
        "3.\nLe recours est rejeté.\n"
    )
    assert not pinpoint_found("consid. 2b", modern)


# PG: the staff act ----------------------------------------------------------------


def _plan(question: str, bases: list[str], facts: str = "") -> Plan:
    return Plan(
        language="de",
        title="",
        facts=facts,
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue(
                "I1", question, [PlannedBasis(basis, "") for basis in bases]
            )
        ],
        procedure=[],
        evidence=[],
    )


@pytest.mark.parametrize(
    ("bases", "facts"),
    [
        (["Art. 12 lit. a PG", "Art. 336 OR"], ""),
        (
            ["Art. 336 OR"],
            "Die Mandantin ist beim Kanton nach dem PG angestellt.",
        ),
        (["§ 18 Abs. 2 PG", "Art. 336 OR"], ""),
    ],
)
def test_the_staff_act_excludes_the_civil_procedure(
    bases: list[str], facts: str
) -> None:
    # Review 3: « Art. 12 lit. a PG » and « nach dem PG » added the ZPO.
    added = add_procedural_bases(_plan("Kündigung", bases, facts))
    assert without_families(added, "de") == []
    assert not any("ZPO" in reference for reference in added)


def test_a_company_named_pg_keeps_the_civil_procedure() -> None:
    added = add_procedural_bases(
        _plan("Kündigung durch die PG AG", ["Art. 336 OR"])
    )
    assert "Art. 243 ZPO" in added


# G1: the detention memo, end to end ------------------------------------------------

ATF = DecisionSource(
    id="S1",
    keys=frozenset({"atf:143:IV:339"}),
    text=ATF_TEXT,
    haystack="atf 143 iv 339 6b 478 2016",
    level="federal",
)
GENEVA = DecisionSource(
    id="S2",
    keys=frozenset({"cant:ACPR20999001"}),
    text=GE_TEXT,
    haystack="acpr 9001 2099",
    level="cantonal",
    days=frozenset({70.0}),
)


def _memo(**overrides: Any) -> dict[str, Any]:
    memo: dict[str, Any] = {
        "title": "Titre",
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


def _g1_memo(
    figure: str, quantity: float, high: float | None, total: float
) -> dict[str, Any]:
    """A G1 memo whose model wrote ``figure`` everywhere on page 1 from
    ``quantity`` (to ``high``) days at the Geneva chamber's CHF 200 [S2]."""
    calculation = {
        "text": f"{quantity} jours x CHF 200 = CHF {figure} [S2].",
        "components": [
            _component(
                quantity,
                200,
                high=high,
                rate_ids=["S2"],
                ids=["S2"],
                stated=(total, total),
            )
        ],
        "low": total,
        "high": total,
        "currency": "CHF",
        "interest": "",
        "citations": ["S2"],
    }
    return _memo(
        short_answer=(
            f"La cliente peut prétendre à environ CHF {figure} de tort moral "
            "(art. 429 al. 1 let. c CPP) [L1] [S2]."
        ),
        # The writer's own facts: never a ground (N5).
        facts={
            "summary": "La détention a duré 274 jours.",
            "assumptions": [],
            "missing_facts": [],
        },
        amounts={
            "summary": f"Tort moral estimé à CHF {figure} [S2].",
            "items": [],
            "calculation": calculation,
        },
        risks=[f"Le Ministère public pourrait contester les CHF {figure}."],
        case_law=[
            {
                "id": "S1",
                "holding": "",
                "relevance": "",
                "quote": "",
                "quote_verified": False,
                "level": "federal",
            },
            {
                "id": "S2",
                "holding": "",
                "relevance": "",
                "quote": "fixe la réparation à 200 fr. par jour de détention",
                "quote_verified": True,
                "level": "cantonal",
                "canton": "GE",
                "points": [],
                "amounts": [
                    {
                        "amount": 14000,
                        "currency": "CHF",
                        "context": "tort moral pour 70 jours de détention",
                        "kind": "awarded",
                    }
                ],
            },
        ],
        assessment={
            "scenarios": [
                {
                    "id": "A",
                    "condition": "Acquittement confirmé",
                    "outcome": f"Tort moral de CHF {figure} [S2].",
                    "amount_range": f"CHF {figure}",
                    "citations": ["S2"],
                }
            ],
            "chances": {"rating": "good", "reason": ""},
            "confidence": {"level": "medium", "reason": ""},
            "next_action": {
                "action": f"Chiffrer la prétention à CHF {figure} [L1]",
                "deadline": "",
                "citations": ["L1"],
            },
        },
        next_steps=[
            {
                "action": f"Réclamer CHF {figure} au Ministère public [L1]",
                "deadline": "",
                "trigger": "",
                "authority": "Ministère public",
                "citations": ["L1"],
            }
        ],
        conclusions=[f"Allouer CHF {figure} à titre de tort moral."],
    )


def _page_one(memo: dict[str, Any]) -> list[str]:
    assessment = memo["assessment"]
    scenario = assessment["scenarios"][0]
    return [
        memo["short_answer"],
        scenario["outcome"],
        scenario["amount_range"],
        assessment["next_action"]["action"],
        memo["next_steps"][0]["action"],
        memo["risks"][0],
        memo["conclusions"][0],
        memo["amounts"]["summary"],
    ]


def _verify_g1(memo: dict[str, Any]) -> list[str]:
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            index=SourceIndex([ATF, GENEVA], [StatuteSource("L1", ART_429)]),
            issue_status={},
            grounds=Grounds(
                money=frozenset({200.0, 14000.0}),
                days=frozenset({70.0}),
                question=frozenset({4.5}),
            ),
            warnings=[],
            question=G1_QUESTION,
            forum_canton="GE",
        ),
    )
    warnings: list[str] = memo["verification"]["warnings"]
    return warnings


@pytest.mark.parametrize(
    ("quantity", "high"),
    [
        # Twice the 4,5 months (S2's rate over another person's days).
        (274, None),
        # The same, written as a range with equal ends.
        (274, 274),
        # Six months instead of four and a half.
        (183, None),
    ],
)
def test_g1_a_wrong_duration_leaves_every_page_one_figure(
    quantity: float, high: float | None
) -> None:
    total = quantity * 200
    figure = f"{int(total):,}".replace(",", "'")
    memo = _g1_memo(figure, quantity, high, total)
    _verify_g1(memo)
    assert memo["amounts"]["calculation"]["determined"] is False
    for text in _page_one(memo):
        assert figure not in text
    assert "[montant à chiffrer]" in memo["short_answer"]
    assert memo["assessment"]["scenarios"][0]["amount_range"] == (
        "[montant à chiffrer]"
    )
    assert "[montant à chiffrer]" in memo["next_steps"][0]["action"]
    # The Geneva chamber's own award stays where it belongs.
    assert memo["case_law"][1]["amounts"][0]["amount"] == 14000


@pytest.mark.parametrize("wrong", ["30'000", "28'000", "20'000"])
def test_g1_a_wrong_total_is_written_as_recomputed(wrong: str) -> None:
    # 137 days (4,5 months) at CHF 200 [S2] is CHF 27'400, whatever total
    # the model wrote.
    total = float(wrong.replace("'", ""))
    memo = _g1_memo(wrong, 137, None, total)
    warnings = _verify_g1(memo)
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is True
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    for text in _page_one(memo):
        assert wrong not in text
        assert "27'400" in text
    assert any("27'400" in warning for warning in warnings)


def test_g1_a_total_equal_to_a_cited_award_is_corrected_for_the_client() -> (
    None
):
    # Review 4 (C4): a wrong total equal to S2's own award (CHF 14'000 for
    # 70 days) is the client's figure where the sentence states her claim,
    # even citing S2; where it speaks of S2 (names it, tells its award, or
    # gives the sum for its 70 days) it stays. The coincidence is warned of.
    memo = _g1_memo("14'000", 137, None, 14000)
    about_s2 = (
        "Dans l'ACPR/9001/2099, la Chambre pénale de recours a alloué "
        "CHF 14'000 pour 70 jours.",
        "La Chambre pénale de recours a alloué CHF 14'000 pour 70 jours.",
        "Comparable genevois : CHF 14'000 pour 70 jours.",
    )
    memo["short_answer"] += " " + " ".join(about_s2)
    warnings = _verify_g1(memo)
    assert memo["amounts"]["calculation"]["determined"] is True
    assert memo["short_answer"].startswith(
        "La cliente peut prétendre à environ CHF 27'400 de tort moral"
    )
    for sentence in about_s2:
        assert sentence in memo["short_answer"]
    assert any(
        "CHF 14'000" in warning and "décision citée" in warning
        for warning in warnings
    )
    assert memo["next_steps"][0]["action"] == (
        "Réclamer CHF 27'400 au Ministère public [L1]"
    )
    assert "27'400" in memo["conclusions"][0]


def test_g1_a_right_memo_is_left_as_written() -> None:
    memo = _g1_memo("27'400", 137, None, 27400)
    expected = copy.deepcopy(_page_one(memo))
    _verify_g1(memo)
    assert memo["amounts"]["calculation"]["determined"] is True
    assert _page_one(memo) == expected
