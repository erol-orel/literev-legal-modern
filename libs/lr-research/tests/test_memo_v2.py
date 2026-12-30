"""The memo v2 content rules and the verifier fixes found on real memos.

Each test states the defect of a real memo (docs/legal-research.md, "Memo
v2 fields" and "Content rules") it guards against. Fixtures are trimmed and
anonymised: no test calls a model.
"""

from __future__ import annotations

import copy

from datetime import date
from typing import Any

import pytest

from research_fixtures import ALL_ARTICLES, FakeStatutes, without_families

from lr_contracts.research import CaseLawHit
from lr_research.content_rules import (
    CalculationSources,
    DailyRate,
    _rate_ok,
    check_calculation,
    comparable_low_rate,
    complete_triggers,
    one_stance,
    per_day_values,
    reference_rate,
    salary_values,
    scrub_issue_ids,
    settle_confidence,
)
from lr_research.dates import (
    date_day_spans,
    month_fractions,
    question_dates,
)
from lr_research.i18n import t
from lr_research.memo import (
    engine_gaps,
    localized_labels,
    mark_cited_in_body,
    merged,
    to_complete_lists,
)
from lr_research.model import (
    Amount,
    Candidate,
    Plan,
    PlannedBasis,
    PlannedIssue,
    ReadDecision,
    RegimeChange,
)
from lr_research.planning import canton_in, fold_issue
from lr_research.procedure import add_procedural_bases, plan_families
from lr_research.prompts import WRITING_SYSTEM
from lr_research.quantum import basis_key, build_comparables, rate_groups
from lr_research.reading import (
    amount_kind,
    former_law_note,
    validate_reading,
    written_amount,
)
from lr_research.statutes import resolve_statutes
from lr_research.text import (
    day_values,
    durations_by_unit,
    extract_numbers,
    heading_before,
    money_ranges,
    money_values,
    pinpoint_found,
)
from lr_research.verifying import (
    _Log,
    check_established,
    check_short_deadlines,
    remove_case_law_sentences,
    without_citations,
)
from lr_research.writing import _assessment, validate_written

# Figures and pinpoints -----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("165'996 fr. 10", 165996.10),
        ("12'021 fr.40", 12021.40),
        ("Fr. 5'000.\N{EN DASH}", 5000.0),
        ("CHF 5'000.-", 5000.0),
        ("5000 francs", 5000.0),
        ("5 000 fr.", 5000.0),
    ],
)
def test_swiss_money_formats_are_read(text: str, value: float) -> None:
    # G1/G2: « CHF 165'996.1 » was deleted although the decision reads
    # « 165'996 fr. 10 ».
    assert value in money_values(text)


def test_centimes_are_not_days() -> None:
    assert 30.0 in day_values("11'183 fr. 90 et 30 jours")
    assert money_values("11'183 fr. 30 jours") == {11183.0}


@pytest.mark.parametrize(
    ("text", "values"),
    [
        # Review: the next sum's thousands were read as centimes.
        ("5'000 fr. 10 000 fr. ont été versés", {5000.0, 10000.0}),
        # Review: the day of a date was read as centimes.
        ("1'000 fr. 12 décembre", {1000.0}),
    ],
)
def test_centimes_are_not_the_next_figure(
    text: str, values: set[float]
) -> None:
    assert money_values(text) == values


@pytest.mark.parametrize(
    "text",
    ["zwei bis drei Tage", "deux à trois jours", "2\N{EN DASH}3 jours"],
)
def test_day_ranges_match_across_languages(text: str) -> None:
    assert day_values(text) == {2.0, 3.0}


def test_day_ranges_with_or() -> None:
    assert day_values("deux ou trois jours") == {2.0, 3.0}


OLD_DECISION = (
    "1.- Faits.\n\n2.- a) Le principe.\n\nb) En l'espèce, le travailleur a "
    "droit au salaire.\n\n3.- Rejet."
)


def test_old_letter_pinpoints_are_found() -> None:
    # G2: « E. 2b » of ATF 123 III 86 was removed although sub-heading b)
    # exists under 2.
    assert pinpoint_found("E. 2b", OLD_DECISION)
    assert pinpoint_found("consid. 2b", OLD_DECISION)
    assert not pinpoint_found("consid. 3c", OLD_DECISION)


def test_a_list_inside_a_sentence_has_no_letter_headings() -> None:
    # Review: « consid. 2b » was accepted from a list in a modern decision.
    modern = (
        "Considérant en droit :\n\n2.\nLe recourant soutient que les "
        "conditions suivantes ne sont pas remplies : a) une détention "
        "injustifiée ; b) une atteinte grave.\n\n2.1 Selon la jurisprudence."
    )
    assert pinpoint_found("consid. 2", modern)
    assert not pinpoint_found("consid. 2b", modern)


def test_a_bare_number_opening_a_line_is_not_a_considerant() -> None:
    # G2: « consid. 70 » of a 2001 judgment was a line number.
    text = "1.\nFaits.\n2.\nDroit.\n70 Le travailleur a droit au salaire.\n"
    assert (
        heading_before(text, text.index("Le travailleur"), paragraphs=False)
        == "2"
    )


ATF_EXTRACT = (
    "Regeste\nArt. 429 StPO; Genugtuung.\n\nAus den Erwägungen:\n\n3.\n"
    "3.1 Die beschuldigte Person hat Anspruch auf Genugtuung.\n3.2 Weiteres."
    "\n\n4.\n4.1 Nach der Rechtsprechung ist ein Tagessatz von 200 Franken "
    "angemessen.\n\n11.\n11.1 Die Kosten sind aufzuerlegen.\n11.2 Hier ist "
    "eine Reduktion der Genugtuung geboten.\n"
)


def test_a_heading_never_falls_back_to_an_earlier_one() -> None:
    # Review: a quote in E. 11.2 was pinned to E. 4 (heading 11 was taken
    # for a list item because it was higher than 10).
    text = ATF_EXTRACT
    position = text.index("Hier ist eine Reduktion")
    assert heading_before(text, position, paragraphs=False) == "11.2"
    numbered = "\n".join(f"{n}.\nTexte {n}." for n in range(1, 13)) + "\nFin."
    assert (
        heading_before(numbered, numbered.index("Fin"), paragraphs=False)
        == "12"
    )


def test_a_dash_closed_heading_is_a_heading() -> None:
    # Review: after « 9.- » the quote in considérant 10 was pinned to 8.
    text = (
        "EN DROIT\n\n8. Le recours est recevable.\n\n9.- Selon la "
        "jurisprudence...\n\n10. La recourante a droit à 200 fr. par jour.\n"
    )
    position = text.index("La recourante")
    assert heading_before(text, position, paragraphs=False) == "10"
    assert heading_before(text, text.index("Selon"), paragraphs=False) == "9"


@pytest.mark.parametrize(
    ("text", "needle", "expected"),
    [
        # Review 2: a date wrapped to the start of a line (« 15. Mai ») was
        # taken for considérant 15.
        (
            "Erwägungen:\n\n3.\n3.1 Der Arbeitgeber.\n3.2 Die Arbeitgeberin "
            "kündigte am\n15. Mai 2024 fristlos. Eine fristlose Kündigung "
            "ist selten gerechtfertigt.\n",
            "Eine fristlose",
            "3.2",
        ),
        # Review 2: a clause of a contract quoted in E. 4.1 is no
        # considérant 13.
        (
            "Considérant en droit:\n\n4.\n4.1 Le contrat prévoit "
            "notamment:\n12. Le travailleur s'engage à ne pas faire "
            "concurrence.\n13. La peine conventionnelle est de 10'000 fr.\n"
            "La clause est valable.\n",
            "La clause est valable",
            "4.1",
        ),
        # Review 2: a number after a sentence on the same line.
        (
            "7.\n7.1 Le recourant a été détenu 70 jours. 10. Le tribunal "
            "alloue 200 fr. par jour.\n",
            "Le tribunal alloue",
            "7.1",
        ),
        # A number wrapped after the word it belongs to (« cifra\n3. »).
        (
            "2.\n2.1 Il ricorrente è stato licenziato. Secondo la cifra\n3. "
            "del contratto, il termine di disdetta è di due mesi.\n",
            "il termine di disdetta",
            "2.1",
        ),
    ],
)
def test_a_number_that_is_no_heading_keeps_the_considerant(
    text: str, needle: str, expected: str
) -> None:
    assert (
        heading_before(text, text.index(needle), paragraphs=False) == expected
    )


def test_a_list_at_line_starts_in_a_modern_considerant_has_no_letters() -> (
    None
):
    # Review 2: « a) … ; b) … » opening lines of an undivided considérant
    # gave « consid. 2b ».
    modern = (
        "Considérant en droit :\n\n2.\nLes conditions suivantes doivent être "
        "remplies :\na) une détention injustifiée ;\nb) une atteinte grave."
        "\n\n3.\nLe recours est rejeté.\n"
    )
    assert not pinpoint_found("consid. 2b", modern)
    old = (
        "2.- a) Selon l'art. 337 CO ...\n\nb) Les faits invoqués doivent "
        "être graves.\n\n3.- Il reste ...\n"
    )
    assert pinpoint_found("E. 2a", old) and pinpoint_found("E. 2b", old)


@pytest.mark.parametrize(
    ("text", "ends"),
    [
        ("entre CHF 20'000 et 30'000 [S3]", (20000.0, 30000.0)),
        ("zwischen 20'000 und CHF 30'000", (20000.0, 30000.0)),
        ("tra CHF 20'000 e 30'000", (20000.0, 30000.0)),
        ("da CHF 20'000 a 30'000", (20000.0, 30000.0)),
        ("CHF 20'000 bis 30'000", (20000.0, 30000.0)),
        ("de 20'000 à 30'000 francs", (20000.0, 30000.0)),
        # Not a range: a date, a duration, « et » without « entre ».
        ("CHF 5'600 bis 31. Mai", (5600.0,)),
        ("CHF 200 à 137 jours", (200.0,)),
        ("CHF 27'400 et 30'000 de frais", (27400.0,)),
    ],
)
def test_a_range_written_with_one_currency_is_one_figure(
    text: str, ends: tuple[float, ...]
) -> None:
    # Review 2: only one end of « entre CHF 20'000 et 30'000 » was read.
    (figure,) = money_ranges(text)
    assert tuple(min(end) for end in figure.values) == ends


@pytest.mark.parametrize(
    ("text", "months"),
    [
        # Review 2: singular and worded durations were not read.
        ("mit einer Kündigungsfrist von einem Monat", {1.0}),
        ("un mois de salaire", {1.0}),
        ("un mese", {1.0}),
        ("1 Monat", {1.0}),
        ("zwei bis drei Monatslöhne", {2.0, 3.0}),
        # A sum of money is never a duration.
        ("CHF 5'600 Monatslohn", set()),
        ("einen Monatslohn von CHF 5'600", set()),
    ],
)
def test_durations_in_words_and_never_a_salary(
    text: str, months: set[float]
) -> None:
    assert durations_by_unit(text).get("month", set()) == months


# Reading ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "context", "expected"),
    [
        ("awarded", "dépens de première instance", "costs"),
        ("awarded", "montant du jour-amende fixé à 30 fr.", "other"),
        ("awarded", "Tagessatz von CHF 30", "other"),
        ("awarded", "restitution de EUR 4'000 saisis", "other"),
        ("", "montant réclamé par le recourant", "claimed"),
        ("awarded", "tort moral pour 70 jours de détention", "awarded"),
        # Review: words of the context overrode the amount's own phrase.
        (
            "awarded",
            "salario dovuto fino alla fine del periodo di disdetta",
            "awarded",
        ),
        (
            "awarded",
            "Genugtuung pro Hafttag, reduziert wegen tieferer "
            "Lebenshaltungskosten im Wohnsitzstaat",
            "awarded",
        ),
        (
            "awarded",
            "Entschädigung nach Art. 337c Abs. 3 OR; Busse wegen "
            "Arbeitszeitbetrugs nicht ausgesprochen",
            "awarded",
        ),
        (
            "awarded",
            "indemnité pour frais de défense (art. 429 al. 1 let. a CPP)",
            "awarded",
        ),
        ("awarded", "Gerichtskosten des Berufungsverfahrens", "costs"),
        ("awarded", "Busse von CHF 500 wegen Übertretung", "other"),
    ],
)
def test_amount_kinds(kind: str, context: str, expected: str) -> None:
    # G1: daily-fine rates and restitutions were listed as comparables.
    assert amount_kind(kind, context) == expected


@pytest.mark.parametrize(
    "context",
    [
        # Review 2: these costs were read as awards.
        "indemnité à titre de dépens",
        "indemnité de dépens de première instance",
        "indennità per ripetibili",
        "Kosten",
        "Die Kosten des bundesgerichtlichen Verfahrens von Fr. 3'000.-- "
        "werden dem Beschwerdeführer auferlegt",
        "Rekurskosten",
        "Gebühr für den Entscheid",
        "Pour la procédure de recours, frais judiciaires de 1'500 fr.",
        "Entschädigung für das bundesgerichtliche Verfahren",
    ],
)
def test_costs_are_costs_whatever_the_phrase(context: str) -> None:
    assert amount_kind("awarded", context) == "costs"


@pytest.mark.parametrize(
    "context",
    [
        # The audit (C7): « dépens » matched inside « dépenses »; ATF 142 IV
        # 163 CHF 165'996.10, ATF 143 IV 293, ATA/1096/2017.
        "Indemnité pour les dépenses de défense allouée après renvoi",
        "Indemnité pour dépenses de défense obligatoire",
        "Indemnité allouée pour les dépenses de défense",
        # Art. 429 CPP cited: an award to the acquitted, whatever costs the
        # head names.
        "Indemnité de procédure au sens de l'art. 429 al. 1 let. a CPP",
        "Entschädigung für das Berufungsverfahren (Art. 429 Abs. 1 lit. a "
        "StPO)",
    ],
)
def test_the_defence_expenses_of_the_acquitted_are_awarded(
    context: str,
) -> None:
    assert amount_kind("awarded", context) == "awarded"


def test_a_split_grouped_number_is_made_whole() -> None:
    text = "Une indemnité de 69 795 fr. est allouée, et 200 fr. de frais."
    money = money_values(text)
    assert money == {69795.0, 200.0}
    assert written_amount(795.0, money, text) == 69795.0
    assert written_amount(200.0, money, text) == 200.0
    assert written_amount(7777.0, money, text) is None


