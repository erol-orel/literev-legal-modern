"""The range of a daily-rate compensation: comparable awards, the floor of
the reference, specific rates, the ceiling (content_rules).

The shapes come from the saved G1 memos (detention of 137 days): each test
names the research it reproduces.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from test_memo_v2 import G1_QUESTION, _r53

from lr_research.content_rules import (
    CalculationSources,
    DailyRate,
    ceiling_sources,
    check_calculation,
    comparable_low_rate,
    comparable_rates,
    per_day_rates,
    reference_top,
    shorter_award_rate,
    specific_rate,
    states_length_reduction,
)
from lr_research.i18n import t
from lr_research.quantum import basis_key
from lr_research.verifying import calculation_sources

# A line names its basis as written; the rates carry its key, as
# calculation_sources gives them.
LINE = "art. 429 al. 1 let. c CPP"
C_BASIS = basis_key(LINE)
EXCESS = basis_key("art. 431 al. 2 CPP")
REDUCTION = (
    "Aussi, lorsque la durée de détention est de plusieurs mois, "
    "convient-il en règle générale de réduire le montant journalier."
)


def _sources(*rates: DailyRate, reducing: tuple[str, ...] = ()) -> Any:
    return CalculationSources(
        {"S9": [REDUCTION]},
        G1_QUESTION,
        daily_rates=rates,
        length_reduction=reducing,
    )


def _run(memo: dict[str, Any], sources: CalculationSources) -> list[str]:
    warnings: list[str] = []
    check_calculation(
        memo, sources, lambda key, **_: warnings.append(key), "fr"
    )
    return warnings


# Which awards count -------------------------------------------------------


def test_the_floor_keeps_a_convicted_persons_excess_detention_out() -> None:
    # Research 64: art. 431 al. 2 CPP gives the same rate as art. 429 al. 1
    # let. c; CHF 100 a day for 263 days counts, CHF 12'000 for 197 days of
    # a convicted person's excess detention (CHF 61 a day) does not: the
    # range is CHF 13'700 - 27'400, never 8'345 - 27'400.
    sources = _sources(
        DailyRate("S3", 100, "CHF", EXCESS, True, 263),
        DailyRate("S9", 60.91, "CHF", EXCESS, False, 197),
        DailyRate("S4", 200, "CHF", "", True),
    )
    assert set(comparable_rates(LINE, 137, sources, "CHF")) == {"S3", "S9"}
    assert reference_top(LINE, 200, sources, "CHF") == 200
    assert comparable_low_rate(LINE, 137, 200, sources, "CHF") == (
        100,
        ["S3"],
    )
    alone = _sources(DailyRate("S9", 60.91, "CHF", EXCESS, False, 197))
    assert comparable_low_rate(LINE, 137, 200, alone, "CHF") is None


def test_the_floor_is_half_the_reference_not_the_writers_rate() -> None:
    # Research 50: the writer took CHF 150 from a 502-day award; ATF 113 Ib
    # 155 (1987) gave CHF 20'159 for 267 days. Half of the CHF 200 stated
    # for a short detention, not of 150, is the floor.
    sources = _sources(
        DailyRate("S16", 200, "CHF", C_BASIS, True, 502),
        DailyRate("S16", 150, "CHF", C_BASIS, False, 502),
        DailyRate("S3", 75.5, "CHF", "", False, 267),
    )
    assert reference_top(LINE, 150, sources, "CHF") == 200
    assert comparable_low_rate(LINE, 137, 150, sources, "CHF") is None


def test_a_circumstance_reduced_award_is_never_the_low_end() -> None:
    # Research 67 and 33: AARP/605/2013 allowed CHF 35 a day for 182 days,
    # adapted to the standard of living at the claimant's home abroad: its
    # total over its days (CHF 6'370) holds the same reduction.
    sources = _sources(
        DailyRate("S5", 35, "CHF", C_BASIS, True, 182, True),
        DailyRate("S5", 35, "CHF", C_BASIS, False, 182),
        DailyRate("S4", 152.63, "CHF", "", False, 171),
    )
    assert set(comparable_rates(LINE, 137, sources, "CHF")) == {"S4"}
    assert comparable_low_rate(LINE, 137, 152.63, sources, "CHF") is None
    assert comparable_low_rate(LINE, 137, 200, sources, "CHF") == (
        152.63,
        ["S4"],
    )


def test_another_basis_and_too_short_or_long_awards_do_not_count() -> None:
    sources = _sources(
        DailyRate(
            "S1", 120, "CHF", basis_key("art. 429 al. 1 let. b CPP"), True, 137
        ),
        DailyRate("S2", 120, "CHF", C_BASIS, True, 24),
        DailyRate("S3", 120, "CHF", C_BASIS, True, 373),
    )
    assert comparable_rates(LINE, 137, sources, "CHF") == {}


@pytest.mark.parametrize(
    ("context", "specific"),
    [
        (
            "Taux journalier de base appliqué à la détention injustifiée.",
            False,
        ),
        (
            "Taux journalier du tort moral, adapté au niveau de vie au "
            "domicile tunisien.",
            True,
        ),
        (
            "Taux confirmé compte tenu notamment de l'absence d'attaches avec "
            "la Suisse.",
            True,
        ),
        (
            "Réparation morale faiblement atténuée par les antécédents du "
            "demandeur.",
            True,
        ),
        ("Indemnité globale sans aucune réduction pour faute.", False),
        (
            "Base journalière admissible, sous réserve d'une éventuelle "
            "réduction liée au niveau de vie.",
            False,
        ),
        ("Montant du jour-amende de la peine pécuniaire.", True),
        (
            "Tort moral pour la détention, les mesures de substitution et la "
            "durée de la procédure.",
            True,
        ),
        (
            "Genugtuung, an die Lebenshaltungskosten im Heimatland angepasst.",
            True,
        ),
        ("Indennità ridotta per il costo della vita all'estero.", True),
        ("Rate reduced for the cost of living in the home country.", True),
    ],
)
def test_specific_rate_reads_the_awards_context(
    context: str, specific: bool
) -> None:
    assert specific_rate(context) is specific


def test_a_sum_claimed_in_a_quote_is_specific() -> None:
    quote = "Le recourant réclame 300 fr. par jour. La Cour alloue 100 fr. par jour."
    assert per_day_rates(quote) == [(300.0, True), (100.0, False)]
    assert specific_rate("Le recourant réclame 300 fr.") is False


@pytest.mark.parametrize(
    ("text", "states"),
    [
        (REDUCTION, True),
        (
            "Un montant dégressif est admis lorsque la détention a duré "
            "plusieurs mois.",
            True,
        ),
        (
            "Die Vorinstanz wendet aufgrund der langen Haftdauer einen "
            "degressiven Tagesansatz an.",
            True,
        ),
        (
            "Quando la durata della carcerazione raggiunge diversi mesi, si "
            "giustifica di ridurre l'importo.",
            True,
        ),
        ("For a detention of several months the daily rate is reduced.", True),
        (
            "Le taux de 200 fr. par jour s'applique à une courte détention.",
            False,
        ),
        ("La détention a duré plusieurs mois.", False),
    ],
)
def test_states_length_reduction(text: str, states: bool) -> None:
    assert states_length_reduction(text) is states


def test_calculation_sources_flag_specific_awards_and_reductions() -> None:
    memo = {
        "case_law": [
            {
                "id": "S1",
                "quote": REDUCTION,
                "quote_verified": True,
                "points": [],
                "amounts": [],
            },
            {
                "id": "S5",
                "quote": "",
                "quote_verified": False,
                "points": [],
                "amounts": [
                    {
                        "amount": 35,
                        "currency": "CHF",
                        "unit": "per_day",
                        "days": 182,
                        "kind": "awarded",
                        "basis": "art. 429 al. 1 let. c CPP",
                        "context": "Taux adapté au niveau de vie à l'étranger.",
                    },
                    {
                        "amount": 26100,
                        "currency": "CHF",
                        "unit": "total",
                        "days": 171,
                        "kind": "awarded",
                        "basis": "",
                        "context": "Réparation du tort moral pour la détention.",
                    },
                ],
            },
        ]
    }
    sources = calculation_sources(
        memo, SimpleNamespace(statutes={}, decisions={}), G1_QUESTION
    )
    assert sources.length_reduction == ("S1",)
    assert [(d.rate, d.specific) for d in sources.daily_rates] == [
        (35.0, True),
        (152.63, False),
    ]


# The calculation ---------------------------------------------------------


def test_one_rate_with_an_excess_detention_award_becomes_a_range() -> None:
    # Research 64 (candidate B gave CHF 27'400 alone).
    memo = _r53()
    warnings = _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 32),
            DailyRate("S5", 100, "CHF", EXCESS, True, 263),
            DailyRate("S9", 60.91, "CHF", EXCESS, False, 197),
            reducing=("S9",),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert calculation["components"][0]["low_rate"]["citations"] == ["S5"]
    assert "ceiling" not in calculation
    assert "warn.calculation_range_comparable" in warnings


def test_a_writers_circumstance_reduced_low_rate_gives_way() -> None:
    # Research 62: CHF 30 a day (no ties to Switzerland) made CHF 4'110 -
    # 27'400; the base rates read for comparable durations are CHF 100.
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["low_rate"] = {
        "amount": 30,
        "currency": "CHF",
        "citations": ["S2"],
    }
    warnings = _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 2),
            DailyRate("S2", 30, "CHF", C_BASIS, True, 123, True),
            DailyRate("S2", 100, "CHF", C_BASIS, True, 123),
            DailyRate("S4", 100, "CHF", EXCESS, True, 263),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert component["low_rate"]["citations"] == ["S2", "S4"]
    assert "warn.calculation_low_rate_specific" in warnings
    assert "CHF 30" not in calculation["text"]


def test_a_writers_low_rate_below_half_the_reference_gives_way() -> None:
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["low_rate"] = {
        "amount": 60.91,
        "currency": "CHF",
        "citations": ["S9"],
    }
    _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 2),
            DailyRate("S9", 60.91, "CHF", EXCESS, False, 197),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    assert component["low_rate"] is None
    assert (calculation["low"], calculation["high"]) == (27400, 27400)


def test_no_comparable_award_makes_the_rate_a_ceiling() -> None:
    # Research 65, 66 and 68: CHF 27'400 alone, 137 days at the CHF 200 of
    # a short detention, no award read for a comparable duration.
    memo = _r53()
    warnings = _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, False, 9),
            DailyRate("S7", 61, "CHF", EXCESS, False, 197),
            reducing=("S9",),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    note = (
        "Au plus CHF 27'400 : lorsque la durée atteint plusieurs mois, la "
        "jurisprudence lue réduit en règle générale le taux de CHF 200 par "
        "jour [S9]."
    )
    assert calculation["ceiling"] is True
    assert "ceiling" not in calculation["components"][0]
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert memo["short_answer"] == (
        f"Le tort moral peut être estimé à CHF 27'400 avant réduction [S3]. "
        f"{note} La réduction pour plusieurs mois de détention reste à "
        "apprécier."
    )
    assert calculation["text"].endswith(note)
    assert "S9" in calculation["citations"]
    assert "warn.calculation_ceiling" in warnings
    for language in ("fr", "de", "it", "en"):
        assert t("calculation.ceiling_note", language)
        assert t("warn.calculation_ceiling", language)
        assert t("warn.calculation_low_rate_specific", language)
        assert t("warn.calculation_rate_shorter", language)


def test_an_award_at_the_full_rate_for_fewer_days_keeps_the_ceiling() -> None:
    # Research 44: AARP/328/2015 allowed CHF 200 a day for 95 days; the
    # rate falls with the duration, so 137 days are at most CHF 27'400.
    sources = _sources(
        DailyRate("S4", 200, "CHF", C_BASIS, True, 95), reducing=("S11",)
    )
    assert ceiling_sources(LINE, 137, 200, sources, "CHF", []) == ["S11"]


@pytest.mark.parametrize(
    ("rates", "rate", "days", "reducing"),
    [
        # No decision read says the rate falls with the duration (eval 32).
        ((DailyRate("S3", 200, "CHF", C_BASIS, True, 95),), 200, 137, ()),
        # A short detention: 30 days are not several months.
        ((DailyRate("S3", 200, "CHF", C_BASIS, True, 2),), 200, 30, ("S9",)),
        # The writer's CHF 150 comes from a 502-day award (research 50),
        # below the CHF 200 stated for a short detention.
        (
            (
                DailyRate("S16", 200, "CHF", C_BASIS, True, 502),
                DailyRate("S16", 150, "CHF", C_BASIS, False, 502),
            ),
            150,
            137,
            ("S9",),
        ),
        # The writer's CHF 152.63 is a 171-day award's (research 67).
        (
            (DailyRate("S4", 152.63, "CHF", "", False, 171),),
            152.63,
            137,
            ("S9",),
        ),
    ],
)
def test_no_ceiling_where_the_rate_is_no_short_detentions(
    rates: tuple[DailyRate, ...],
    rate: float,
    days: float,
    reducing: tuple[str, ...],
) -> None:
    sources = _sources(*rates, reducing=reducing)
    assert ceiling_sources(LINE, days, rate, sources, "CHF", []) == []


def test_a_rate_from_a_much_shorter_award_gives_way_to_the_reference() -> None:
    # Research 47: CHF 233.33 a day, CHF 5'600 for 24 days, for 137 days,
    # while a decision read states CHF 200 for a short detention.
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["rate"].update(amount=233.33, citations=["S15"])
    warnings = _run(
        memo,
        _sources(
            DailyRate("S15", 233.33, "CHF", C_BASIS, False, 24),
            DailyRate("S1", 200, "CHF", "", True),
            reducing=("S1",),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    assert component["rate"]["amount"] == 200
    assert component["rate"]["citations"] == ["S1"]
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert calculation["ceiling"] is True
    assert "warn.calculation_rate_shorter" in warnings


def test_a_reduced_rate_is_never_the_reference_of_a_short_award() -> None:
    # Research 66: CHF 200 a day only as CHF 1'800 for 9 days; the only
    # rate stated per day is CHF 35, reduced for the cost of living: the
    # line keeps its CHF 200.
    sources = _sources(
        DailyRate("S13", 200, "CHF", C_BASIS, False, 9),
        DailyRate("S1", 35, "CHF", EXCESS, True, 27),
    )
    assert shorter_award_rate(LINE, 137, 200, sources, "CHF") is None


def test_the_range_is_unchanged_without_days() -> None:
    # Awards without days compare to nothing: the line keeps its rate.
    memo = _r53()
    _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 2),
            DailyRate("S5", 100, "CHF", C_BASIS, True),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert "ceiling" not in calculation