@pytest.mark.parametrize(
    ("amount", "text", "unit"),
    [
        # Review: 500 became 2'500 (costs) because 2500 % 1000 == 500.
        (
            500.0,
            "Les frais, arrêtés à CHF 2'500, sont mis à la charge de l'Etat. "
            "L'indemnité est fixée à CHF 9'000.",
            "total",
        ),
        # Review: a rate of 200 a day became the total of 27'200.
        (
            200.0,
            "Le Tribunal alloue 27 200 francs pour 136 jours de détention.",
            "per_day",
        ),
        (
            200.0,
            "Le Tribunal alloue 27'200 francs pour 136 jours de détention.",
            "total",
        ),
    ],
)
def test_an_amount_the_decision_does_not_write_is_never_invented(
    amount: float, text: str, unit: str
) -> None:
    assert written_amount(amount, money_values(text), text, unit=unit) is None


def test_the_reader_states_comparability_facts() -> None:
    data = validate_reading(
        {
            "holding": "Réduction du tort moral.",
            "facts": "Prévenue acquittée après 70 jours de détention.",
            "former_law": {"provision": "art. 429 CPP", "since": "2024"},
        },
        ["I1"],
    )
    assert data["facts"] == "Prévenue acquittée après 70 jours de détention."
    assert data["former_law"] == {
        "provision": "art. 429 CPP",
        "since": "2024-01-01",
    }
    assert (
        validate_reading({"holding": "x", "former_law": True}, [])[
            "former_law"
        ]
        is None
    )


CHANGE = RegimeChange("CPP", "2024-01-01", ("art. 429 al. 1 let. a",))


def test_former_law_names_the_provision_and_the_date() -> None:
    # G1/G2: blanket « ancien droit » flags named no provision.
    note = former_law_note(
        {"provision": "art. 429 al. 1 let. a CPP", "since": ""},
        [CHANGE],
        "fr",
    )
    assert note == "art. 429 al. 1 let. a CPP, modifié le 1.1.2024"


def test_a_decision_after_the_change_keeps_its_former_law_flag() -> None:
    # Review: a 2025 decision applying the former art. 429 (transitional
    # law, art. 453 CPP) lost its flag because of its date.
    note = former_law_note(
        {"provision": "art. 429 al. 1 let. a CPP", "since": "2024-01-01"},
        [CHANGE],
        "fr",
    )
    assert note == "art. 429 al. 1 let. a CPP, modifié le 1.1.2024"


@pytest.mark.parametrize(
    "former",
    [
        # Review: art. 431 al. 1 matched the listed « 429 al. 1 » by its
        # paragraph number. Moral damages did not change in 2024.
        {"provision": "art. 431 al. 1 CPP", "since": "2024-01-01"},
        # Another act altogether.
        {"provision": "art. 336c Abs. 1 OR", "since": ""},
        {"provision": "art. 429 CP", "since": ""},
        None,
    ],
)
def test_no_former_law_flag_without_a_changed_provision(
    former: dict[str, str] | None,
) -> None:
    assert former_law_note(former, [CHANGE], "fr") == ""


@pytest.mark.parametrize(
    "provision",
    [
        # Review 2: the former-law notations lost their flag.
        "aArt. 429 StPO",
        "Art. 429 aStPO",
        "art. 429 aCPP",
        "art. 429 vCPP",
        "art. 429 cpv. 1 lett. a vCPP",
    ],
)
def test_a_former_law_notation_keeps_its_flag(provision: str) -> None:
    note = former_law_note(
        {"provision": provision, "since": ""}, [CHANGE], "fr"
    )
    assert note == f"{provision}, modifié le 1.1.2024"


def test_a_change_without_provisions_flags_only_its_own_act() -> None:
    # Review 2: a CPP change listing no provision flagged art. 336c CO.
    change = RegimeChange("CPP", "2024-01-01", ())
    assert (
        former_law_note(
            {"provision": "art. 336c CO", "since": ""}, [change], "fr"
        )
        == ""
    )
    assert (
        former_law_note(
            {"provision": "art. 429 CPP", "since": ""}, [change], "fr"
        )
        == "art. 429 CPP, modifié le 1.1.2024"
    )


# The calculation --------------------------------------------------------------------

G1_QUESTION = (
    "Éventuelle indemnisation d'une personne qui a fait 4,5 mois de "
    "détention préventive à Genève : sur quelles bases, pour quels montants ?"
)
G2_QUESTION = (
    "Unser Mandant (Lagerist, 8 Dienstjahre, Monatslohn CHF 5'600) wurde am "
    "3. März fristlos entlassen, weil er am 12. Februar Arbeitszeiten falsch "
    "erfasst haben soll. Welche Ansprüche hat er?"
)


def _component(
    quantity: float,
    rate: float,
    *,
    unit: str = "day",
    high: float | None = None,
    rate_ids: list[str] | None = None,
    ids: list[str] | None = None,
) -> dict[str, Any]:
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
        "low": None,
        "high": None,
        "citations": ids or [],
    }


def _calc_memo(
    components: list[dict[str, Any]], short_answer: str = ""
) -> dict[str, Any]:
    return {
        "short_answer": short_answer,
        "amounts": {
            "calculation": {
                "text": "",
                "components": components,
                "low": None,
                "high": None,
                "currency": "CHF",
                "interest": "",
                "citations": [],
            }
        },
    }


def test_g1_detention_is_computed_from_the_question() -> None:
    # G1: « 4,5 mois » is about 137 days; 200 fr. per day is in the
    # verified extract of the decision cited: about CHF 27'400.
    memo = _calc_memo([_component(137, 200, rate_ids=["S3"])])
    warnings: list[str] = []
    determined = check_calculation(
        memo,
        CalculationSources(
            {"S3": ["CHF 200 par jour pour les six premiers mois"]},
            G1_QUESTION,
        ),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is True
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert 27400.0 in determined
    assert warnings == []


# Research 45: CHF 200 cited to a judgment that quashed such awards, CHF 150
# worked out from a cantonal total (75'300 / 502 days); « 200 fr. par jour »
# is in the verified points of ATF 143 IV 339 [S12] and 149 IV 289 [S1].
R45_SOURCES = {
    "S5": [
        "Les indemnités intégrales allouées par la cour cantonale sont "
        "annulées."
    ],
    "S12": [
        "Selon la jurisprudence, un montant de 200 fr. par jour en cas de "
        "détention injustifiée de courte durée constitue une indemnité "
        "appropriée."
    ],
    "S1": [
        "En cas de détention excessive, le montant de référence "
        "correspondant à 200 fr. par jour peut être relativisé."
    ],
    "S15": ["Ce montant peut être graduellement réduit jusqu'à CHF 100."],
}


def _r45(rate: float = 200) -> dict[str, Any]:
    component = _component(137, rate, rate_ids=["S5"], ids=["L4", "S5", "S15"])
    component["low_rate"] = {
        "amount": 150,
        "currency": "CHF",
        "unit": "per_day",
        "citations": ["S15"],
    }
    memo = _calc_memo(
        [component],
        short_answer="Le tort moral se situe entre CHF 20'550 et 27'400 "
        "[S12].",
    )
    memo["amounts"]["calculation"]["citations"] = ["S15", "S5", "S12", "S1"]
    return memo


def test_a_rate_is_cited_to_the_cited_source_that_writes_it() -> None:
    memo = _r45()
    warnings: list[tuple[str, dict[str, Any]]] = []
    check_calculation(
        memo,
        CalculationSources(R45_SOURCES, G1_QUESTION),
        lambda key, **values: warnings.append((key, values)),
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    component = calculation["components"][0]
    assert calculation["determined"] is True
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert component["rate"]["citations"] == ["S12", "S1"]
    assert component["low_rate"] is None
    assert "[montant à chiffrer]" not in memo["short_answer"]
    assert "27'400" in memo["short_answer"]
    assert "20'550" not in memo["short_answer"]
    assert (
        "warn.calculation_rate_recited",
        {"rate": "CHF 200", "sources": "[S12], [S1]"},
    ) in warnings
    assert (
        "warn.calculation_low_rate_dropped",
        {"rate": "CHF 150"},
    ) in warnings
    for key, _ in warnings:
        assert t(key, "fr") and t(key, "de") and t(key, "it")


def test_a_rate_no_cited_source_writes_leaves_the_amount_open() -> None:
    memo = _r45(rate=180)
    check_calculation(
        memo,
        CalculationSources(R45_SOURCES, G1_QUESTION),
        lambda key, **values: None,
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is False
    assert calculation["reason"] == t("calculation.no_rate", "fr")


def _r47(rate: float = 233.33) -> dict[str, Any]:
    # Research 47: the writer worked out 233.33 fr. per day, cited to S15,
    # which no source writes; the calculation was rejected and the memo
    # read « [montant à chiffrer] » four times.
    component = _component(137, rate, rate_ids=["S15"], ids=["L4", "S15"])
    component["label"] = "Tort moral"
    component["basis"] = "art. 429 al. 1 let. c CPP"
    memo = _calc_memo(
        [component],
        short_answer="Le tort moral peut être estimé à CHF 31'967, soit "
        "CHF 233.33 par jour [S15].",
    )
    calculation = memo["amounts"]["calculation"]
    calculation.update(
        text="137 jours x CHF 233.33 = CHF 31'967 [S15].",
        low=31967,
        high=31967,
        citations=["S15"],
    )
    return memo


def _r47_sources(*rates: DailyRate) -> CalculationSources:
    return CalculationSources(
        {
            "S15": [
                "Ce montant peut être graduellement réduit jusqu'à CHF 100."
            ]
        },
        G1_QUESTION,
        daily_rates=rates,
    )


C_BASIS = basis_key("art. 429 al. 1 let. c CPP")


def test_a_rate_no_source_gives_is_replaced_by_the_reference_rate() -> None:
    memo = _r47()
    warnings: list[tuple[str, dict[str, Any]]] = []
    determined = check_calculation(
        memo,
        _r47_sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True),
            DailyRate("S7", 200, "CHF", C_BASIS, False),
            DailyRate("S15", 150, "CHF", C_BASIS, False),
            # Another basis (art. 431 CPP) is never the client's rate.
            DailyRate("S9", 50, "CHF", basis_key("art. 431 al. 1 CPP"), True),
            DailyRate("S9", 50, "CHF", basis_key("art. 431 al. 1 CPP"), True),
        ),
        lambda key, **values: warnings.append((key, values)),
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    component = calculation["components"][0]
    assert calculation["determined"] is True
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert component["rate"] == {
        "amount": 200,
        "currency": "CHF",
        "unit": "per_day",
        "citations": ["S3", "S7"],
    }
    assert component["citations"] == ["L4", "S15", "S3", "S7"]
    assert calculation["text"] == (
        "Tort moral : 137 jours \N{MULTIPLICATION SIGN} CHF 200 [S3] [S7] = "
        "CHF 27'400."
    )
    assert memo["short_answer"] == (
        "Le tort moral peut être estimé à CHF 27'400, soit CHF 200 par jour "
        "[S15]."
    )
    assert 27400 in determined
    assert (
        "warn.calculation_rate_replaced",
        {
            "rate": "CHF 233.33",
            "reference": "CHF 200",
            "sources": "[S3], [S7]",
        },
    ) in warnings
    for key, _ in warnings:
        assert t(key, "fr") and t(key, "de") and t(key, "it") and t(key, "en")


def _r53() -> dict[str, Any]:
    # Research 53: the writer took CHF 200 a day, the reference rate for a
    # short detention, cited to S3, for the client's 137 days.
    component = _component(137, 200, rate_ids=["S3"], ids=["L4", "S3"])
    component["label"] = "Tort moral"
    component["basis"] = "art. 429 al. 1 let. c CPP"
    memo = _calc_memo(
        [component],
        short_answer="Le tort moral peut être estimé à CHF 27'400 avant "
        "réduction [S3]. La réduction pour plusieurs mois de détention "
        "reste à apprécier.",
    )
    memo["amounts"]["calculation"].update(
        text="137 jours x CHF 200 = CHF 27'400 [S3].",
        low=27400,
        high=27400,
        citations=["S3"],
    )
    return memo


R53_RATES = (
    DailyRate("S3", 200, "CHF", C_BASIS, True, 2),
    DailyRate("S5", 100, "CHF", C_BASIS, True, 76),
    DailyRate("S9", 100, "CHF", C_BASIS, False, 180),
    # Not comparable: 373 days, 27 days, or no days told.
    DailyRate("S11", 160, "CHF", C_BASIS, True, 373),
    DailyRate("S12", 35, "CHF", C_BASIS, True, 27),
    DailyRate("S13", 25, "CHF", C_BASIS, True),
    # Comparable, on art. 431 al. 1 CPP, a basis of the same rate, but
    # below half the reference of CHF 200 (the conditions of detention):
    # never the low end.
    DailyRate("S14", 50, "CHF", basis_key("art. 431 al. 1 CPP"), True, 140),
)


def test_one_rate_becomes_a_range_down_to_comparable_awards() -> None:
    memo = _r53()
    warnings: list[tuple[str, dict[str, Any]]] = []
    determined = check_calculation(
        memo,
        _r47_sources(*R53_RATES),
        lambda key, **values: warnings.append((key, values)),
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    component = calculation["components"][0]
    assert calculation["determined"] is True
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert component["low_rate"] == {
        "amount": 100,
        "currency": "CHF",
        "citations": ["S5", "S9"],
    }
    assert component["rate"]["amount"] == 200
    assert component["citations"] == ["L4", "S3", "S5", "S9"]
    assert calculation["text"] == (
        "Tort moral : 137 jours \N{MULTIPLICATION SIGN} CHF 100 \N{EN DASH} "
        "200 [S3] [S5] [S9] = CHF 13'700 \N{EN DASH} 27'400."
    )
    assert memo["short_answer"] == (
        "Le tort moral peut être estimé à CHF 27'400 avant réduction [S3]. "
        "Pour des durées comparables, la jurisprudence lue retient CHF 100 "
        "par jour [S5] [S9] : le montant se situe ainsi dans une "
        "fourchette de CHF 13'700 \N{EN DASH} 27'400. La réduction pour "
        "plusieurs mois de détention reste à apprécier."
    )
    assert {13700, 27400} <= determined
    assert (
        "warn.calculation_range_comparable",
        {"rate": "CHF 200", "low": "CHF 100", "sources": "[S5], [S9]"},
    ) in warnings
    for language in ("de", "it", "en"):
        assert t("calculation.range_note", language)


def test_no_comparable_award_keeps_the_single_rate() -> None:
    memo = _r53()
    check_calculation(
        memo,
        _r47_sources(*R53_RATES[:1], *R53_RATES[3:]),
        _no,
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert calculation["components"][0]["low_rate"] is None
    assert "fourchette" not in memo["short_answer"]


def test_a_comparable_award_above_the_rate_adds_no_range() -> None:
    memo = _r53()
    check_calculation(
        memo,
        _r47_sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 2),
            DailyRate("S5", 220, "CHF", C_BASIS, True, 120),
        ),
        _no,
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (27400, 27400)


def test_the_writers_own_lower_rate_is_kept() -> None:
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["low_rate"] = {
        "amount": 160,
        "currency": "CHF",
        "citations": ["S11"],
    }
    # Without S5 and S9: no award for a comparable duration below CHF 160.
    check_calculation(
        memo, _r47_sources(*R53_RATES[:1], *R53_RATES[3:]), _no, "fr"
    )
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (21920, 27400)
    assert component["low_rate"]["citations"] == ["S11"]


def test_the_writers_lower_rate_gives_way_to_a_lower_comparable_award() -> (
    None
):
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["low_rate"] = {
        "amount": 160,
        "currency": "CHF",
        "citations": ["S11"],
    }
    check_calculation(memo, _r47_sources(*R53_RATES), _no, "fr")
    calculation = memo["amounts"]["calculation"]
    # S5 and S9: CHF 100 a day for 76 and 180 days, comparable to 137.
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert component["low_rate"]["citations"] == ["S5", "S9"]


def test_comparable_awards_pool_the_bases_of_one_rate() -> None:
    # Art. 429 al. 1 let. c and 431 CPP give one rate; « art. 429 CPP » is
    # a less precise form of it; art. 429 al. 1 let. b (the loss of
    # earnings) is another basis. A base rate below half the reference
    # (CHF 90 of 200) is no low end.
    sources = _r47_sources(
        DailyRate("S5", 120, "CHF", basis_key("art. 429 CPP"), True, 100),
        DailyRate("S6", 90, "CHF", "", True, 100),
        DailyRate(
            "S7", 110, "CHF", basis_key("art. 429 al. 1 let. b CPP"), True, 100
        ),
    )
    assert comparable_low_rate(
        "art. 429 al. 1 let. c CPP", 137, 200, sources, "CHF"
    ) == (120, ["S5"])
    assert comparable_low_rate(
        "art. 431 al. 1 CPP", 137, 200, sources, "CHF"
    ) == (120, ["S5"])
    # Measured against CHF 160, CHF 90 is more than half the reference.
    assert comparable_low_rate(
        "art. 429 al. 1 let. c CPP", 137, 160, sources, "CHF"
    ) == (90, ["S6"])
    assert comparable_low_rate("", 137, 200, _r47_sources(), "CHF") is None


def test_an_award_on_the_basis_for_too_few_days_does_not_hide_others() -> None:
    # Research 61: the only award on art. 429 al. 1 let. c CPP was for 24
    # days; a decision of no stated basis allowed CHF 26'100 for 171 days.
    sources = _r47_sources(
        DailyRate("S13", 233.33, "CHF", basis_key(C_BASIS), False, 24),
        DailyRate("S4", 200, "CHF", basis_key("art. 431 al. 2 CPP"), True, 24),
        DailyRate("S12", 152.63, "CHF", "", False, 171),
    )
    assert comparable_low_rate(C_BASIS, 137, 200, sources, "CHF") == (
        152.63,
        ["S12"],
    )


def test_a_decision_counts_for_its_base_rate_not_its_reduced_one() -> None:
    # Research 62: ACPR/434/2014 set CHF 100 a day as its base rate for 123
    # days, then allowed CHF 30 (no ties to Switzerland), CHF 3'690 in all.
    sources = _r47_sources(
        DailyRate("S2", 30, "CHF", basis_key(C_BASIS), False, 123),
        DailyRate("S2", 30, "CHF", basis_key(C_BASIS), True, 123, True),
        DailyRate("S2", 100, "CHF", basis_key(C_BASIS), True, 123),
        DailyRate("S1", 152.63, "CHF", "", False, 171),
    )
    assert comparable_low_rate(C_BASIS, 137, 200, sources, "CHF") == (
        100,
        ["S2"],
    )


def test_a_cited_decisions_implied_daily_rate_is_written() -> None:
    # The brief's comparables give « implied CHF 233.33 per day » for a
    # total S15 awarded over its days: the writer may use it.
    memo = _r47()
    check_calculation(
        memo,
        _r47_sources(DailyRate("S15", 233.33, "CHF", C_BASIS, False)),
        _no,
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is True
    assert calculation["components"][0]["rate"]["citations"] == ["S15"]
    assert calculation["low"] == pytest.approx(31966.21)


def test_a_rate_only_an_uncited_decision_awards_is_cited_to_it() -> None:
    memo = _r47(rate=200)
    warnings: list[str] = []
    check_calculation(
        memo,
        _r47_sources(DailyRate("S3", 200, "CHF", C_BASIS, True)),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is True
    assert calculation["components"][0]["rate"]["citations"] == ["S3"]
    assert "warn.calculation_rate_recited" in warnings


@pytest.mark.parametrize(
    "rates",
    [
        # No rate on the line's basis, and the rates written per day
        # disagree: nothing tells which applies.
        (
            DailyRate("S9", 50, "CHF", basis_key("art. 431 CPP"), True),
            DailyRate("S2", 200, "CHF", "", True),
            DailyRate("S4", 100, "CHF", "", True),
        ),
        (),
    ],
)
def test_without_a_reference_rate_the_amount_stays_open(
    rates: tuple[DailyRate, ...],
) -> None:
    memo = _r47()
    check_calculation(memo, _r47_sources(*rates), _no, "fr")
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is False
    assert calculation["reason"] == t("calculation.no_rate", "fr")


def test_the_reference_rate_breaks_ties_by_rates_stated_per_day() -> None:
    sources = _r47_sources(
        DailyRate("S7", 150, "CHF", C_BASIS, False),
        DailyRate("S3", 200, "CHF", C_BASIS, True),
    )
    assert reference_rate("art. 429 al. 1 let. c CPP", sources, "CHF") == (
        200,
        ["S3"],
    )
    # An award under the same article, its basis less precise.
    article = _r47_sources(
        DailyRate("S7", 200, "CHF", basis_key("art. 429 CPP"), True),
        DailyRate("S9", 50, "CHF", basis_key("art. 431 al. 1 CPP"), True),
    )
    assert reference_rate("art. 429 al. 1 let. c CPP", article, "CHF") == (
        200,
        ["S7"],
    )
    # Without an award on its basis, one rate the decisions write per day.
    written = _r47_sources(
        DailyRate("S1", 200, "CHF", "", True),
        DailyRate("S12", 200, "CHF", "", True),
    )
    assert reference_rate("art. 429 CPP", written, "CHF") == (
        200,
        ["S1", "S12"],
    )


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("un montant de 200 fr. par jour", {200}),
        ("Genugtuung von Fr. 200.-- pro Tag", {200}),
        ("CHF 200 al giorno", {200}),
        ("CHF 100 to 200 per day", {100, 200}),
        ("une indemnité de CHF 27'400", set()),
    ],
)
def test_sums_written_per_day(text: str, values: set[float]) -> None:
    assert per_day_values(text) == values


G2_SOURCES = {
    "L1": [
        "Kündigungsfrist von zwei Monaten im zweiten bis neunten Dienstjahr"
    ],
    "L2": [
        "diese Entschädigung darf jedoch den Lohn des Arbeitnehmers für "
        "sechs Monate nicht übersteigen"
    ],
}
CEILING_DE = "Entschädigung, höchstens sechs Monatslöhne (Art. 337c Abs. 3 OR)"


def _g2(wage_months: float, sources: dict[str, list[str]]) -> dict[str, Any]:
    indemnity = _component(0, 5600, unit="month", high=6, ids=["L2"])
    indemnity["label"] = CEILING_DE
    memo = _calc_memo(
        [_component(wage_months, 5600, unit="month", ids=["L1"]), indemnity]
    )
    check_calculation(
        memo,
        CalculationSources(sources, G2_QUESTION),
        lambda key, **values: None,
        "de",
    )
    calculation: dict[str, Any] = memo["amounts"]["calculation"]
    return calculation


def test_g2_wages_and_indemnity_in_months() -> None:
    # G2: the rest of March and two months of notice (art. 335c OR), and
    # an indemnity of at most six monthly wages (art. 337c al. 3 OR).
    calculation = _g2(2 + 28 / 31, G2_SOURCES)
    assert calculation["determined"] is True
    wages, indemnity = calculation["components"]
    assert wages["low"] == pytest.approx(16258, abs=1)
    assert (indemnity["low"], indemnity["high"]) == (0, 33600)
    assert calculation["low"] == pytest.approx(16258, abs=1)
    assert calculation["high"] == pytest.approx(49858, abs=1)


def test_g2_a_decisions_range_of_months_is_not_the_clients() -> None:
    # Follow-up of review 3: « zwei bis drei Monatslöhne » another
    # employee received bounded the client's indemnity.
    memo = _calc_memo([_component(2, 5600, unit="month", high=3, ids=["S1"])])
    check_calculation(
        memo,
        CalculationSources(
            {"S1": ["Die Entschädigung beträgt zwei bis drei Monatslöhne"]},
            G2_QUESTION,
        ),
        _no,
        "de",
    )
    assert memo["amounts"]["calculation"]["determined"] is False


@pytest.mark.parametrize("months", [3.4, 6.0, 2.5])
def test_g2_a_duration_nothing_states_is_undetermined(months: float) -> None:
    # Review: 6 months of wages (and 3.4) passed a relative tolerance and
    # sums of the quantities with themselves.
    calculation = _g2(months, G2_SOURCES)
    assert calculation["determined"] is False
    assert calculation["low"] is calculation["high"] is None


def test_g2_without_sources_the_months_are_undetermined() -> None:
    # Review: nothing but the sources states two months of notice.
    calculation = _g2(2 + 28 / 31, {"L1": [""], "L2": G2_SOURCES["L2"]})
    assert calculation["determined"] is False


def test_g1_twice_the_detention_is_undetermined() -> None:
    # Review: 274 days (twice the 4,5 months) passed as 137 + 137.
    memo = _calc_memo(
        [_component(274, 200, rate_ids=["S3"])],
        short_answer="Elle peut prétendre à CHF 54'800 [S3].",
    )
    check_calculation(
        memo,
        CalculationSources(
            {"S3": ["une indemnité de 200 fr. par jour de détention"]},
            G1_QUESTION,
        ),
        lambda key, **values: None,
        "fr",
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert "54'800" not in memo["short_answer"]


def test_a_rate_in_another_currency_is_not_the_rate() -> None:
    memo = _calc_memo([_component(137, 200, rate_ids=["S3"])])
    memo["amounts"]["calculation"]["components"][0]["rate"]["currency"] = "EUR"
    check_calculation(
        memo,
        CalculationSources({"S3": ["EUR 200 saisis"]}, G1_QUESTION),
        lambda key, **values: None,
        "fr",
    )
    assert memo["amounts"]["calculation"]["determined"] is False


def test_an_unsourced_rate_leaves_the_figure_undetermined() -> None:
    memo = _calc_memo(
        [_component(137, 250, rate_ids=["S3"])],
        short_answer="Droit à réparation [L1]. Comptez CHF 34'250 [S3].",
    )
    memo["amounts"]["calculation"]["high"] = 34250
    warnings: list[str] = []
    determined = check_calculation(
        memo,
        CalculationSources({"S3": ["200 fr. par jour"]}, G1_QUESTION),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    assert determined == set()
    assert calculation["determined"] is False
    assert calculation["low"] is calculation["high"] is None
    assert "taux retenu" in calculation["reason"]
    # The short answer never states a figure the engine could not check.
    assert "34'250" not in memo["short_answer"]
    assert memo["short_answer"].startswith("Droit à réparation [L1].")
    assert "Montant non déterminé" in memo["short_answer"]
    assert warnings == ["warn.calculation_undetermined"]


def _page_one(
    short_answer: str, figure: str, *, low: float | None = 27400
) -> dict[str, Any]:
    memo = _calc_memo(
        [_component(137, 200, rate_ids=["S3"])], short_answer=short_answer
    )
    component = memo["amounts"]["calculation"]["components"][0]
    component["low"] = component["high"] = low
    memo["assessment"] = {
        "scenarios": [
            {
                "id": "A",
                "condition": "Acquittement",
                "outcome": f"Tort moral d'environ CHF {figure} [S3].",
                "amount_range": f"CHF {figure}",
                "citations": ["S3"],
            }
        ],
        "chances": {"rating": "good", "reason": f"CHF {figure} probables."},
        "confidence": {"level": "medium", "reason": ""},
        "next_action": {
            "action": f"Réclamer CHF {figure}",
            "deadline": "",
            "citations": [],
        },
    }
    memo["next_steps"] = [{"action": f"Chiffrer CHF {figure}"}]
    memo["conclusions"] = [f"Allouer CHF {figure} à titre de tort moral."]
    return memo


def _page_one_texts(memo: dict[str, Any]) -> list[str]:
    assessment = memo["assessment"]
    scenario = assessment["scenarios"][0]
    return [
        memo["short_answer"],
        scenario["outcome"],
        scenario["amount_range"],
        assessment["chances"]["reason"],
        assessment["next_action"]["action"],
        memo["next_steps"][0]["action"],
        *memo["conclusions"],
    ]


@pytest.mark.parametrize(
    ("language", "short_answer", "figure", "low", "placeholder"),
    [
        # Review: with empty low and high, nothing was scrubbed.
        (
            "fr",
            "Le tort moral s'élève à CHF 27'400 [S3].",
            "27'400",
            None,
            "[montant à chiffrer]",
        ),
        (
            "de",
            "Die Genugtuung beträgt CHF 27'400 [S3].",
            "27'400",
            27400,
            "[Betrag zu beziffern]",
        ),
        # Review: Italian was not scrubbed.
        (
            "it",
            "L'indennità ammonta a CHF 27'400 [S3].",
            "27'400",
            27400,
            "[importo da quantificare]",
        ),
    ],
)
def test_an_undetermined_figure_leaves_page_one_and_the_conclusions(
    language: str,
    short_answer: str,
    figure: str,
    low: float | None,
    placeholder: str,
) -> None:
    memo = _page_one(short_answer, figure, low=low)
    check_calculation(
        memo,
        CalculationSources({"S3": ["sans taux"]}, G1_QUESTION),
        lambda key, **values: None,
        language,
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    texts = _page_one_texts(memo)
    assert not any(figure in text for text in texts)
    assert all(placeholder in text for text in texts)


def test_a_figure_in_words_leaves_page_one() -> None:
    memo = _page_one(
        "L'indemnité s'élève à environ 27 mille francs [S3].", "27'400"
    )
    check_calculation(
        memo,
        CalculationSources({"S3": ["sans taux"]}, G1_QUESTION),
        lambda key, **values: None,
        "fr",
    )
    assert "27 mille" not in memo["short_answer"]
    assert "[montant à chiffrer]" in memo["short_answer"]


def test_a_recomputed_total_replaces_the_written_one() -> None:
    # Review: the engine corrected the total but the old one stayed on
    # page 1 and in the calculation's text.
    memo = _page_one(
        "Le tort moral s'élève à CHF 30'000 (137 jours à CHF 200) [S3].",
        "30'000",
        low=30000,
    )
    calculation = memo["amounts"]["calculation"]
    calculation["text"] = "137 jours x CHF 200 = CHF 30'000 [S3]"
    calculation["low"] = calculation["high"] = 30000
    warnings: list[str] = []
    check_calculation(
        memo,
        CalculationSources({"S3": ["200 fr. par jour"]}, G1_QUESTION),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    assert calculation["determined"] is True
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    texts = [calculation["text"], *_page_one_texts(memo)]
    assert not any("30'000" in text for text in texts)
    assert all("27'400" in text for text in texts)
    assert "(137 jours à CHF 200)" in memo["short_answer"]
    assert warnings == ["warn.calculation_recomputed"]


def _no(key: str, **values: object) -> None:
    return None


def test_a_rounded_figure_goes_only_after_an_approximation_word() -> None:
    # Review 2: any figure within 5 % (15 % after « environ ») was blanked.
    memo = _page_one(
        "Le tort moral s'élève à environ CHF 27'000 [S3].", "27'000"
    )
    check_calculation(
        memo, CalculationSources({"S3": ["sans taux"]}, G1_QUESTION), _no, "fr"
    )
    scenario = memo["assessment"]["scenarios"][0]
    assert memo["short_answer"].startswith(
        "Le tort moral s'élève à [montant à chiffrer] [S3]."
    )
    assert (
        scenario["outcome"]
        == "Tort moral d'environ [montant à chiffrer] [S3]."
    )
    # Without an approximation word, 27'000 is not the figure 27'400.
    assert scenario["amount_range"] == "CHF 27'000"
    assert memo["conclusions"] == ["Allouer CHF 27'000 à titre de tort moral."]


@pytest.mark.parametrize(
    ("short_answer", "kept"),
    [
        # Review 2: a verified award of another decision, the defence fees
        # and a range of the case law were blanked with the proposed figure.
        (
            "Dans une affaire comparable, le Tribunal fédéral a alloué CHF "
            "27'000 pour 135 jours [S4]. Pour votre cliente, le tort moral "
            "serait de CHF 27'400 [S3].",
            "alloué CHF 27'000 pour 135 jours [S4]",
        ),
        (
            "Le tort moral serait de CHF 27'400 [S3]; les frais de défense, "
            "CHF 26'500, sont aussi dus [L2].",
            "CHF 26'500",
        ),
        (
            "Les frais de défense s'élèvent à environ CHF 24'000 [L2]. Le tort "
            "moral serait de CHF 27'400 [S3].",
            "environ CHF 24'000 [L2]",
        ),
        (
            "Le tort moral se situe entre CHF 20'000 et 30'000 selon la "
            "jurisprudence [S4]; pour la cliente, CHF 27'400 [S3].",
            "entre CHF 20'000 et 30'000",
        ),
        # The client's claim, a sum in another currency.
        (
            "La cliente réclame CHF 28'000 ; le tort moral serait de CHF "
            "27'400 [S3].",
            "réclame CHF 28'000",
        ),
        (
            "Elle a versé EUR 27'400 [S3]; le tort moral serait de CHF 27'400 "
            "[S3].",
            "EUR 27'400",
        ),
    ],
)
def test_an_undetermined_figure_leaves_the_other_figures(
    short_answer: str, kept: str
) -> None:
    memo = _calc_memo(
        [_component(137, 200, rate_ids=["S3"])], short_answer=short_answer
    )
    check_calculation(
        memo, CalculationSources({"S3": ["sans taux"]}, G1_QUESTION), _no, "fr"
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert kept in memo["short_answer"]
    assert "CHF 27'400" not in memo["short_answer"]
    assert "[montant à chiffrer]" in memo["short_answer"]


def test_the_placeholder_takes_the_dashes_after_the_figure() -> None:
    memo = _calc_memo(
        [_component(137, 200, rate_ids=["S3"])],
        short_answer="Le tort moral est de Fr. 27'400.-- [S3].",
    )
    check_calculation(
        memo, CalculationSources({"S3": ["sans taux"]}, G1_QUESTION), _no, "fr"
    )
    assert memo["short_answer"].startswith(
        "Le tort moral est de [montant à chiffrer] [S3]."
    )


@pytest.mark.parametrize(
    ("short_answer", "expected", "kept"),
    [
        # Review 2: the client's claim and another decision's award equal
        # to the wrong total became 27'400.
        (
            "La cliente réclame CHF 30'000 ; le tort moral serait de CHF "
            "30'000 [S3].",
            "La cliente réclame CHF 30'000 ; le tort moral serait de CHF "
            "27'400 [S3].",
            True,
        ),
        (
            "Dans l'ATF cité, CHF 30'000 ont été alloués [S4]. Le tort moral "
            "serait de CHF 30'000 [S3].",
            "Dans l'ATF cité, CHF 30'000 ont été alloués [S4]. Le tort moral "
            "serait de CHF 27'400 [S3].",
            True,
        ),
        # Review 2: a figure within 1 % of the wrong total was rewritten.
        (
            "Le tort moral serait de CHF 30'000 [S3], les frais de CHF 29'900.",
            "Le tort moral serait de CHF 27'400 [S3], les frais de CHF 29'900.",
            False,
        ),
        (
            "Saisie de EUR 30'000 [S3]. Le tort moral serait de CHF 30'000 [S3].",
            "Saisie de EUR 30'000 [S3]. Le tort moral serait de CHF 27'400 [S3].",
            False,
        ),
    ],
)
def test_a_recomputed_total_leaves_the_other_figures(
    short_answer: str, expected: str, kept: bool
) -> None:
    memo = _calc_memo(
        [_component(137, 200, rate_ids=["S3"])], short_answer=short_answer
    )
    memo["amounts"]["calculation"].update(low=30000, high=30000)
    warnings: list[str] = []
    check_calculation(
        memo,
        CalculationSources({"S3": ["200 fr. par jour"]}, G1_QUESTION),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    assert memo["short_answer"] == expected
    # A figure left as written that the calculation does not confirm is
    # counted.
    assert ("warn.calculation_figure_kept" in warnings) is kept


def test_a_wrong_range_is_rewritten_as_a_whole() -> None:
    # Review 2: « entre CHF 20'000 et 30'000 » became « entre CHF 13'700 et
    # 30'000 ».
    component = _component(137, 200, rate_ids=["S3"])
    component["low_rate"] = {
        "amount": 100,
        "currency": "CHF",
        "unit": "per_day",
        "citations": ["S3"],
    }
    component["low"], component["high"] = 20000, 30000
    memo = _calc_memo(
        [component],
        short_answer="Le tort moral se situe entre CHF 20'000 et 30'000 [S3].",
    )
    memo["amounts"]["calculation"].update(low=20000, high=30000)
    memo["assessment"] = {
        "scenarios": [
            {
                "id": "A",
                "condition": "Acquittement",
                "outcome": "",
                "amount_range": "CHF 20000 \N{EN DASH} 30000",
                "citations": [],
            }
        ]
    }
    check_calculation(
        memo,
        CalculationSources(
            {"S3": ["entre 100 fr. et 200 fr. par jour de détention"]},
            G1_QUESTION,
        ),
        _no,
        "fr",
    )
    assert memo["short_answer"] == (
        "Le tort moral se situe entre CHF 13'700 et 27'400 [S3]."
    )
    assert memo["assessment"]["scenarios"][0]["amount_range"] == (
        "CHF 13'700 \N{EN DASH} 27'400"
    )


@pytest.mark.parametrize(
    ("rate_text", "written", "expected"),
    [
        ("sans taux", "27'400", "[montant à chiffrer]"),
        ("200 fr. par jour", "30'000", "CHF 27'400"),
    ],
)
def test_the_amounts_section_follows_the_calculation(
    rate_text: str, written: str, expected: str
) -> None:
    # Review 2: amounts.summary and amounts.items kept the model's figure.
    memo = _calc_memo([_component(137, 200, rate_ids=["S3"])])
    memo["amounts"]["calculation"].update(
        low=float(written.replace("'", "")),
        high=float(written.replace("'", "")),
    )
    memo["amounts"]["summary"] = (
        f"Le tort moral est estimé à CHF {written} [S3]."
    )
    memo["amounts"]["items"] = [
        {
            "label": "Tort moral",
            "value": f"CHF {written}",
            "citations": ["S3"],
        },
        {
            "label": "Montant réclamé par la cliente",
            "value": f"CHF {written}",
            "citations": [],
        },
    ]
    check_calculation(
        memo, CalculationSources({"S3": [rate_text]}, G1_QUESTION), _no, "fr"
    )
    amounts = memo["amounts"]
    assert amounts["summary"] == f"Le tort moral est estimé à {expected} [S3]."
    assert amounts["items"][0]["value"] == expected
    # A claimed sum stays as written.
    assert amounts["items"][1]["value"] == f"CHF {written}"


def test_the_risks_and_the_steps_lose_an_undetermined_figure() -> None:
    # PR review: « Risque principal » and the deadline, trigger and
    # authority of the next steps are on page 1 too; review 4: the other
    # risks as well.
    memo = _calc_memo(
        [_component(137, 200, rate_ids=["S3"])],
        short_answer="Droit à une indemnité [L1].",
    )
    memo["risks"] = [
        "Le tort moral de CHF 27'400 peut être réduit.",
        "Autre risque : CHF 27'400.",
    ]
    memo["next_steps"] = [
        {
            "action": "Chiffrer l'indemnité",
            "deadline": "avant l'audience sur CHF 27'400",
            "trigger": "dès l'offre de CHF 27'400",
            "authority": "Ministère public (CHF 27'400)",
            "citations": [],
        }
    ]
    memo["assessment"] = {
        "next_action": {
            "action": "Chiffrer",
            "deadline": "CHF 27'400 d'ici au 30 juin",
            "citations": [],
        }
    }
    check_calculation(
        memo, CalculationSources({"S3": ["sans taux"]}, G1_QUESTION), _no, "fr"
    )
    assert memo["risks"] == [
        "Le tort moral de [montant à chiffrer] peut être réduit.",
        "Autre risque : [montant à chiffrer].",
    ]
    step = memo["next_steps"][0]
    for key in ("deadline", "trigger", "authority"):
        assert "27'400" not in step[key]
    assert "27'400" not in memo["assessment"]["next_action"]["deadline"]


ART_335C = (
    "1 Das Arbeitsverhältnis kann im ersten Dienstjahr beidseitig mit einer "
    "Kündigungsfrist von einem Monat, im zweiten bis und mit dem neunten "
    "Dienstjahr mit einer Frist von zwei Monaten und nachher mit einer Frist "
    "von drei Monaten je auf das Ende eines Monats gekündigt werden."
)
ART_337C = (
    "3 Der Richter kann den Arbeitgeber verpflichten, dem Arbeitnehmer eine "
    "Entschädigung zu bezahlen, die er nach freiem Ermessen unter Würdigung "
    "aller Umstände festlegt; diese Entschädigung darf jedoch den Lohn des "
    "Arbeitnehmers für sechs Monate nicht übersteigen."
)


def test_a_determined_line_keeps_its_figure_when_another_fails() -> None:
    # Review 2 (G2): « CHF 5'600 x zwei = CHF 11'200 » was blanked because
    # the indemnity line could not be checked.
    wages = _component(2, 5600, unit="month", ids=["L1"])
    indemnity = _component(1, 5600, unit="month", high=6, ids=["L2"])
    memo = _calc_memo(
        [wages, indemnity],
        short_answer=(
            "Lohnersatz CHF 5'600 \N{MULTIPLICATION SIGN} zwei = CHF 11'200 [L1]; "
            "Entschädigung "
            "CHF 0\N{EN DASH}33'600 [L2]; insgesamt CHF 44'800."
        ),
    )
    memo["amounts"]["calculation"].update(low=16800, high=44800)
    determined = check_calculation(
        memo,
        CalculationSources({"L1": [ART_335C], "L2": [ART_337C]}, G2_QUESTION),
        _no,
        "de",
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert (wages["low"], wages["high"]) == (11200, 11200)
    assert indemnity["low"] is indemnity["high"] is None
    assert memo["short_answer"].startswith(
        "Lohnersatz CHF 5'600 \N{MULTIPLICATION SIGN} zwei = CHF 11'200 [L1]; "
        "Entschädigung "
        "[Betrag zu beziffern] [L2]; insgesamt [Betrag zu beziffern]."
    )
    assert 11200.0 in determined


def test_a_statutory_bound_and_zero_end_a_range() -> None:
    # Review 2: « 0 bis 6 Monatslöhne » (art. 337c al. 3 OR) was
    # undetermined; six months alone passed. The statute's maximum ends the
    # range only when the line says it is a ceiling.
    for low, high, label, determined in (
        (0, 6, CEILING_DE, True),
        (0, 6, "Entschädigung (Art. 337c Abs. 3 OR)", False),
        (6, None, CEILING_DE, False),
        (1, 6, CEILING_DE, False),
    ):
        component = _component(low, 5600, unit="month", high=high, ids=["L2"])
        component["label"] = label
        memo = _calc_memo([component])
        check_calculation(
            memo,
            CalculationSources({"L2": [ART_337C]}, G2_QUESTION),
            _no,
            "de",
        )
        assert memo["amounts"]["calculation"]["determined"] is determined


@pytest.mark.parametrize(
    "label", [CEILING_DE, "Zusätzliche Entschädigung (Art. 337c Abs. 3 OR)"]
)
def test_a_line_giving_only_its_maximum_is_a_ceiling_from_zero(
    label: str,
) -> None:
    # The audit (C6), rep36/G2 (production): the indemnity written as
    # « quantity »: null, « quantity_high »: 6 was undetermined, and the
    # short answer read « höchstens [Betrag zu beziffern] ».
    wages = _component(2, 5600, unit="month", ids=["L1"])
    indemnity = _component(0, 5600, unit="month", high=6, ids=["L2"])
    indemnity.update(quantity=None, label=label)
    memo = _calc_memo(
        [wages, indemnity],
        short_answer=(
            "Lohnersatz CHF 11'200 [L1]; die zusätzliche Entschädigung "
            "beträgt höchstens CHF 33'600 [L2]."
        ),
    )
    check_calculation(
        memo,
        CalculationSources({"L1": [ART_335C], "L2": [ART_337C]}, G2_QUESTION),
        _no,
        "de",
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is True
    assert indemnity["quantity"] == 0
    assert (indemnity["low"], indemnity["high"]) == (0, 33600)
    assert (calculation["low"], calculation["high"]) == (11200, 44800)
    assert "höchstens CHF 33'600 [L2]" in memo["short_answer"]


def test_only_the_lines_own_citations_ground_its_quantity() -> None:
    # Review 2: six months of wages passed because the calculation cited
    # art. 337c OR (its « sechs Monate » is the indemnity's bound).
    memo = _calc_memo(
        [_component(6, 5600, unit="month", ids=["L1"])],
        short_answer="Lohnersatz CHF 33'600 [L1] [L2].",
    )
    memo["amounts"]["calculation"]["citations"] = ["L1", "L2"]
    check_calculation(
        memo,
        CalculationSources({"L1": [ART_335C], "L2": [ART_337C]}, G2_QUESTION),
        _no,
        "de",
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert "33'600" not in memo["short_answer"]


def test_a_decisions_own_duration_is_not_the_clients() -> None:
    # Review 2: the 274 days another person spent in detention [S4] passed
    # as the client's.
    memo = _calc_memo(
        [_component(274, 200, rate_ids=["S3"], ids=["S4"])],
        short_answer="Elle peut obtenir CHF 54'800 [S4].",
    )
    warnings: list[str] = []
    check_calculation(
        memo,
        CalculationSources(
            {
                "S3": ["200 fr. par jour de détention"],
                "S4": ["CHF 54800 — tort moral pour 274 jours de détention"],
            },
            G1_QUESTION,
        ),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    # Review 3: S4's own award is not the client's figure; it leaves page
    # 1 although S4 writes it.
    assert memo["short_answer"].startswith(
        "Elle peut obtenir [montant à chiffrer] [S4]."
    )
    assert "warn.calculation_figure_kept" not in warnings


@pytest.mark.parametrize("months", [1 + 28 / 31, 1.0])
def test_a_notice_period_in_words_is_read(months: float) -> None:
    # Review 2: « einem Monat » (art. 335c al. 1 OR) was not read.
    memo = _calc_memo([_component(months, 5600, unit="month", ids=["L1"])])
    check_calculation(
        memo,
        CalculationSources(
            {"L1": [ART_335C]},
            "Mein Mandant (im ersten Dienstjahr, Monatslohn CHF 5'600) wurde "
            "am 3. März fristlos entlassen.",
        ),
        _no,
        "de",
    )
    assert memo["amounts"]["calculation"]["determined"] is True


@pytest.mark.parametrize(
    ("question", "written"),
    [
        # Review 2: a salary written without a currency was no rate.
        ("Monatslohn 5'600, fristlos entlassen.", True),
        ("salaire mensuel de 5'600.-, licencié le 3 mars.", True),
        ("stipendio mensile di 5'600", True),
        ("Lohn: 5600.\N{EN DASH} netto", True),
        # The question names another currency: the salary may be in it.
        ("Monatslohn 5'600, Bonus EUR 1'000.", False),
    ],
)
def test_a_salary_without_its_currency_is_a_rate(
    question: str, written: bool
) -> None:
    rate = {"amount": 5600, "currency": "CHF", "citations": []}
    assert (
        _rate_ok(rate, [], CalculationSources({}, question), "CHF") is written
    )
    assert 5600.0 in salary_values(question)


def test_dates_of_the_question_give_days_and_parts_of_a_month() -> None:
    # « am 3. März » … « am 12. Februar »: 19 days in a common year, 20 in
    # a leap year, one more counting both days.
    assert date_day_spans(G2_QUESTION) == {19.0, 20.0, 21.0}
    assert month_fractions("am 3. März") == {
        round(28 / 31, 4),
        round(29 / 31, 4),
    }


@pytest.mark.parametrize(
    ("text", "days"),
    [
        # Review: the years were ignored (230 days, not 137).
        (
            "Détention provisoire du 15 novembre 2023 au 30 mars 2024.",
            {136.0, 137.0},
        ),
        ("vom 1. März 2023 bis 1. März 2024", {366.0, 367.0}),
        ("du 15.11.2023 au 30.3.2024", {136.0, 137.0}),
    ],
)
def test_dates_with_years_give_their_span(text: str, days: set[float]) -> None:
    assert date_day_spans(text) == days


def test_the_question_dates_keep_their_years() -> None:
    assert question_dates("du 15 novembre 2023 au 30 mars 2024") == [
        (15, 11, 2023),
        (30, 3, 2024),
    ]


def test_a_span_with_years_determines_the_detention() -> None:
    question = (
        "Ma cliente a été détenue du 15 novembre 2023 au 30 mars 2024, puis "
        "acquittée. Quelle indemnité ?"
    )
    for days, determined in ((137, True), (230, False)):
        memo = _calc_memo([_component(days, 200, rate_ids=["S3"])])
        check_calculation(
            memo,
            CalculationSources({"S3": ["200 fr. par jour"]}, question),
            lambda key, **values: None,
            "fr",
        )
        assert memo["amounts"]["calculation"]["determined"] is determined


@pytest.mark.parametrize(
    "key",
    ["calculation.no_rate", "calculation.no_days", "calculation.incomplete"],
)
def test_german_reasons_start_with_a_capital(key: str) -> None:
    # « Betrag nicht bestimmt: Der angenommene Ansatz … »
    assert t(key, "de")[0].isupper()


# Stance, triggers, confidence, ids ------------------------------------------------


def test_one_stance_is_reported_never_deleted() -> None:
    # Review: the argument citing an adverse decision on the client's side
    # was deleted, with the other decisions it cited; a mixed decision
    # (principle for, reduction against) lost a correct argument.
    memo = {
        "case_law": [
            {"id": "S1", "stance": "adverse", "citation": "ATF 1"},
            {"id": "S2", "stance": "mixed", "citation": "ATF 2"},
            {"id": "S3", "stance": "neutral", "citation": "ATF 3"},
        ],
        "arguments": {
            "for": [
                {"text": "Le principe [S1] et le taux [S2].", "citations": []},
                {"text": "La règle [S3].", "citations": ["S3"]},
            ],
            "against": [
                {"text": "Contre [S1].", "citations": ["S1"]},
                {"text": "Réduction [S2] [S3].", "citations": ["S2", "S3"]},
            ],
        },
    }
    before = copy.deepcopy(memo)
    warned: list[dict[str, Any]] = []
    one_stance(memo, lambda key, **values: warned.append(values))
    assert memo == before
    assert warned == [{"decision": "ATF 1"}]


def test_a_deadline_without_its_trigger_says_so() -> None:
    memo = {
        "next_steps": [
            {"action": "Recours", "deadline": "10 jours", "trigger": ""},
            {"action": "Pièces", "deadline": "", "trigger": ""},
        ],
        "procedure": [{"step": "Ancien format", "deadline": "30 jours"}],
    }
    complete_triggers(memo, "fr")
    assert memo["next_steps"][0]["trigger"] == "point de départ à confirmer"
    assert memo["next_steps"][1]["trigger"] == ""
    assert "trigger" not in memo["procedure"][0]


def test_the_writer_keeps_open_points_and_unsourced_steps_apart() -> None:
    """Open points go to « À compléter » or the gaps, advice to the next
    steps, and a step no statute governs leaves the procedure: in G1 run 51
    they made 10 sentences without a source."""
    text = " ".join(WRITING_SYSTEM.split())
    assert (
        'is written once, as a question in "to_complete" or a gap in '
        '"gaps", not as a sentence of the analysis'
    ) in text
    assert "each step citing the statute that governs it" in text
    assert (
        "A step no listed statute governs (an application whose conditions "
        "and time limit the brief does not give) is not a procedure step"
    ) in text
    assert "the risk and its mitigation with the marker" in text
    # German advice in the analyses made G5's 18 (candidate G).
    assert "« … sind zu belegen », « … ist zu klären »" in text
    assert "a rule on who must prove what stays in the analysis" in text


def test_an_urgency_is_no_deadline() -> None:
    """A « deadline » that only says to act at once sets no time limit: it
    joins the action, and no event to confirm is added (candidate F, G2
    and G8)."""
    memo = {
        "next_steps": [
            {
                "action": "Beweise sichern",
                "deadline": "Keine konkrete Frist aus den vorliegenden "
                "Quellen; umgehend handeln.",
                "deadline_short": "",
                "trigger": "",
            },
            {
                "action": "Recours",
                "deadline": "Délai fixé par l'autorité",
                "trigger": "",
            },
            {
                "action": "Réclamation",
                "deadline": "Sans attendre",
                "trigger": "dès la notification",
            },
            {
                "action": "Appel",
                "deadline": "10 jours, sans attendre",
                "trigger": "",
            },
        ],
        "procedure": [
            {
                "step": "Pièces",
                "details": "Réunir les justificatifs.",
                "deadline": "Sans attendre",
                "trigger": "",
            }
        ],
    }
    complete_triggers(memo, "fr")
    first, authority, given, figure = memo["next_steps"]
    assert first["deadline"] == first["deadline_short"] == ""
    assert first["trigger"] == ""
    assert first["action"] == (
        "Beweise sichern (Keine konkrete Frist aus den vorliegenden "
        "Quellen; umgehend handeln)"
    )
    # A time limit the authority sets still runs from an event.
    assert authority["trigger"] == "point de départ à confirmer"
    # The writer's own trigger, and a figure, keep the deadline.
    assert given["deadline"] == "Sans attendre"
    assert figure["trigger"] == "point de départ à confirmer"
    step = memo["procedure"][0]
    assert step["deadline"] == ""
    assert step["details"] == "Réunir les justificatifs. (Sans attendre)"


def _supported_memo(
    relevances: list[str], *, year: int, canton: str = "GE"
) -> dict[str, Any]:
    """One issue per relevance, each citing a decision of its own."""
    return {
        "assessment": {"confidence": {"level": "medium", "reason": "Reste."}},
        "issues": [
            {
                "question": f"Question {n} ?",
                "confidence": "medium",
                "citations": [f"S{n}"] if relevance else ["L1"],
            }
            for n, relevance in enumerate(relevances, start=1)
        ],
        "case_law": [
            {
                "id": f"S{n}",
                "level": "cantonal",
                "canton": canton,
                "decision_date": f"{year}-12-31",
                "relevance_level": relevance,
            }
            for n, relevance in enumerate(relevances, start=1)
            if relevance
        ],
    }


@pytest.mark.parametrize(
    ("relevances", "age", "canton", "level"),
    [
        (["high", "high", "medium"], 1, "GE", "high"),
        # Old practice, another canton's courts only, or half the issues.
        (["high", "high", "medium"], 15, "GE", "medium"),
        (["high", "high", "medium"], 1, "VD", "medium"),
        (["high", "medium"], 1, "GE", "medium"),
        # A statute alone, or a decision on another point, for most issues.
        (["high", "", "medium", ""], 1, "GE", "low"),
        ([], 1, "GE", "low"),
    ],
)
def test_the_reliability_is_counted_from_the_sources(
    relevances: list[str], age: int, canton: str, level: str
) -> None:
    memo = _supported_memo(
        relevances, year=date.today().year - age, canton=canton
    )
    settle_confidence(memo, "GE", "fr")
    assert memo["assessment"]["confidence"]["level"] == level


def test_the_reliability_says_what_it_rests_on() -> None:
    memo = _supported_memo(["high", "medium"], year=date.today().year - 1)
    settle_confidence(memo, "GE", "fr")
    assert [i["confidence"] for i in memo["issues"]] == ["high", "medium"]
    reason = memo["assessment"]["confidence"]["reason"]
    assert reason == (
        "Questions appuyées par une décision directement pertinente : 1 sur "
        "2. Décisions lues des tribunaux du for (Genève) : 2, la plus "
        f"récente de {date.today().year - 1}. À consolider : Question 2. "
        "Reste."
    )
    # Settled twice, it says it once.
    settle_confidence(memo, "GE", "fr")
    assert memo["assessment"]["confidence"]["reason"] == reason


def test_an_issue_a_check_lowered_stays_low() -> None:
    memo = _supported_memo(["high"], year=date.today().year)
    memo["issues"][0]["confidence"] = "low"
    settle_confidence(memo, "", "fr")
    assert memo["issues"][0]["confidence"] == "low"


def test_the_chances_are_rated_per_scenario() -> None:
    def assess(chances: str, *ratings: str) -> dict[str, Any]:
        return _assessment(
            {
                "chances": {"rating": chances, "reason": "r"},
                "scenarios": [
                    {"id": "A", "outcome": "o", "rating": r} for r in ratings
                ],
            }
        )

    mixed = assess("uncertain", "good", "poor", "n'importe quoi")
    assert [s["rating"] for s in mixed["scenarios"]] == ["good", "poor", ""]
    assert mixed["chances"]["rating"] == "uncertain"
    # Good on every branch is good, whatever the writer's caution.
    assert assess("uncertain", "good", "good")["chances"]["rating"] == "good"
    assert assess("", "good", "")["chances"]["rating"] == "uncertain"


def test_issue_ids_become_the_issue_question() -> None:
    texts = ["Voir I2 ci-dessous.", "Le montant (I1, I3) est dû."]

    def field(index: int) -> tuple[Any, Any]:
        def put(value: str) -> None:
            texts[index] = value

        return (lambda: texts[index]), put

    scrub_issue_ids(
        [field(0), field(1)], {"I2": "Montant du tort moral ?"}, "fr"
    )
    assert texts == [
        "Voir « Montant du tort moral » ci-dessous.",
        "Le montant est dû.",
    ]


# Case law removed only where it is claimed ----------------------------------------


def test_statute_backed_procedure_is_kept_without_decisions() -> None:
    # G1: procedural sentences backed by the CPP were deleted « faute de
    # décision » because they name the Chambre pénale de recours.
    log = _Log("fr")
    text = (
        "Le recours à la Chambre pénale de recours est ouvert dans les "
        "10 jours (art. 396 al. 1 CPP). La jurisprudence du Tribunal "
        "fédéral alloue 200 fr. par jour."
    )
    kept = remove_case_law_sentences(text, log)
    assert kept.startswith("Le recours à la Chambre pénale de recours")
    assert "jurisprudence" not in kept
    assert (
        remove_case_law_sentences(
            "Le Tribunal cantonal statue sur le recours.",
            log,
            statute_backed=True,
        )
        == "Le Tribunal cantonal statue sur le recours."
    )


@pytest.mark.parametrize(
    "sentence",
    [
        # Review: claims from memory were kept because they cite an article.
        "Le Tribunal fédéral alloue en règle générale 200 fr. par jour de "
        "détention injustifiée (art. 429 al. 1 let. c CPP).",
        "Selon le Tribunal fédéral, la demande d'indemnité est perdue si elle "
        "n'est pas présentée avant la clôture (art. 429 al. 2 CPP).",
        "Das Bundesgericht spricht bei Untersuchungshaft in der Regel CHF 200 "
        "pro Tag zu (Art. 429 Abs. 1 lit. c StPO).",
        "Il Tribunale federale riconosce di regola fr. 200 al giorno "
        "(art. 429 cpv. 1 lett. c CPP).",
        "Le Tribunal fédéral a jugé que l'art. 429 CPP s'applique.",
        "In der Regel spricht das Bundesgericht CHF 200 pro Tag zu "
        "(Art. 429 StPO).",
        "Comme l'admet le Tribunal fédéral, le délai court dès la "
        "notification (art. 100 LTF).",
        # A statute, a court, nothing about procedure or time limits.
        "Le Tribunal fédéral fixe le montant en équité (art. 49 CO).",
        # Review 2: generic courts, and a statute's [L#] marker alone.
        "En règle générale, les tribunaux allouent 200 fr. par jour "
        "(art. 429 CPP).",
        "Die Gerichte sprechen praxisgemäss Fr. 200.-- pro Tag zu "
        "(Art. 429 StPO).",
        "Les juges retiennent habituellement un montant de 200 fr. par jour "
        "(art. 429 CPP).",
        "L'indemnité est en principe de 200 fr. par jour selon les tribunaux "
        "(art. 429 CPP).",
        "Le Tribunal fédéral alloue en règle générale 200 fr. par jour "
        "(art. 429 al. 1 let. c CPP) [L3].",
        "Il TF riduce l'indennità se il prevenuto ha causato il procedimento "
        "(art. 430 CPP).",
    ],
)
def test_a_court_holding_from_memory_goes_even_with_an_article(
    sentence: str,
) -> None:
    log = _Log("fr")
    assert remove_case_law_sentences(sentence, log).strip() == ""
    assert (
        remove_case_law_sentences(sentence, log, statute_backed=True).strip()
        == ""
    )


@pytest.mark.parametrize(
    "sentence",
    [
        "Le recours au Tribunal fédéral doit être déposé dans les 30 jours "
        "(art. 100 LTF).",
        "Die Beschwerde an das Bundesgericht ist innert 30 Tagen einzureichen "
        "(Art. 100 BGG).",
        # The one who « estime » is the accused, not the court.
        "Si le prévenu estime l'indemnité insuffisante, il peut recourir à "
        "la Chambre pénale de recours dans les 10 jours (art. 396 al. 1 CPP).",
        # A court granting a time limit is procedure.
        "Le Tribunal cantonal accorde un délai de 10 jours pour compléter "
        "la demande (art. 132 CPC).",
        # Review 2: a statute paraphrase, in a condition or holding no
        # standard, stays.
        "Si le Tribunal fédéral admet le recours, il statue lui-même sur le "
        "fond (art. 107 al. 2 LTF).",
        "La Chambre pénale de recours admet ou rejette le recours dans un "
        "délai de 30 jours (art. 397 CPP).",
        "Le Tribunal cantonal tient compte des féries judiciaires "
        "(art. 145 CPC) pour le calcul du délai.",
        "Le dommage doit être prouvé ; si son montant exact ne peut être "
        "établi, le juge peut l'estimer équitablement [L21].",
        # Review 2: a court's competence under an act of procedure stays.
        "Le Tribunal cantonal est compétent pour statuer sur l'indemnité "
        "(art. 429 al. 2 CPP).",
        "Das Obergericht ist als einzige kantonale Instanz zuständig "
        "(Art. 5 ZPO).",
        "Die Beschwerdefrist vor Bundesgericht beträgt 30 Tage (Art. 100 BGG).",
        "Le Tribunal fédéral n'est lié que par les faits établis (art. 105 LTF).",
        "La Cour de justice connaît des appels (art. 120 LOJ).",
    ],
)
def test_procedure_before_a_court_stays(sentence: str) -> None:
    assert remove_case_law_sentences(sentence, _Log("fr")) == sentence


def test_a_holding_stays_with_a_decisions_marker() -> None:
    sentence = "Le Tribunal fédéral alloue 200 fr. par jour [S2]."
    assert remove_case_law_sentences(sentence, _Log("fr")) == sentence


def test_citation_numbers_are_not_figures() -> None:
    # Review: « al. 3 » counted as a factor of the computation; review 2:
    # « Rz. 3 » and « N 3 » too.
    plain = without_citations(
        "Deux mois de salaire, soit CHF 11'200 (art. 337c al. 3 CO ; "
        "ATF 123 III 86 consid. 2b ; Ziff. 4 ; Rz. 5 ; BSK OR, art. 337c N 6)."
    )
    assert extract_numbers(plain) == {11200.0}


# Procedure provisions -------------------------------------------------------------


def _plan(language: str, *bases: str, procedure: str = "") -> Plan:
    issues = [
        PlannedIssue("I1", "Droit", [PlannedBasis(b, "") for b in bases])
    ]
    if procedure:
        issues.append(PlannedIssue("I2", procedure))
    return Plan(
        language=language,
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=issues,
        procedure=[],
        evidence=[],
    )


def test_criminal_compensation_gets_its_procedure() -> None:
    plan = _plan(
        "fr", "art. 429 al. 1 let. c CPP", procedure="Procédure et délais"
    )
    added = add_procedural_bases(plan)
    assert added[:12] == [
        "art. 318 CPP",
        "art. 393 CPP",
        "art. 396 CPP",
        "art. 399 CPP",
        "art. 89 CPP",
        "art. 430 CPP",
        "art. 431 CPP",
        "art. 435 CPP",
        "art. 100 LTF",
        "art. 46 LTF",
        "art. 426 CPP",
        "art. 442 CPP",
    ]
    # And the criminal procedure every criminal case gets.
    assert added[12:] == ["art. 382 CPP", "art. 398 CPP", "art. 78 LTF"]
    assert [b.reference for b in plan.issues[1].bases] == added
    assert all(b.added for b in plan.issues[1].bases)


@pytest.mark.parametrize(
    ("language", "costs", "set_off", "why"),
    [
        ("fr", "art. 426 CPP", "art. 442 CPP", "Frais mis à la charge"),
        ("de", "Art. 426 StPO", "Art. 442 StPO", "Verfahrenskosten zulasten"),
        ("it", "art. 426 CPP", "art. 442 CPP", "Spese a carico"),
    ],
)
def test_compensation_of_the_accused_gets_the_costs_articles(
    language: str, costs: str, set_off: str, why: str
) -> None:
    # Research 53: costs charged to the acquitted accused who caused the
    # proceedings (art. 426 al. 2 CPP) in principle exclude compensation,
    # and are set off against it (art. 442 al. 4 CPP); the memo named
    # neither. Kept and listed like the remedies, with what they risk.
    plan = _plan(language, "art. 429 al. 1 let. c CPP")
    added = add_procedural_bases(plan)
    assert costs in added and set_off in added
    bases = {b.reference: b for b in plan.issues[-1].bases}
    for reference in (costs, set_off):
        assert bases[reference].procedural
        assert bases[reference].why.startswith(why)


def test_the_planners_own_procedural_articles_are_marked() -> None:
    # Research 47: the planner listed art. 399 and 89 CPP itself; not
    # « added », they were dropped uncited with the rest.
    plan = _plan(
        "fr",
        "art. 429 al. 1 let. c CPP",
        "art. 399 al. 3 CPP",
        "art. 89 CPP",
        "art. 41 CO",
        procedure="Procédure et délais",
    )
    added = add_procedural_bases(plan)
    assert "art. 399 CPP" not in added and "art. 89 CPP" not in added
    own = {b.reference: b for b in plan.issues[0].bases}
    assert own["art. 399 al. 3 CPP"].procedural
    assert own["art. 89 CPP"].procedural
    assert not own["art. 399 al. 3 CPP"].added
    assert not own["art. 41 CO"].procedural
    assert not own["art. 429 al. 1 let. c CPP"].procedural
    procedural = {b.reference: b.procedural for b in plan.issues[1].bases}
    assert procedural["art. 396 CPP"] and procedural["art. 46 LTF"]
    assert not procedural["art. 430 CPP"]


def test_employment_claims_get_their_procedure_in_german() -> None:
    plan = _plan("de", "Art. 337c Abs. 3 OR")
    # One article of the contract alone no longer shows an employment
    # claim (audit C1); G2's dismissal does.
    plan.facts = "Der Lagerist wurde am 3. März fristlos entlassen."
    added = add_procedural_bases(plan)
    assert "Art. 336b OR" in added and "Art. 243 ZPO" in added
    assert "Art. 74 BGG" in added
    # The court holidays: the code's and the Federal Supreme Court's.
    assert "Art. 145 ZPO" in added and "Art. 46 BGG" in added
    # The remedies against the judgment and their time limits (research
    # 217 left them « à confirmer »), last.
    for remedy in (
        "Art. 308 ZPO",
        "Art. 311 ZPO",
        "Art. 319 ZPO",
        "Art. 321 ZPO",
        "Art. 100 BGG",
    ):
        assert remedy in added
    bases = {basis.reference: basis for basis in plan.issues[0].bases}
    # The reason becomes the article's relevance: in the memo language.
    assert bases["Art. 46 BGG"].why.startswith("Verfahren, Kosten")
    assert bases["Art. 100 BGG"].why.startswith("Rechtsmittel gegen")


@pytest.mark.parametrize(
    ("language", "facts", "expected"),
    [
        ("fr", "4,5 mois de détention provisoire à Genève", "art. 220 CPP"),
        (
            "de",
            "Viereinhalb Monate Untersuchungshaft in Genf",
            "Art. 220 StPO",
        ),
        ("it", "4 mesi e mezzo di carcerazione preventiva", "art. 220 CPP"),
    ],
)
def test_detention_compensation_gets_the_detention_period(
    language: str, facts: str, expected: str
) -> None:
    # G1: when detention begins and ends (art. 220 CPP) sets the days.
    plan = _plan(language, "art. 429 al. 1 let. c CPP")
    plan.facts = facts
    assert expected in add_procedural_bases(plan)


def test_compensation_without_detention_gets_no_detention_period() -> None:
    plan = _plan("fr", "art. 429 al. 1 let. a CPP")
    plan.facts = "Frais d'avocat après un acquittement (Gesellschaft)."
    assert "art. 220 CPP" not in add_procedural_bases(plan)


def test_a_lease_gets_its_conciliation_and_procedure() -> None:
    added = add_procedural_bases(_plan("fr", "art. 271 CO"))
    assert without_families(added, "fr") == [
        "art. 113 CPC",
        "art. 200 CPC",
        "art. 210 CPC",
        "art. 243 CPC",
    ]


def test_unrelated_plans_get_their_branch_s_procedure_only() -> None:
    # A sale (art. 197 CO) gets no area supplement, but the civil
    # procedure: how the claim is brought, the remedies, their time limits.
    added = add_procedural_bases(_plan("fr", "art. 197 CO"))
    assert without_families(added, "fr") == []
    assert {"art. 62 CPC", "art. 311 CPC", "art. 100 LTF"} <= set(added)


def _issues_plan(language: str, *issues: tuple[str, list[str]]) -> Plan:
    plan = _plan(language)
    plan.issues = [
        PlannedIssue(f"I{n}", question, [PlannedBasis(b, "") for b in bases])
        for n, (question, bases) in enumerate(issues, start=1)
    ]
    return plan


def _added_to(plan: Plan) -> list[str]:
    return [i.id for i in plan.issues if any(b.added for b in i.bases)]


@pytest.mark.parametrize(
    ("language", "issues", "target"),
    [
        # Review: « fristlose » matched « frist\w* », so the procedure went
        # to the issue on the dismissal.
        (
            "de",
            [
                (
                    "War die fristlose Entlassung gerechtfertigt?",
                    ["Art. 337 OR"],
                ),
                ("Welcher Lohnersatz steht zu?", ["Art. 337c OR"]),
                ("Wo und wie ist zu klagen, welche Fristen gelten?", []),
            ],
            "I3",
        ),
        (
            "de",
            [
                (
                    "War die fristlose Entlassung gerechtfertigt?",
                    ["Art. 337 OR"],
                ),
                ("Welche Frist gilt?", []),
            ],
            "I2",
        ),
        # « termine di reazione » is no procedure.
        (
            "it",
            [
                (
                    "Il licenziamento immediato era giustificato e il termine "
                    "di reazione rispettato?",
                    ["art. 337 CO"],
                ),
                ("Quali procedure?", ["art. 337c CO"]),
            ],
            "I2",
        ),
        # « délai de congé » is a notice period, not a time limit to act.
        (
            "fr",
            [
                ("Le délai de congé a-t-il été respecté ?", ["art. 335c CO"]),
                ("Quelle procédure suivre ?", ["art. 336 CO"]),
            ],
            "I2",
        ),
        # Review 2: a claim on the merits, a liability and a phone call are
        # no procedure.
        (
            "de",
            [
                ("Ist die Klage auf Lohnersatz begründet?", ["Art. 337c OR"]),
                ("Welche Rechtsmittel gelten?", ["Art. 336 OR"]),
            ],
            "I2",
        ),
        (
            "de",
            [
                (
                    "Ist der Arbeitgeber für den Schaden zuständig?",
                    ["Art. 337c OR"],
                ),
                ("Wo ist zu klagen?", ["Art. 336 OR"]),
            ],
            "I2",
        ),
        (
            "fr",
            [
                (
                    "L'employée a-t-elle été licenciée lors d'un appel "
                    "téléphonique ?",
                    ["art. 337 CO"],
                ),
                ("Quelle procédure suivre ?", ["art. 336 CO"]),
            ],
            "I2",
        ),
    ],
)
def test_the_procedure_goes_to_the_issue_about_procedure(
    language: str, issues: list[tuple[str, list[str]]], target: str
) -> None:
    plan = _issues_plan(language, *issues)
    assert add_procedural_bases(plan)
    assert _added_to(plan) == [target]


@pytest.mark.parametrize(
    "issues",
    [
        [
            (
                "Licenciement d'un fonctionnaire fédéral",
                ["art. 34c LPers", "art. 336c CO"],
            )
        ],
        [("Kündigung nach Personalgesetz", ["Art. 337 OR"])],
    ],
)
def test_public_staff_law_gets_no_civil_procedure(
    issues: list[tuple[str, list[str]]],
) -> None:
    # Review: public-law employment is not heard under the CPC (art. 243
    # CPC, art. 74 LTF do not govern it): its procedure is the
    # administrative one.
    added = add_procedural_bases(_issues_plan("fr", *issues))
    assert without_families(added, "fr") == []
    assert not any("CPC" in reference for reference in added)


def test_a_company_named_pg_is_no_staff_law() -> None:
    # Review 2: « PG AG » excluded the civil procedure; « § 18 PG » still
    # does.
    private = _issues_plan(
        "de", ("Kündigung durch die PG AG", ["Art. 336 OR"])
    )
    assert "Art. 243 ZPO" in add_procedural_bases(private)
    public = _issues_plan(
        "de",
        ("Kündigung einer Staatsangestellten", ["§ 18 PG", "Art. 336 OR"]),
    )
    added = add_procedural_bases(public)
    assert without_families(added, "de") == []
    assert not any("ZPO" in reference for reference in added)


# G8 (audit C1): a fall on an icy outdoor staircase, the building owner's
# liability; the client's lost wages bring art. 324a OR into the plan.
G8_FACTS = (
    "Die Klientin stürzte im Januar auf einer unbeleuchteten, vereisten "
    "Aussentreppe eines Mehrfamilienhauses und brach sich das Handgelenk "
    "(drei Monate Lohnausfall)."
)
G8_ISSUES: list[tuple[str, list[str]]] = [
    ("Haftet die Eigentümerin als Werkeigentümerin?", ["Art. 58 OR"]),
    (
        "Welcher Schaden (Lohnausfall, Heilungskosten) und welche Genugtuung?",
        ["Art. 46 OR", "Art. 47 OR", "Art. 324a OR"],
    ),
    ("Welche Fristen gelten?", ["Art. 60 OR"]),
]


@pytest.mark.parametrize(
    ("language", "facts", "issues"),
    [
        ("de", G8_FACTS, G8_ISSUES),
        # G7: the employer refuses an access request; art. 328b CO.
        (
            "fr",
            "Un ancien employé en litige prud'homal avec la cliente exige "
            "une copie de toutes les données le concernant.",
            [
                (
                    "Le droit d'accès peut-il être restreint ?",
                    ["art. 25 LPD", "art. 328b CO"],
                ),
                ("Dans quel délai répondre ?", ["art. 25 al. 7 LPD"]),
            ],
        ),
        # art. 324a and 328b CO together show no claim either.
        (
            "fr",
            "Accident de la cliente, salaire versé par l'employeur.",
            [("Quels dommages ?", ["art. 324a CO", "art. 328b CO"])],
        ),
    ],
)
def test_an_article_of_the_contract_alone_brings_no_employment_procedure(
    language: str, facts: str, issues: list[tuple[str, list[str]]]
) -> None:
    # rep36/G8 (production): art. 324a OR added art. 336b OR, cited four
    # times, and the step « Einsprache gegen die Kündigung ».
    plan = _issues_plan(language, *issues)
    plan.facts = facts
    # The civil procedure of a liability claim, not the employment one.
    assert without_families(add_procedural_bases(plan), language) == []


@pytest.mark.parametrize(
    ("language", "facts", "issues", "dismissal"),
    [
        # Two articles of the contract the planner listed (not 324a/328b).
        (
            "fr",
            "",
            [("Quelles prétentions ?", ["art. 321c CO", "art. 322 CO"])],
            "",
        ),
        # A claim under the contract, in words.
        (
            "fr",
            "Le salarié réclame 200 heures supplémentaires.",
            [("Quelles prétentions ?", ["art. 321c CO"])],
            "",
        ),
        (
            "it",
            "",
            [("Sono dovuti i salari arretrati?", ["art. 322 CO"])],
            "",
        ),
        (
            "de",
            "",
            [("Ist die Kündigung missbräuchlich?", ["Art. 336 OR"])],
            "Art. 336b OR",
        ),
        (
            "fr",
            "",
            [("Le congé est-il abusif ?", ["art. 336 CO"])],
            "art. 336b CO",
        ),
        (
            "en",
            "",
            [("Was the dismissal unfair?", ["art. 336 CO"])],
            "art. 336b CO",
        ),
    ],
)
def test_an_employment_claim_gets_its_procedure(
    language: str,
    facts: str,
    issues: list[tuple[str, list[str]]],
    dismissal: str,
) -> None:
    plan = _issues_plan(language, *issues)
    plan.facts = facts
    added = add_procedural_bases(plan)
    limitation = "Art. 128 OR" if language == "de" else "art. 128 CO"
    assert limitation in added
    # The objection to a dismissal only when the plan speaks of one.
    objection = [reference for reference in added if "336b" in reference]
    assert objection == ([dismissal] if dismissal else [])
    if dismissal:
        basis = next(
            b for b in plan.issues[-1].bases if b.reference == dismissal
        )
        assert basis.procedural and basis.requested
        assert basis.why == t("procedure.why.dismissal", language)


@pytest.mark.parametrize(
    "text",
    [
        "Jours de congé et congé maternité non pris.",
        "Le recours a été rejeté (dismissal of the appeal).",
        "Der Klient wurde nach der Haftentlassung angestellt.",
        G8_FACTS,
    ],
)
def test_words_that_are_no_dismissal(text: str) -> None:
    plan = _issues_plan(
        "fr", ("Quelles prétentions ?", ["art. 321c CO", "art. 322 CO"])
    )
    plan.facts = text
    assert not any(
        "336b" in reference for reference in add_procedural_bases(plan)
    )


def test_an_added_provision_the_index_lacks_is_skipped_silently() -> None:
    plan = _plan("fr", "art. 429 al. 1 let. c CPP")
    add_procedural_bases(plan)
    result = resolve_statutes(
        plan,
        FakeStatutes(ALL_ARTICLES),
        languages=["fr"],
        on_step=lambda done, total: None,
    )
    assert not any("318" in warning for warning in result.warnings)


# Memo assembly -------------------------------------------------------------------


def test_gaps_name_questions_and_forum_never_keys() -> None:
    plan = _plan("fr", "art. 429 CPP")
    plan.forum_canton = "GE"

    class Trace:
        sources_without_results = ["ge_tp", "zh_og"]

    gaps = engine_gaps(
        plan, {"I1": "none"}, Trace(), written=["Tarif cantonal ?"]
    )
    assert gaps == [
        "Aucune décision des tribunaux du for (Genève) n'a été analysée : "
        "leur pratique reste à vérifier.",
        "Aucune décision pertinente trouvée sur cette question : Droit.",
    ]
    assert not any("ge_tp" in gap or "I1" in gap for gap in gaps)


@pytest.mark.parametrize(
    ("extra", "key", "expected"),
    [
        (
            {"next_steps": {"action": "Recourir", "deadline": "10 jours"}},
            "next_steps",
            [("Recourir", "10 jours")],
        ),
        (
            {"next_steps": "Recourir dans les 10 jours"},
            "next_steps",
            [("Recourir dans les 10 jours", "")],
        ),
        ({"next_steps": 3}, "next_steps", []),
        (
            {"conclusions": {"1": "Allouer CHF 27'400.", "2": "Dépens."}},
            "conclusions",
            ["Allouer CHF 27'400.", "Dépens."],
        ),
        ({"conclusions": "Allouer."}, "conclusions", ["Allouer."]),
    ],
)
def test_malformed_optional_fields_are_read_tolerantly(
    extra: dict[str, Any], key: str, expected: list[Any]
) -> None:
    # Review: a step or the conclusions as an object or a string failed
    # the whole memo (SchemaError).
    written = validate_written({"short_answer": "Oui.", "issues": [], **extra})
    if key == "next_steps":
        assert [(s["action"], s["deadline"]) for s in written[key]] == expected
    else:
        assert written[key] == expected


def test_scenarios_given_as_a_word_or_an_object_are_read() -> None:
    # Review 2: « "scenarios": "A" » failed the whole memo (SchemaError).
    def scenarios(value: object) -> list[str]:
        written = validate_written(
            {
                "short_answer": "Oui.",
                "issues": [],
                "assessment": {"scenarios": value},
            }
        )
        return [s["id"] for s in written["assessment"]["scenarios"]]

    assert scenarios("A") == []
    assert scenarios({"id": "a", "condition": "Acquittement"}) == ["A"]


def test_client_questions_merge_into_missing_facts() -> None:
    assert merged(
        ["Revenus effectifs ?"], ["revenus effectifs", "Domicile ?"]
    ) == ["Revenus effectifs ?", "Domicile ?"]


def test_to_complete_is_read_by_theme_and_gives_the_flat_lists() -> None:
    written = validate_written(
        {
            "short_answer": "Oui.",
            "issues": [],
            "to_complete": [
                {
                    "theme": "Détention",
                    "questions": ["Dates exactes ?"],
                    "documents": ["Ordres de détention"],
                },
                {
                    "theme": "Revenus",
                    "questions": ["Recettes ?", "dates exactes ?"],
                    "documents": [],
                },
                {"theme": "Vide", "questions": [], "documents": []},
                "Une phrase",
            ],
        }
    )
    assert [theme["theme"] for theme in written["to_complete"]] == [
        "Détention",
        "Revenus",
    ]
    assert to_complete_lists(written, "questions") == [
        "Dates exactes ?",
        "Recettes ?",
    ]
    assert to_complete_lists(written, "documents") == ["Ordres de détention"]
    assert (
        validate_written(
            {"short_answer": "Oui.", "issues": [], "to_complete": "Dates ?"}
        )["to_complete"]
        == []
    )


def _steps(deadline: str, short: str) -> dict[str, Any]:
    return {
        "next_steps": [{"deadline": deadline, "deadline_short": short}],
        "procedure": [{"deadline": deadline, "deadline_short": short}],
    }


@pytest.mark.parametrize(
    ("deadline", "short", "kept"),
    [
        (
            "Recours écrit et motivé dans les dix jours dès la notification "
            "(art. 396 al. 1 CPP).",
            "10 jours",
            True,
        ),
        (
            "Annonce dans les dix jours, déclaration dans les vingt jours "
            "(art. 399 al. 1 et 3 CPP).",
            "10 jours, puis 20 jours",
            True,
        ),
        ("Délai fixé par l'autorité, avant la clôture.", "délai fixé", True),
        # A duration the deadline does not write, a number it does not
        # write, a long text, no deadline.
        ("Dans les dix jours (art. 396 al. 1 CPP).", "30 jours", False),
        (
            "Dans les dix jours (art. 396 al. 1 CPP).",
            "10 jours, art. 397",
            False,
        ),
        (
            "Dans les dix jours (art. 396 al. 1 CPP).",
            "dans les dix jours dès la notification de la décision attaquée",
            False,
        ),
        ("", "10 jours", False),
        # The deadline failed its check.
        ("Dans les quinze jours (à vérifier).", "15 jours", False),
    ],
)
def test_a_short_deadline_says_no_more_than_the_deadline(
    deadline: str, short: str, kept: bool
) -> None:
    memo = _steps(deadline, short)
    check_short_deadlines(memo, "fr")
    expected = short if kept else ""
    assert memo["next_steps"][0]["deadline_short"] == expected
    assert memo["procedure"][0]["deadline_short"] == expected


def test_cited_in_body_ignores_the_comparables() -> None:
    memo = {
        "short_answer": "Réparation [S1].",
        "amounts": {"comparables": [{"source_id": "S2"}], "summary": ""},
        "case_law": [{"id": "S1"}, {"id": "S2"}],
        "gaps": ["[S2]"],
    }
    mark_cited_in_body(memo)
    assert [d["cited_in_body"] for d in memo["case_law"]] == [True, False]


# Planning and comparables ---------------------------------------------------------


def test_folding_keeps_the_searches_of_an_issue_beyond_the_cap() -> None:
    kept = PlannedIssue("I4", "Procédure", queries={"fr": ["recours"]})
    extra = PlannedIssue(
        "I5",
        "Délais",
        bases=[PlannedBasis("art. 396 CPP", "")],
        queries={"fr": ["délai recours"]},
    )
    fold_issue(kept, extra)
    assert kept.queries["fr"] == ["recours", "délai recours"]
    assert [b.reference for b in kept.bases] == ["art. 396 CPP"]


def test_the_question_names_its_forum() -> None:
    assert canton_in(G1_QUESTION) == "GE"
    assert canton_in("Zürcher Arbeitsgericht") == "ZH"
    assert canton_in("Genève ou Lausanne ?") == ""


@pytest.mark.parametrize(
    ("question", "canton"),
    [
        # Review: the seats of the federal courts set the forum.
        ("Puis-je recourir au Tribunal fédéral à Lausanne ?", ""),
        ("Kann ich ans Bundesstrafgericht in Bellinzona gelangen?", ""),
        ("Faut-il recourir à Lausanne ?", ""),
        (
            "Licencié à Genève, faut-il aller au Tribunal fédéral à Lausanne ?",
            "GE",
        ),
        ("Tribunal d'arrondissement de Lausanne", "VD"),
        ("Un locataire de Bellinzona peut-il contester ?", "TI"),
    ],
)
def test_a_federal_seat_is_no_forum(question: str, canton: str) -> None:
    assert canton_in(question) == canton


def _decision(source_id: str, canton: str, *amounts: Amount) -> ReadDecision:
    hit = CaseLawHit(
        source="x",
        record_key=source_id,
        title="",
        court="Cour",
        level="cantonal",
        canton=canton,
        language="fr",
        decision_date="2024-01-01",
        citation=source_id,
        summary="",
        score=1.0,
        url="",
    )
    return ReadDecision(
        candidate=Candidate(hit=hit, order=0),
        ok=True,
        holding="",
        relevance="",
        relevance_level="high",
        stance="neutral",
        pinpoint="",
        quote="",
        quote_verified=False,
        amounts=list(amounts),
        issues=[],
        source_text="",
        id=source_id,
    )


def test_comparables_put_forum_awards_first_and_skip_other_sums() -> None:
    basis = "art. 429 al. 1 let. c CPP"
    rows = build_comparables(
        [
            _decision(
                "S1", "VD", Amount(100, "CHF", "per_day", "", basis=basis)
            ),
            _decision(
                "S2",
                "GE",
                Amount(200, "CHF", "per_day", "", basis=basis),
                Amount(30, "CHF", "per_day", "jour-amende", kind="other"),
            ),
        ],
        "GE",
    )
    assert [(r["source_id"], r["kind"]) for r in rows] == [
        ("S2", "awarded"),
        ("S1", "awarded"),
        ("S2", "other"),
    ]
    [group] = rate_groups(rows)
    assert group.rates == (200.0, 100.0)


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "fr",
            "Les frais peuvent exclure l'indemnité [S6]. Pour y parer : "
            "déposer un décompte documenté.",
        ),
        (
            "de",
            "Les frais peuvent exclure l'indemnité [S6]. Gegenmassnahme: "
            "déposer un décompte documenté.",
        ),
        (
            "en",
            "Les frais peuvent exclure l'indemnité [S6]. Mitigation: "
            "déposer un décompte documenté.",
        ),
    ],
)
def test_a_risks_english_remedy_label_is_localized(
    language: str, expected: str
) -> None:
    # G1 research 63: every risk of the French memo ended with
    # « Mitigation: … ».
    risk = (
        "Les frais peuvent exclure l'indemnité [S6]. Mitigation: déposer un "
        "décompte documenté."
    )
    assert localized_labels(risk, language) == expected
    assert localized_labels("Aucune mitigation possible.", "fr") == (
        "Aucune mitigation possible."
    )


def test_the_writer_titles_the_legal_question_not_the_client() -> None:
    """A lawyer's review of the G1 dossier: its title named the client's
    occupation, which belongs in the analysis of lost income only."""
    text = " ".join(WRITING_SYSTEM.split())
    assert (
        '"title": short title of the matter, at most 12 words, naming the '
        "legal question"
    ) in text
    assert (
        "never the client's occupation, origin or other personal trait" in text
    )


# Established facts and hypotheses (lawyer's review of the G1 dossier) ------

G1_QUESTION = (
    "Éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de "
    "détention préventive à Genève : sur quelles bases, pour quels montants, "
    "avec quels risques et dans quels délais ?"
)


def test_an_established_fact_must_be_stated_by_the_question() -> None:
    """« Possible, established, to prove » apart: a computed duration, a
    legal qualification or a figure the question does not give is not
    established."""
    memo = {
        "facts": {
            "established": [
                "La cliente a fait 4.5 mois de détention préventive à "
                "Genève [L1].",
                "La détention a duré 137 jours.",
                "La détention était injustifiée et illicite au regard du "
                "droit fédéral.",
                "Elle a perdu un revenu de CHF 8'000 par mois.",
            ]
        }
    }
    log = _Log("fr")
    check_established(memo, G1_QUESTION, log.add)
    assert memo["facts"]["established"] == [
        "La cliente a fait 4.5 mois de détention préventive à Genève."
    ]
    assert len(log.warnings) == 3
    assert log.removals == 0
    assert any("137 jours" in warning for warning in log.warnings)


@pytest.mark.parametrize(
    "fact",
    [
        "La cliente exerce la prostitution.",
        "La cliente se prostituait à Genève.",
        "La cliente exerçait une activité de prostituée.",
        "La cliente est une prostituée.",
    ],
)
def test_an_established_fact_may_use_another_form_of_the_question_s_words(
    fact: str,
) -> None:
    """« prostitution » states what « une prostituée » does: the same word
    in another form, and « la cliente » names her without being a fact. In
    production the fact was dropped for sharing no word with the
    question."""
    memo = {"facts": {"established": [fact]}}
    log = _Log("fr")
    check_established(memo, G1_QUESTION, log.add)
    assert memo["facts"]["established"] == [fact]
    assert log.warnings == []


def test_stems_keep_dropping_what_the_question_does_not_state() -> None:
    memo = {
        "facts": {
            "established": [
                "La cliente a été acquittée.",
                "La procédure pénale est toujours en cours.",
                "La cliente.",
            ]
        }
    }
    log = _Log("fr")
    check_established(memo, G1_QUESTION, log.add)
    assert memo["facts"]["established"] == []
    assert len(log.warnings) == 3


def test_a_figure_of_the_question_counts_in_an_established_fact() -> None:
    question = (
        "Der Mann unserer Klientin (51) will nach 22 Jahren die Scheidung."
    )
    age = "Die Klientin ist 51 Jahre alt."
    memo = {"facts": {"established": [age, "Die Klientin ist 52 Jahre alt."]}}
    log = _Log("de")
    check_established(memo, question, log.add)
    assert memo["facts"]["established"] == [age]


def test_established_facts_are_kept_without_a_question() -> None:
    memo = {"facts": {"established": ["La détention a duré 137 jours."]}}
    log = _Log("fr")
    check_established(memo, " ", log.add)
    assert memo["facts"]["established"] == ["La détention a duré 137 jours."]
    assert log.warnings == []


def test_grouped_digits_are_one_number_in_an_established_fact() -> None:
    memo = {
        "facts": {
            "established": [
                "Son revenu était de CHF 4\N{RIGHT SINGLE QUOTATION MARK}500."
            ]
        }
    }
    log = _Log("fr")
    check_established(
        memo, "Mon revenu était de 4'500 francs par mois.", log.add
    )
    assert memo["facts"]["established"] == [
        "Son revenu était de CHF 4\N{RIGHT SINGLE QUOTATION MARK}500."
    ]


def test_the_writer_gives_established_facts_and_stakes() -> None:
    written = validate_written(
        {
            "short_answer": "Oui.",
            "issues": [],
            "facts": {"established": [f"Fait {n}." for n in range(8)]},
            "to_complete": [
                {
                    "theme": "Revenus",
                    "stakes": "Perte de gain",
                    "questions": ["Revenus effectifs ?"],
                }
            ],
        }
    )
    assert written["facts"]["established"] == [f"Fait {n}." for n in range(5)]
    assert written["to_complete"][0]["stakes"] == "Perte de gain"


def test_the_writer_keeps_an_award_apart_from_a_stated_rate() -> None:
    """ATF 143 IV 339 awarded an amount for a few hours of detention; the
    rate it states as the rule is another thing."""
    text = " ".join(WRITING_SYSTEM.split())
    assert (
        "A decision's rate is what it awarded in its own case (then say for "
        "which duration) or the rate it states as the rule: say which"
    ) in text
    assert (
        "one per head of claim or hypothesis the calculation does not" in text
    )
    assert "never another case's award" in text


@pytest.mark.parametrize(
    ("question", "canton"),
    [
        # Every canton is a forum, not only those the gold set had.
        ("Kündigung eines Angestellten in Solothurn", "SO"),
        ("Arbeitsgericht Frauenfeld, fristlose Entlassung", "TG"),
        ("Zuger Obergericht, Mietzins", "ZG"),
        ("Kantonsgericht Appenzell Ausserrhoden", "AR"),
        ("bail résilié à Bâle-Campagne", "BL"),
        ("Mietrecht in Basel", "BS"),
        ("divorce dans le canton du Jura", "JU"),
        ("Ehescheidung in Schwyz", "SZ"),
    ],
)
def test_every_canton_can_be_the_forum(question: str, canton: str) -> None:
    assert canton_in(question) == canton


@pytest.mark.parametrize(
    ("question", "canton"),
    [
        # Audit: a canton's name used as a common word, or a place abroad,
        # names no forum.
        ("Ich wurde im Zug von einem Kontrolleur beleidigt.", ""),
        ("Er fuhr mit dem Zug nach Hause.", ""),
        ("Mein Sohn studiert Jura und wurde exmatrikuliert.", ""),
        ("Mein Mandant arbeitet in Freiburg im Breisgau.", ""),
        ("Kündigung eines Angestellten in Zug", "ZG"),
        ("Mietstreit im Kanton Zug", "ZG"),
        ("bail résilié dans le Jura", "JU"),
        ("Arbeitsvertrag in Freiburg, Kündigung", "FR"),
        # A court or authority before the name places it.
        ("Das Obergericht Zug hat die Klage abgewiesen", "ZG"),
        ("Urteil des Kantonsgerichts Zug zur Kündigung", "ZG"),
        ("Baubewilligung der Stadt Zug", "ZG"),
        ("Strafgericht Jura, Betrug", "JU"),
    ],
)
def test_a_common_word_is_no_canton(question: str, canton: str) -> None:
    assert canton_in(question) == canton


@pytest.mark.parametrize(
    ("bases", "families", "expected"),
    [
        # Debt enforcement: the LP's remedies and the civil procedure.
        (
            ("art. 82 LP", "art. 84 LP"),
            ["enforcement"],
            {"art. 17 LP", "art. 74 LP", "art. 251 CPC", "art. 72 LTF"},
        ),
        # A contract claim with a payment order: the civil procedure and
        # the LP beside it.
        (
            ("art. 97 CO", "art. 102 CO", "art. 82 LP"),
            ["civil", "enforcement"],
            {"art. 62 CPC", "art. 311 CPC", "art. 74 LP"},
        ),
        # Social insurance: the insurer's objection, the appeal.
        (
            ("art. 28 LAI", "art. 7 LPGA"),
            ["social"],
            {"art. 52 LPGA", "art. 60 LPGA", "art. 82 LTF"},
        ),
        # Federal administrative law: the appeal against the decision.
        (
            ("art. 62 LEI",),
            ["administrative"],
            {"art. 44 PA", "art. 50 PA", "art. 82 LTF"},
        ),
    ],
)
def test_every_branch_gets_its_procedure(
    bases: tuple[str, ...], families: list[str], expected: set[str]
) -> None:
    plan = _plan("fr", *bases)
    assert plan_families(plan) == families
    added = add_procedural_bases(plan)
    assert expected <= set(added)


def test_a_cantonal_administrative_case_gets_the_federal_court_only() -> None:
    # A cantonal decision is appealed under cantonal law: the PA does not
    # apply, only the LTF does.
    plan = _plan("fr", "art. 62 LEI")
    plan.forum_canton = "GE"
    added = add_procedural_bases(plan)
    assert not any(reference.endswith(" PA") for reference in added)
    assert "art. 82 LTF" in added


@pytest.mark.parametrize(
    ("context", "kind"),
    [
        ("Indemnité pour détention injustifiée, taux confirmé", "awarded"),
        ("Genugtuung pro Hafttag, vom Bundesgericht bestätigt", "awarded"),
        ("Indennità per ingiusta carcerazione, confermata", "awarded"),
        # A usual rate the court confirms as the rule is no award.
        ("Indemnité de base généralement admise, confirmée", "other"),
        ("Indemnité mentionnée dans un autre arrêt", "other"),
    ],
)
def test_an_upheld_indemnity_is_an_award(context: str, kind: str) -> None:
    assert amount_kind("other", context) == kind


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("Détenu du 1er au 30 avril 2024.", {29.0, 30.0}),
        ("In Haft vom 3. bis 17. März 2024.", {14.0, 15.0}),
        ("vom 3.3. bis 17.3.2024", {14.0, 15.0}),
        ("vom 20.12. bis 10.1.2024", {21.0, 22.0}),
        ("Detenuto dal 3 al 17 marzo 2024.", {14.0, 15.0}),
        ("Détenu du 15.11.23 au 30.03.24.", {136.0, 137.0}),
        ("Détenu du 15/11/2023 au 30/03/2024.", {136.0, 137.0}),
        ("from 2023-11-15 to 2024-03-30", {136.0, 137.0}),
        ("from March 3 to March 17, 2024", {14.0, 15.0}),
        # An article or a sum is no date.
        ("art. 3 et 17 CO, CHF 3.50 du 1er mars 2024", set()),
    ],
)
def test_a_period_is_read_in_its_usual_writings(
    text: str, days: set[float]
) -> None:
    assert date_day_spans(text) == days


def test_a_detention_in_years_and_months_is_counted_whole() -> None:
    question = "Mon client a été détenu pendant un an et deux mois."
    for days, determined in ((425, True), (60, False)):
        memo = _calc_memo([_component(days, 200, rate_ids=["S3"])])
        check_calculation(
            memo,
            CalculationSources({"S3": ["200 fr. par jour"]}, question),
            lambda key, **values: None,
            "fr",
        )
        assert memo["amounts"]["calculation"]["determined"] is determined
