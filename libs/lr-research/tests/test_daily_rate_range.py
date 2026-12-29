"""The range of a daily-rate compensation: comparable awards, the floor of
the reference, specific rates, the ceiling (content_rules).

The shapes come from the saved G1 memos (detention of 137 days): each test
names the research it reproduces.
"""

from __future__ import annotations

from typing import Any

import pytest

from test_memo_v2 import G1_QUESTION, R53_RATES, _component, _r53

from lr_research.content_rules import (
    CalculationSources,
    DailyRate,
    ceiling_sources,
    check_calculation,
    comparable_low_rate,
    comparable_rates,
    is_base_rate,
    per_day_rates,
    reference_top,
    rejected_rates,
    shorter_award_rate,
    specific_rate,
    states_length_reduction,
    stating_sources,
)
from lr_research.i18n import t
from lr_research.quantum import basis_key
from lr_research.text import format_number
from lr_research.verifying import SourceIndex, calculation_sources

# A line names its basis as written; the rates carry its key, as
# calculation_sources gives them.
LINE = "art. 429 al. 1 let. c CPP"
C_BASIS = basis_key(LINE)
EXCESS_LINE = "art. 431 al. 2 CPP"
EXCESS = basis_key(EXCESS_LINE)
REDUCTION = (
    "Aussi, lorsque la durée de détention est de plusieurs mois, "
    "convient-il en règle générale de réduire le montant journalier."
)


def _sources(
    *rates: DailyRate,
    reducing: tuple[str, ...] = (),
    bases: tuple[DailyRate, ...] = (),
) -> Any:
    return CalculationSources(
        {"S9": [REDUCTION]},
        G1_QUESTION,
        daily_rates=rates,
        length_reduction=reducing,
        base_rates=bases,
    )


def _base(source_id: str, rate: float, basis: str = C_BASIS) -> DailyRate:
    return DailyRate(source_id, rate, "CHF", basis, True, base=True)


def _run(memo: dict[str, Any], sources: CalculationSources) -> list[str]:
    warnings: list[str] = []
    check_calculation(
        memo, sources, lambda key, **_: warnings.append(key), "fr"
    )
    return warnings


# Which awards count -------------------------------------------------------


def test_an_excess_detention_award_sets_no_unjustified_detention() -> None:
    # The review of the G1 dossier (12 December 2026): the case law on an
    # excess detention (art. 431 al. 2 CPP) does not set the moral damages of
    # an unjustified one (art. 429 al. 1 let. c). Research 64 took CHF 100 a
    # day for 263 days of excess detention as the low end of an unjustified
    # detention; nor does an award on both provisions count
    # (AARP/167/2024).
    both = basis_key("art. 429 al. 1 let. c et 431 al. 2 CPP")
    sources = _sources(
        DailyRate("S3", 100, "CHF", EXCESS, True, 263),
        DailyRate("S5", 120, "CHF", both, True, 140),
        DailyRate("S4", 200, "CHF", "", True),
    )
    assert comparable_rates(LINE, 137, sources, "CHF") == {}
    assert comparable_low_rate(LINE, 137, 200, sources, "CHF") is None
    # An excess detention is compensated from the base rate of an
    # unjustified one: its line takes both.
    assert set(comparable_rates(EXCESS_LINE, 137, sources, "CHF")) == {
        "S3",
        "S5",
    }
    unjustified = _sources(DailyRate("S6", 150, "CHF", C_BASIS, True, 140))
    assert set(comparable_rates(EXCESS_LINE, 137, unjustified, "CHF")) == {
        "S6"
    }


def test_the_floor_keeps_a_convicted_persons_excess_detention_out() -> None:
    # Research 64, on an excess detention: CHF 100 a day for 263 days
    # counts, CHF 12'000 for 197 days of a convicted person's excess
    # detention (CHF 61 a day) does not: the range is CHF 13'700 - 27'400,
    # never 8'345 - 27'400.
    sources = _sources(
        DailyRate("S3", 100, "CHF", EXCESS, True, 263),
        DailyRate("S9", 60.91, "CHF", EXCESS, False, 197),
        DailyRate("S4", 200, "CHF", "", True),
    )
    assert set(comparable_rates(EXCESS_LINE, 137, sources, "CHF")) == {
        "S3",
        "S9",
    }
    assert reference_top(EXCESS_LINE, 200, sources, "CHF") == 200
    assert comparable_low_rate(EXCESS_LINE, 137, 200, sources, "CHF") == (
        100,
        ["S3"],
    )
    alone = _sources(DailyRate("S9", 60.91, "CHF", EXCESS, False, 197))
    assert comparable_low_rate(EXCESS_LINE, 137, 200, alone, "CHF") is None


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


# A decision's base rate --------------------------------------------------


def test_a_circumstance_reduced_award_counts_for_its_base_rate() -> None:
    # G1 runs 64 and 68: AARP/605/2013 allowed CHF 35 a day for 182 days to
    # a claimant living in Tunisia, from the CHF 100 a day the chamber
    # generally admits (read as a sum of kind « other »). The range starts
    # at that base rate: CHF 13'700 - 27'400, not 27'400 alone.
    sources = _sources(
        DailyRate("S5", 35, "CHF", C_BASIS, True, 182, True),
        DailyRate("S5", 35, "CHF", C_BASIS, False, 182),
        DailyRate("S4", 200, "CHF", "", True),
        bases=(_base("S5", 100),),
    )
    assert comparable_rates(LINE, 137, sources, "CHF") == {}
    assert comparable_low_rate(LINE, 137, 200, sources, "CHF") == (
        100,
        ["S5"],
    )


def test_an_award_below_the_floor_counts_for_its_base_rate() -> None:
    # G1 run 68: ACPR/434/2014 confirmed CHF 30 a day for 123 days (no ties
    # to Switzerland, a context the reading does not always flag) from a
    # base of CHF 100.
    sources = _sources(
        DailyRate("S7", 30, "CHF", C_BASIS, True, 123),
        DailyRate("S7", 30, "CHF", C_BASIS, False, 123),
        DailyRate("S4", 200, "CHF", "", True),
        bases=(_base("S7", 100),),
    )
    assert comparable_low_rate(LINE, 137, 200, sources, "CHF") == (
        100,
        ["S7"],
    )


def test_a_quote_rate_is_the_base_of_a_reduced_award() -> None:
    # The base rate written per day in the decision's own verified quote.
    sources = _sources(
        DailyRate("S5", 35, "CHF", C_BASIS, True, 182, True),
        DailyRate("S5", 100, "CHF", "", True),
        DailyRate("S4", 200, "CHF", "", True),
    )
    assert comparable_low_rate(LINE, 137, 200, sources, "CHF") == (
        100,
        ["S5"],
    )


@pytest.mark.parametrize(
    "bases",
    [
        # The rate for a short detention is no base for several months.
        (_base("S5", 200),),
        # Below half the reference: the claimant's case still.
        (_base("S5", 80),),
        # Another decision's base rate.
        (_base("S6", 100),),
        # A base rate on another basis (the loss of earnings).
        (_base("S5", 100, basis_key("art. 429 al. 1 let. b CPP")),),
    ],
)
def test_a_base_rate_counts_only_below_the_reference_and_for_its_award(
    bases: tuple[DailyRate, ...],
) -> None:
    sources = _sources(
        DailyRate("S5", 35, "CHF", C_BASIS, True, 182, True),
        DailyRate("S4", 200, "CHF", "", True),
        bases=bases,
    )
    assert comparable_low_rate(LINE, 137, 200, sources, "CHF") is None


def test_a_base_rate_without_a_comparable_award_does_not_count() -> None:
    # A base rate alone, or beside an award for 24 days, says nothing of
    # several months.
    sources = _sources(
        DailyRate("S5", 200, "CHF", C_BASIS, True, 24),
        DailyRate("S4", 200, "CHF", "", True),
        bases=(_base("S5", 100), _base("S6", 100)),
    )
    assert comparable_low_rate(LINE, 137, 200, sources, "CHF") is None


def test_an_award_above_the_floor_keeps_its_own_rate() -> None:
    sources = _sources(
        DailyRate("S5", 150, "CHF", C_BASIS, False, 140),
        DailyRate("S4", 200, "CHF", "", True),
        bases=(_base("S5", 100),),
    )
    assert comparable_low_rate(LINE, 137, 200, sources, "CHF") == (
        150,
        ["S5"],
    )


def test_a_base_rate_makes_a_range_not_a_ceiling() -> None:
    # Runs 76 and 77 gave CHF 27'400 alone; with AARP/605/2013 read, its
    # base rate for 182 days makes the range CHF 13'700 - 27'400.
    memo = _r53()
    warnings = _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 9),
            DailyRate("S5", 35, "CHF", C_BASIS, True, 182, True),
            DailyRate("S5", 35, "CHF", C_BASIS, False, 182),
            reducing=("S9",),
            bases=(_base("S5", 100),),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert calculation["components"][0]["low_rate"]["citations"] == ["S5"]
    assert "ceiling" not in calculation
    # CHF 100 is the base rate AARP/605/2013 states, not the CHF 35 it
    # awarded: the memo says so (a lawyer's review of research 192).
    assert calculation["components"][0]["low_rate"]["awarded"] == [
        {"amount": 35, "citations": ["S5"]}
    ]
    assert "warn.calculation_range_base" in warnings
    assert "(taux de base)" in calculation["text"]
    assert "CHF 35 [S5]" in memo["short_answer"]
    assert "retient CHF 100" not in memo["short_answer"]


def test_an_awarded_low_end_keeps_the_comparable_wording() -> None:
    # A decision that awarded CHF 100 a day for 180 days: an award, no
    # base rate.
    memo = _r53()
    warnings = _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 9),
            DailyRate("S5", 100, "CHF", C_BASIS, True, 180),
            reducing=("S9",),
        ),
    )
    low_rate = memo["amounts"]["calculation"]["components"][0]["low_rate"]
    assert low_rate["amount"] == 100
    assert "awarded" not in low_rate
    assert "warn.calculation_range_comparable" in warnings


@pytest.mark.parametrize(
    ("amount", "base"),
    [
        (
            {
                "kind": "other",
                "unit": "per_day",
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "Taux journalier généralement admis par la Chambre "
                "avant adaptation aux circonstances.",
            },
            True,
        ),
        (
            {
                "kind": "other",
                "unit": "per_day",
                "basis": "art. 431 al. 2 CPP",
                "context": "Montant journalier de base.",
            },
            True,
        ),
        # A day-fine rate.
        (
            {
                "kind": "other",
                "unit": "per_day",
                "basis": "art. 34 CP",
                "context": "Montant du jour-amende.",
            },
            False,
        ),
        (
            {
                "kind": "other",
                "unit": "per_day",
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "Jour-amende fixé à CHF 100.",
            },
            False,
        ),
        # No basis, a sum awarded or claimed, a total.
        (
            {"kind": "other", "unit": "per_day", "basis": "", "context": ""},
            False,
        ),
        (
            {
                "kind": "awarded",
                "unit": "per_day",
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "",
            },
            False,
        ),
        (
            {
                "kind": "claimed",
                "unit": "per_day",
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "",
            },
            False,
        ),
        (
            {
                "kind": "other",
                "unit": "total",
                "basis": "art. 429 al. 1 let. c CPP",
                "context": "",
            },
            False,
        ),
    ],
)
def test_is_base_rate(amount: dict[str, Any], base: bool) -> None:
    assert is_base_rate({"amount": 100, "currency": "CHF", **amount}) is base


def test_calculation_sources_keep_a_decisions_base_rate() -> None:
    # G1 run 68, AARP/605/2013 as read.
    memo = {
        "case_law": [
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
                        "context": "Taux retenu pour le tort moral, réduit en "
                        "fonction du niveau de vie au domicile tunisien.",
                    },
                    {
                        "amount": 18200,
                        "currency": "CHF",
                        "unit": "total",
                        "days": 182,
                        "kind": "claimed",
                        "basis": "art. 429 al. 1 let. c CPP",
                        "context": "Tort moral accordé en première instance ; "
                        "la Chambre a réduit ce montant.",
                    },
                    {
                        "amount": 100,
                        "currency": "CHF",
                        "unit": "per_day",
                        "days": None,
                        "kind": "other",
                        "basis": "art. 429 al. 1 let. c CPP",
                        "context": "Taux journalier généralement admis par la "
                        "Chambre comme base de calcul.",
                    },
                ],
            },
        ]
    }
    sources = calculation_sources(memo, SourceIndex([], []), G1_QUESTION)
    assert [(d.rate, d.base) for d in sources.base_rates] == [(100.0, True)]
    assert all(not d.base for d in sources.daily_rates)
    assert any(
        text.startswith("CHF 100 — ") for text in sources.rate_texts["S5"]
    )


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
    sources = calculation_sources(memo, SourceIndex([], []), G1_QUESTION)
    assert sources.length_reduction == ("S1",)
    assert [(d.rate, d.specific) for d in sources.daily_rates] == [
        (35.0, True),
        (152.63, False),
    ]


# The calculation ---------------------------------------------------------


def _research_64() -> CalculationSources:
    return _sources(
        DailyRate("S3", 200, "CHF", C_BASIS, True, 32),
        DailyRate("S5", 100, "CHF", EXCESS, True, 263),
        DailyRate("S9", 60.91, "CHF", EXCESS, False, 197),
        reducing=("S9",),
    )


def test_one_rate_with_an_excess_detention_award_becomes_a_range() -> None:
    # Research 64 (candidate B gave CHF 27'400 alone), on a line of excess
    # detention.
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["basis"] = EXCESS_LINE
    warnings = _run(memo, _research_64())
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert calculation["components"][0]["low_rate"]["citations"] == ["S5"]
    assert "ceiling" not in calculation
    assert "warn.calculation_range_comparable" in warnings


def test_excess_detention_awards_neither_range_nor_bound_another_line() -> (
    None
):
    # The same sources for an unjustified detention: neither S5's award nor
    # S9's reduction, both of an excess detention, applies to it (the
    # review of the G1 dossier of 12 December 2026).
    memo = _r53()
    warnings = _run(memo, _research_64())
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert calculation["components"][0].get("low_rate") is None
    assert "ceiling" not in calculation
    assert "warn.calculation_range_comparable" not in warnings
    assert "warn.calculation_ceiling" not in warnings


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
            DailyRate("S4", 100, "CHF", C_BASIS, True, 263),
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
    # a short detention, no award read for a comparable duration. S9 says
    # the rate is reduced and writes no rate: the note names the CHF 200
    # S3 states.
    memo = _r53()
    warnings = _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 9),
            DailyRate("S7", 61, "CHF", EXCESS, False, 197),
            reducing=("S9",),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    note = (
        "CHF 27'400 avant réduction : lorsque la durée atteint plusieurs "
        "mois, la jurisprudence lue réduit en règle générale le taux de CHF "
        "200 par jour [S3] [S9]."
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


# Specific rates: the wordings of another harm, day-fines and claims -------


def _decision(
    source_id: str,
    amounts: tuple[dict[str, Any], ...] = (),
    quote: str = "",
    points: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "id": source_id,
        "quote": quote,
        "quote_verified": bool(quote),
        "points": [{"quote": point} for point in points],
        "amounts": list(amounts),
    }


def _award(
    amount: float, unit: str, days: float, basis: str, context: str
) -> dict[str, Any]:
    return {
        "amount": amount,
        "currency": "CHF",
        "unit": unit,
        "days": days,
        "kind": "awarded",
        "basis": basis,
        "context": context,
    }


def _read(*decisions: dict[str, Any]) -> CalculationSources:
    return calculation_sources(
        {"case_law": list(decisions)},
        SourceIndex([], []),
        G1_QUESTION,
    )


SHORT = _award(
    200, "per_day", 2, LINE, "Taux de base pour une courte détention."
)


@pytest.mark.parametrize(
    "context",
    [
        "Indemnité pour 150 jours dans des conditions carcérales illicites "
        "(surpopulation).",
        "Tort moral pour les conditions de sa détention à Champ-Dollon.",
        "Surpopulation carcérale contraire à l'art. 3 CEDH.",
        "Réparation pour un traitement dégradant en cellule forte.",
        "Indemnité pour 20 jours d'isolement.",
        "Genugtuung für die Überbelegung der Zelle während 150 Tagen.",
        "Genugtuung wegen Verletzung von Art. 3 EMRK.",
        "Genugtuung für 30 Tage Isolationshaft.",
        "Indennità per condizioni detentive illecite.",
        "Indennità per il sovraffollamento, art. 3 CEDU.",
        "Indennità per 20 giorni di isolamento.",
        "Compensation for unlawful detention conditions.",
        "Compensation for prison conditions and overcrowding.",
        "Damages for degrading treatment, article 3 ECHR.",
        "Compensation for 20 days of solitary confinement.",
        "Montant du jour-amende de la peine pécuniaire.",
        "Geldstrafe von 30 Tagessätzen zu Fr. 50.",
        "Aliquota della pena pecuniaria.",
        "Rate of the monetary penalty.",
        "Réparation réduite en raison d'une faute de sa part.",
        "120 fr. par jour pour 130 jours de détention avant jugement, réduit "
        "en raison de ses antécédents.",
        "Rate reduced for 130 days of detention before trial given his "
        "criminal record.",
    ],
)
def test_another_harm_a_day_fine_or_the_claimants_own_case_is_specific(
    context: str,
) -> None:
    assert specific_rate(context) is True


@pytest.mark.parametrize(
    "context",
    [
        # For lack of particular circumstances, the usual rate applies.
        "Faute de circonstances particulières, le taux usuel s'applique.",
        "Taux de base; la réparation qui s'attache à la privation de liberté.",
        "Genugtuung für die Untersuchungshaft eines ausländischen "
        "Staatsangehörigen.",
        # « Tagessatz » is also the daily rate of the compensation.
        "Genugtuung für 140 Tage Untersuchungshaft, reduzierter Tagessatz.",
        # Art. 431 al. 2 CPP: a detention beyond the sentence is unlawful
        # too, and gives the duration's rate.
        "Indemnité pour 30 jours de détention illicite au-delà de la peine.",
        # 6B_909/2015: increases for the strong cell and the isolation are
        # still to decide, the base rate is the duration's.
        "Base de 100 fr. par jour pour la détention, sous réserve de "
        "majorations pour les périodes de cellule forte et d'isolement.",
        "Taux de base, avant adaptation au niveau de vie.",
    ],
)
def test_base_rates_are_not_specific(context: str) -> None:
    assert specific_rate(context) is False


def test_a_conditions_of_detention_award_is_never_the_low_end() -> None:
    # S8 awarded CHF 18'000 for 150 days of unlawful conditions (art. 431
    # al. 1 CPP): CHF 120 a day for another harm, never the low end of 137
    # days at CHF 120 to 200.
    sources = _read(
        _decision("S3", (SHORT,)),
        _decision(
            "S8",
            (
                _award(
                    18000,
                    "total",
                    150,
                    "art. 431 al. 1 CPP",
                    "Tort moral pour 150 jours dans des conditions carcérales "
                    "illicites (surpopulation).",
                ),
            ),
        ),
    )
    assert [(d.source_id, d.specific) for d in sources.daily_rates] == [
        ("S3", False),
        ("S8", True),
    ]
    memo = _r53()
    _run(memo, sources)
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert calculation["components"][0]["low_rate"] is None


def test_6b_909_2015_quote_keeps_its_base_rate() -> None:
    quote = (
        "Le Tribunal fédéral a retenu une base de 100 fr. par jour pour la "
        "détention, sous réserve de majorations pour les périodes de cellule "
        "forte et d'isolement."
    )
    assert per_day_rates(quote) == [(100.0, False)]


@pytest.mark.parametrize(
    ("quote", "rates"),
    [
        (
            "Le recourant conclut à 300 fr. par jour, alors que la Cour lui "
            "alloue 200 fr. par jour.",
            [(300.0, True), (200.0, False)],
        ),
        (
            "Il se justifie d'allouer au demandeur 200 fr. par jour de "
            "détention injustifiée.",
            [(200.0, False)],
        ),
        (
            "La Cour conclut qu'une indemnité de 200 fr. par jour est "
            "adéquate.",
            [(200.0, False)],
        ),
        (
            "The court awarded the claimant CHF 200 per day of detention.",
            [(200.0, False)],
        ),
        (
            "La demande est admise à raison de 200 fr. par jour.",
            [(200.0, False)],
        ),
        (
            "Dem Gesuchsteller ist eine Genugtuung von Fr. 200.-- pro Tag "
            "zuzusprechen, wie er verlangt.",
            [(200.0, False)],
        ),
        (
            "Le recourant a conclu à l'octroi de 300 fr. par jour.",
            [(300.0, True)],
        ),
        (
            "Der Beschwerdeführer verlangt 300 Fr. pro Tag, während das "
            "Obergericht 200 Fr. pro Tag zuspricht.",
            [(300.0, True), (200.0, False)],
        ),
        (
            "Il ricorrente chiede 300 fr. al giorno, mentre la Corte "
            "riconosce 200 fr. al giorno.",
            [(300.0, True), (200.0, False)],
        ),
        (
            "The applicant claimed CHF 300 per day, but the court awarded "
            "CHF 200 per day.",
            [(300.0, True), (200.0, False)],
        ),
        # A cue of the claimant's own case marks its clause's rate only.
        (
            "Le recourant, sans attaches avec la Suisse, a reçu 35 fr. par "
            "jour, alors que la Cour retient 200 fr. par jour pour un "
            "résident.",
            [(35.0, True), (200.0, False)],
        ),
        # Another head of damage: the loss of earnings, costs.
        (
            "La perte de gain s'élève à 450 fr. par jour de détention.",
            [(450.0, True)],
        ),
        ("CHF 450 per day for loss of earnings.", [(450.0, True)]),
        (
            "Le Tribunal fédéral alloue 200 fr. par jour, les frais étant mis "
            "à la charge de l'Etat.",
            [(200.0, False)],
        ),
    ],
)
def test_a_quotes_rate_is_specific_per_figure(
    quote: str, rates: list[tuple[float, bool]]
) -> None:
    assert per_day_rates(quote) == rates


def test_a_quote_in_francs_saying_inferieur_keeps_its_rates() -> None:
    # « inférieur », « supérieur », « plusieurs », « demandeur », « leur »
    # hold « eur »: no sum in euros.
    quote = (
        "La jurisprudence admet un montant de 200 fr. par jour en cas de "
        "détention injustifiée de courte durée, dans la mesure où il "
        "n'existe pas de circonstances particulières qui pourraient fonder "
        "le versement d'un montant inférieur ou supérieur."
    )
    sources = _read(
        _decision("S1", quote=quote),
        _decision("S2", quote="Une indemnité de 300 EUR par jour."),
    )
    assert [(d.source_id, d.rate) for d in sources.daily_rates] == [
        ("S1", 200.0)
    ]


# The ceiling ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Malgré la longue durée de la détention, il n'y a pas lieu de "
        "réduire le montant journalier.",
        "Une réduction du montant journalier ne se justifie pas malgré la "
        "longue durée.",
        "Eine Herabsetzung des Tagessatzes trotz längerer Haft rechtfertigt "
        "sich nicht.",
        "Malgrado la lunga durata, non si giustifica di ridurre l'importo.",
        "Despite the long detention, the daily rate is not reduced.",
        # The sentence is reduced, not the rate.
        "Le prévenu a été détenu plusieurs mois; sa peine a été réduite en "
        "conséquence.",
        "The applicant was held for several months; the sentence was "
        "reduced on appeal.",
        "Given the long detention, the lower court awarded CHF 100 per day.",
    ],
)
def test_a_refused_reduction_or_one_of_the_sentence_is_none(text: str) -> None:
    assert states_length_reduction(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "Aussi, lorsque la durée de détention est de plusieurs mois, "
        "convient-il en règle générale de réduire le montant journalier de "
        "l'indemnité, dès lors que le caractère pénible de la détention ne "
        "s'accroît pas dans la même mesure que sa durée.",
        "Bei längerer Untersuchungshaft ist der Tagessatz in der Regel "
        "herabzusetzen, da die erste Haftzeit nicht im gleichen Mass "
        "belastet.",
        "For a detention of several months the daily rate is reduced, "
        "because the suffering does not grow in proportion.",
    ],
)
def test_a_negation_in_the_reductions_reason_keeps_it(text: str) -> None:
    assert states_length_reduction(text) is True


def test_a_decision_refusing_the_reduction_makes_no_ceiling() -> None:
    memo = _r53()
    _run(
        memo,
        _read(
            _decision("S3", (SHORT,)),
            _decision(
                "S9",
                quote="Malgré la longue durée de la détention, il n'y a pas "
                "lieu de réduire le montant journalier de 200 fr.",
            ),
        ),
    )
    assert "ceiling" not in memo["amounts"]["calculation"]
    assert "Au plus" not in memo["short_answer"]


def test_a_ceiling_note_names_only_a_rate_a_source_states() -> None:
    # The writer's CHF 233.33 (CHF 5'600 for 24 days) is stated by no
    # decision, and S1 writes 200 fr. only as a sum claimed: no ceiling
    # naming CHF 233.33 « [S1] ».
    reduction = (
        "Lorsque la détention dure plusieurs mois, il convient de réduire le "
        "montant journalier."
    )
    total = _award(5600, "total", 24, LINE, "Tort moral pour 24 jours.")
    claimed = _read(
        _decision(
            "S1",
            quote="Le recourant conclut à 200 fr. par jour de détention.",
            points=(reduction,),
        ),
        _decision("S15", (total,)),
    )
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["rate"].update(amount=233.33, citations=["S15"])
    _run(memo, claimed)
    calculation = memo["amounts"]["calculation"]
    assert "ceiling" not in calculation
    assert "Au plus" not in calculation["text"]
    assert "Au plus" not in memo["short_answer"]
    # « La Cour conclut » claims nothing: S1 states CHF 200 for a short
    # detention, the line takes it and the note cites S1, which states it.
    stated = _read(
        _decision(
            "S1",
            quote="La Cour conclut qu'une indemnité de 200 fr. par jour est "
            "adéquate pour une courte détention.",
            points=(reduction,),
        ),
        _decision("S15", (total,)),
    )
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["rate"].update(amount=233.33, citations=["S15"])
    _run(memo, stated)
    calculation = memo["amounts"]["calculation"]
    assert component["rate"]["amount"] == 200
    assert calculation["ceiling"] is True
    assert calculation["text"].endswith("CHF 200 par jour [S1].")


def test_a_rate_only_a_total_gives_is_no_reference_for_a_ceiling() -> None:
    sources = _sources(
        DailyRate("S3", 200, "CHF", C_BASIS, False, 9), reducing=("S9",)
    )
    assert ceiling_sources(LINE, 137, 200, sources, "CHF", []) == []
    assert stating_sources(LINE, 200, sources, "CHF", []) == []


def test_a_base_total_beside_an_award_for_another_harm_counts() -> None:
    # S8 awarded CHF 14'000 for 140 days of detention and CHF 50 a day for
    # its conditions: its base rate of CHF 100 is the low end, no ceiling.
    sources = _read(
        _decision("S3", (SHORT,)),
        _decision(
            "S8",
            (
                _award(
                    14000,
                    "total",
                    140,
                    LINE,
                    "Tort moral pour 140 jours de détention injustifiée.",
                ),
                _award(
                    50,
                    "per_day",
                    140,
                    "art. 431 al. 1 CPP",
                    "Indemnité pour les conditions de détention illicites.",
                ),
            ),
        ),
        _decision("S9", quote=REDUCTION),
    )
    assert comparable_rates(LINE, 137, sources, "CHF")["S8"].rate == 100
    memo = _r53()
    _run(memo, sources)
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert "ceiling" not in calculation


@pytest.mark.parametrize(
    "basis",
    ["art. 429 CPP", "art. 429 al. 1 CPP", "art. 429 al. 1 let. c CPP"],
)
def test_a_less_precise_line_pools_the_rates_of_its_family(basis: str) -> None:
    sources = _sources(
        DailyRate("S3", 200, "CHF", C_BASIS, True, 2),
        DailyRate("S5", 100, "CHF", C_BASIS, True, 120),
        DailyRate("S6", 110, "CHF", EXCESS, True, 120),
        # The loss of earnings is another basis.
        DailyRate(
            "S7", 105, "CHF", basis_key("art. 429 al. 1 let. b CPP"), True, 120
        ),
    )
    assert comparable_low_rate(basis, 137, 200, sources, "CHF") == (
        100,
        ["S5"],
    )
    assert reference_top(basis, 150, sources, "CHF") == 200


def test_a_quote_rate_for_another_head_is_not_the_reference() -> None:
    # « La perte de gain s'élève à 450 fr. par jour » set the reference to
    # 450 and the floor to 225, dropping CHF 112.50 for 120 days.
    sources = _read(
        _decision("S3", (SHORT,)),
        _decision(
            "S5",
            (_award(13500, "total", 120, LINE, "Tort moral pour 120 jours."),),
        ),
        _decision(
            "S7",
            quote="La perte de gain s'élève à 450 fr. par jour de détention.",
        ),
    )
    assert reference_top(LINE, 200, sources, "CHF") == 200
    memo = _r53()
    _run(memo, sources)
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (15412.5, 27400)


def test_an_undetermined_calculation_keeps_no_ceiling() -> None:
    memo = _r53()
    other = _component(10, 80, rate_ids=["S99"])
    other["label"] = "Autre"
    memo["amounts"]["calculation"]["components"].append(other)
    _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 9), reducing=("S9",)
        ),
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is False
    assert "ceiling" not in calculation
    assert all("ceiling" not in c for c in calculation["components"])


def test_a_ceiling_on_one_line_of_several_names_that_line() -> None:
    memo = _r53()
    other = _component(137, 100, rate_ids=["S3"], ids=["L4", "S3"])
    other["label"] = "Perte de gain"
    other["basis"] = "art. 429 al. 1 let. b CPP"
    memo["amounts"]["calculation"]["components"].append(other)
    memo["amounts"]["calculation"].update(
        low=41100, high=41100, text="Total CHF 41'100."
    )
    memo["short_answer"] = "Le total peut être estimé à CHF 41'100 [S3]."
    sources = CalculationSources(
        {"S9": [REDUCTION], "S3": ["perte de gain de 100 fr. par jour"]},
        G1_QUESTION,
        daily_rates=(DailyRate("S3", 200, "CHF", C_BASIS, True, 9),),
        length_reduction=("S9",),
    )
    warnings = _run(memo, sources)
    calculation = memo["amounts"]["calculation"]
    note = (
        "CHF 27'400 avant réduction pour « Tort moral » : lorsque la durée "
        "atteint plusieurs mois, la jurisprudence lue réduit en règle "
        "générale le taux de CHF 200 par jour [S3] [S9]."
    )
    assert (calculation["low"], calculation["high"]) == (41100, 41100)
    assert "ceiling" not in calculation
    assert calculation["text"].endswith(note)
    assert memo["short_answer"].endswith(note)
    assert "warn.calculation_ceiling" in warnings
    for language in ("fr", "de", "it", "en"):
        assert t("calculation.ceiling_note_line", language)
        assert t("warn.calculation_low_rate_above", language)


def _scenarios(*amounts: str) -> dict[str, Any]:
    return {
        "scenarios": [
            {
                "id": chr(65 + i),
                "condition": "",
                "outcome": "",
                "amount_range": a,
            }
            for i, a in enumerate(amounts)
        ]
    }


def test_a_range_is_written_in_the_scenario_giving_its_top_alone() -> None:
    # rep27 (G1): page 1 showed « Montant CHF 13'700 - 27'400 » beside a
    # scenario « Fourchette » of « CHF 27'400 à titre indicatif ».
    memo = _r53()
    memo["assessment"] = _scenarios(
        "CHF 27'400 à titre indicatif (137 jours x CHF 200)",
        "environ CHF 27'400.--",
        "CHF 20'000 \N{EN DASH} 27'400",
        "EUR 27'400",
        "Aucune indemnité",
    )
    _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 32),
            DailyRate("S5", 100, "CHF", C_BASIS, True, 263),
            reducing=("S9",),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert [s["amount_range"] for s in memo["assessment"]["scenarios"]] == [
        "CHF 13'700 \N{EN DASH} 27'400 à titre indicatif (137 jours x CHF 200)",
        "CHF 13'700 \N{EN DASH} 27'400",
        # The writer's own range, another currency, no figure: as written.
        "CHF 20'000 \N{EN DASH} 27'400",
        "EUR 27'400",
        "Aucune indemnité",
    ]


def test_a_ceiling_is_written_in_the_scenario_giving_it_alone() -> None:
    # Research 65, 66 and 68: « CHF 27'400 » alone in the scenario beside
    # « CHF 27'400 avant réduction » on page 1. The figure is the rate of a
    # short detention, not a ceiling the case law sets: no « au plus ».
    memo = _r53()
    memo["assessment"] = _scenarios("CHF 27'400", "Montant : CHF 27'400")
    _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 9), reducing=("S9",)
        ),
    )
    assert memo["amounts"]["calculation"]["ceiling"] is True
    assert [s["amount_range"] for s in memo["assessment"]["scenarios"]] == [
        "CHF 27'400 avant réduction",
        "Montant : CHF 27'400 avant réduction",
    ]


@pytest.mark.parametrize(
    "written",
    [
        "CHF 27'400 avant réduction, si toute la période est indemnisable",
        "CHF 27'400 (avant toute réduction)",
    ],
)
def test_a_scenario_saying_before_reduction_is_kept(written: str) -> None:
    # G1 run 74: « CHF 27'400 avant réduction avant réduction ».
    memo = _r53()
    memo["assessment"] = _scenarios(written, "CHF 27'400")
    _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 9), reducing=("S9",)
        ),
    )
    assert [s["amount_range"] for s in memo["assessment"]["scenarios"]] == [
        written,
        "CHF 27'400 avant réduction",
    ]


def test_a_line_ceiling_is_written_where_the_line_figure_stands() -> None:
    memo = _r53()
    other = _component(137, 100, rate_ids=["S3"], ids=["L4", "S3"])
    other["label"] = "Perte de gain"
    other["basis"] = "art. 429 al. 1 let. b CPP"
    memo["amounts"]["calculation"]["components"].append(other)
    memo["amounts"]["calculation"].update(
        low=41100, high=41100, text="Total CHF 41'100."
    )
    memo["short_answer"] = "Le total peut être estimé à CHF 41'100 [S3]."
    memo["assessment"] = _scenarios("CHF 41'100", "Tort moral : CHF 27'400")
    sources = CalculationSources(
        {"S9": [REDUCTION], "S3": ["perte de gain de 100 fr. par jour"]},
        G1_QUESTION,
        daily_rates=(DailyRate("S3", 200, "CHF", C_BASIS, True, 9),),
        length_reduction=("S9",),
    )
    _run(memo, sources)
    assert [s["amount_range"] for s in memo["assessment"]["scenarios"]] == [
        "CHF 41'100",
        "Tort moral : CHF 27'400 avant réduction",
    ]


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("de", "CHF 27'400 vor Kürzung"),
        ("it", "CHF 27'400 prima della riduzione"),
        ("en", "CHF 27'400 before reduction"),
    ],
)
def test_the_scenario_ceiling_is_in_the_memo_language(
    language: str, expected: str
) -> None:
    memo = _r53()
    memo["assessment"] = _scenarios("Betrag: CHF 27'400")
    warnings: list[str] = []
    check_calculation(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 9), reducing=("S9",)
        ),
        lambda key, **_: warnings.append(key),
        language,
    )
    assert memo["assessment"]["scenarios"][0]["amount_range"].endswith(
        expected
    )


def test_no_scenario_is_touched_without_a_range_or_a_ceiling() -> None:
    memo = _r53()
    memo["assessment"] = _scenarios("CHF 27'400")
    _run(
        memo,
        _sources(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 2),
            DailyRate("S9", 60.91, "CHF", EXCESS, False, 197),
        ),
    )
    assert memo["assessment"]["scenarios"][0]["amount_range"] == "CHF 27'400"


def _rates_in_order(memo: dict[str, Any]) -> None:
    calculation = memo["amounts"]["calculation"]
    for component in calculation["components"]:
        low_rate = component.get("low_rate")
        if low_rate is not None:
            assert low_rate["amount"] <= component["rate"]["amount"]
        if component.get("low") is not None:
            assert component["low"] <= component["high"]
    if calculation.get("low") is not None:
        assert calculation["low"] <= calculation["high"]


def test_a_rate_from_a_shorter_award_never_falls_below_the_low_rate() -> None:
    # CHF 300 a day only as a 10-day total gives way to the CHF 200 stated
    # for a short detention: the writer's low rate of CHF 250 is no low end
    # of a line at CHF 200.
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["rate"].update(amount=300, citations=["S15"])
    component["low_rate"] = {
        "amount": 250,
        "currency": "CHF",
        "citations": ["S20"],
    }
    warnings = _run(
        memo,
        _sources(
            DailyRate("S15", 300, "CHF", C_BASIS, False, 10),
            DailyRate("S1", 200, "CHF", "", True),
            DailyRate("S20", 250, "CHF", C_BASIS, True, 200),
        ),
    )
    calculation = memo["amounts"]["calculation"]
    assert component["rate"]["amount"] == 200
    assert component["low_rate"] is None
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert "250" not in calculation["text"]
    assert "warn.calculation_low_rate_above" in warnings
    _rates_in_order(memo)


@pytest.mark.parametrize(
    ("rate", "low", "rates"),
    [
        (300, 250, (DailyRate("S15", 300, "CHF", C_BASIS, False, 10),)),
        (200, 250, (DailyRate("S3", 200, "CHF", C_BASIS, True, 2),)),
        (200, 160, R53_RATES),
        (200, None, R53_RATES),
        (233.33, None, (DailyRate("S1", 200, "CHF", "", True),)),
    ],
)
def test_every_line_keeps_its_low_rate_below_its_rate(
    rate: float, low: float | None, rates: tuple[DailyRate, ...]
) -> None:
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["rate"].update(amount=rate, citations=["S3"])
    if low is not None:
        component["low_rate"] = {
            "amount": low,
            "currency": "CHF",
            "citations": ["S3"],
        }
    sources = CalculationSources(
        {"S3": [f"{rate} fr. et {low} fr. par jour"]},
        G1_QUESTION,
        daily_rates=(*rates, DailyRate("S20", 250, "CHF", C_BASIS, True, 200)),
        length_reduction=("S9",),
    )
    _run(memo, sources)
    _rates_in_order(memo)


def _writers_range(low: float) -> dict[str, Any]:
    """Research 70 (G1, candidate J, run 3): the writer took CHF 150 to 200
    a day for the client's 137 days."""
    memo = _r53()
    component = memo["amounts"]["calculation"]["components"][0]
    component["low_rate"] = {
        "amount": low,
        "currency": "CHF",
        "citations": ["S6"],
    }
    memo["amounts"]["calculation"].update(
        low=137 * low,
        high=27400,
        text=f"137 jours x CHF {low:g} à 200 [S3] [S6].",
    )
    memo["short_answer"] = (
        f"Le tort moral peut être estimé entre CHF {format_number(137 * low)}"
        " et 27'400 [S3] [S6]."
    )
    memo["assessment"] = _scenarios(
        f"CHF {format_number(137 * low)} \N{EN DASH} 27'400"
    )
    return memo


JC3_RATES = (
    DailyRate("S3", 200, "CHF", C_BASIS, True, 2),
    DailyRate("S6", 150, "CHF", C_BASIS, True, 59),
    # 6B_909/2015: CHF 100 a day for 180 days, read.
    DailyRate("S9", 100, "CHF", C_BASIS, True, 180),
)


def test_a_writers_low_rate_above_the_comparable_awards_is_lowered() -> None:
    memo = _writers_range(150)
    warnings = _run(memo, _sources(*JC3_RATES))
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert calculation["components"][0]["low_rate"] == {
        "amount": 100,
        "currency": "CHF",
        "citations": ["S9"],
    }
    assert "warn.calculation_range_lowered" in warnings
    assert "CHF 13'700 et 27'400" in memo["short_answer"]
    # The sentence gives the range already: the note gives the rate alone.
    assert memo["short_answer"].count("13'700") == 1
    assert (
        "Pour des durées comparables, la jurisprudence lue retient CHF 100"
        " par jour [S9]." in memo["short_answer"]
    )
    assert [s["amount_range"] for s in memo["assessment"]["scenarios"]] == [
        "CHF 13'700 \N{EN DASH} 27'400"
    ]


@pytest.mark.parametrize(
    ("low", "rates"),
    [
        (100, JC3_RATES),
        # 2 and 59 days: no award for a duration comparable to 137 days.
        (150, JC3_RATES[:2]),
    ],
)
def test_a_writers_low_rate_at_or_below_the_comparable_ones_stays(
    low: float, rates: tuple[DailyRate, ...]
) -> None:
    memo = _writers_range(low)
    warnings = _run(memo, _sources(*rates))
    calculation = memo["amounts"]["calculation"]
    assert calculation["components"][0]["low_rate"]["amount"] == low
    assert calculation["low"] == 137 * low
    assert "warn.calculation_range_lowered" not in warnings


# The prose follows the rate the engine changed, and a base rate later held
# contrary to the law keeps a reservation. -----------------------------------


def _low_line(short_answer: str) -> dict[str, Any]:
    """137 days at the writer's CHF 180 to 200 a day."""
    memo = _r53()
    memo["short_answer"] = short_answer
    calculation = memo["amounts"]["calculation"]
    calculation.update(low=24660, high=27400)
    calculation["components"][0]["low_rate"] = {
        "amount": 180,
        "currency": "CHF",
        "unit": "per_day",
        "citations": ["S4"],
    }
    return memo


def _low_sources(**more: Any) -> CalculationSources:
    return CalculationSources(
        {"S3": ["CHF 200 par jour"], "S4": ["CHF 180 par jour"]},
        G1_QUESTION,
        amounts={
            "S3": frozenset({200.0}),
            "S4": frozenset({180.0}),
        },
        daily_rates=(
            DailyRate("S3", 200, "CHF", C_BASIS, True, 95),
            DailyRate("S4", 180, "CHF", C_BASIS, True, 262),
            DailyRate("S5", 100, "CHF", C_BASIS, True, 123),
        ),
        **more,
    )


@pytest.mark.parametrize(
    ("language", "written", "corrected"),
    [
        (
            "fr",
            "Le tort moral est de CHF 24'660 à 27'400, soit CHF 180 à 200 "
            "par jour, par analogie [S3] [S4].",
            "Le tort moral est de CHF 13'700 à 27'400, soit CHF 100 à 200 "
            "par jour, par analogie [S3] [S4].",
        ),
        (
            "de",
            "Die Genugtuung beträgt CHF 24'660 bis 27'400, also CHF 180 bis "
            "200 pro Tag [S3] [S4].",
            "Die Genugtuung beträgt CHF 13'700 bis 27'400, also CHF 100 bis "
            "200 pro Tag [S3] [S4].",
        ),
        (
            "it",
            "Il torto morale è di CHF 24'660 a 27'400, con una tariffa "
            "giornaliera di CHF 180 a 200.",
            "Il torto morale è di CHF 13'700 a 27'400, con una tariffa "
            "giornaliera di CHF 100 a 200.",
        ),
        (
            "it",
            "Il torto morale è di CHF 24'660 a 27'400, con un importo "
            "giornaliero di CHF 180 a 200.",
            "Il torto morale è di CHF 13'700 a 27'400, con un importo "
            "giornaliero di CHF 100 a 200.",
        ),
        (
            "en",
            "Compensation is CHF 24'660 to 27'400, at CHF 180 to 200 per day.",
            "Compensation is CHF 13'700 to 27'400, at CHF 100 to 200 per day.",
        ),
    ],
)
def test_the_daily_rates_of_the_prose_follow_the_calculation(
    language: str, written: str, corrected: str
) -> None:
    memo = _low_line(written)
    memo["risks"] = [written]
    memo["amounts"]["summary"] = written
    check_calculation(memo, _low_sources(), lambda key, **v: None, language)
    assert memo["short_answer"].startswith(corrected)
    assert memo["risks"] == [corrected]
    assert memo["amounts"]["summary"] == corrected


@pytest.mark.parametrize(
    ("language", "written", "corrected"),
    [
        (
            "fr",
            "Une base de CHF 24'660 à 27'400 résulte des taux genevois de "
            "CHF 180 et 200 par jour [S3] [S4].",
            "Une base de CHF 13'700 à 27'400 résulte des taux genevois de "
            "CHF 100 et 200 par jour [S3] [S4].",
        ),
        (
            "de",
            "Die Ansätze von CHF 180 und CHF 200 pro Tag ergeben CHF 24'660 "
            "bis 27'400.",
            "Die Ansätze von CHF 100 und CHF 200 pro Tag ergeben CHF 13'700 "
            "bis 27'400.",
        ),
        # What two decisions awarded, without the client's figures.
        (
            "fr",
            "Genève a alloué CHF 180 et 200 par jour [S3] [S4].",
            "Genève a alloué CHF 180 et 200 par jour [S3] [S4].",
        ),
    ],
)
def test_two_rates_written_as_a_list_follow_the_calculation(
    language: str, written: str, corrected: str
) -> None:
    memo = _low_line("")
    memo["risks"] = [written]
    check_calculation(memo, _low_sources(), lambda key, **v: None, language)
    assert memo["risks"] == [corrected]


@pytest.mark.parametrize(
    "award",
    [
        "Dans un cas de 262 jours, la Chambre a alloué CHF 180 par jour [S4].",
        "La pratique descend à CHF 180 par jour [S4].",
        "La pratique va de CHF 180 à 200 par jour [S3] [S4].",
    ],
)
def test_a_decisions_own_rate_is_not_rewritten(award: str) -> None:
    memo = _low_line("")
    memo["risks"] = [award]
    seen: list[str] = []
    check_calculation(
        memo, _low_sources(), lambda key, **v: seen.append(key), "fr"
    )
    assert memo["risks"] == [award]
    assert "warn.calculation_figure_kept" not in seen


@pytest.mark.parametrize(
    ("text", "rates"),
    [
        (
            "La Chambre, en considérant qu'il n'y avait pas de motif de "
            "déroger au montant de base de CHF 100.-, avait donc violé le "
            "droit fédéral.",
            {100.0},
        ),
        (
            "L'arrêt constate une violation du droit fédéral, la cour ayant "
            "retenu un montant de base de 100 fr., alors que l'indemnité est "
            "de 200 fr. par jour.",
            {100.0},
        ),
        (
            "Mit einem Tagesansatz von CHF 100 verletzte die Vorinstanz "
            "Bundesrecht.",
            {100.0},
        ),
        ("Der Ansatz von CHF 100 pro Tag ist bundesrechtswidrig.", {100.0}),
        (
            "Applicando CHF 100 al giorno, la Corte ha violato il diritto "
            "federale.",
            {100.0},
        ),
        ("A rate of CHF 100 per day violates federal law.", {100.0}),
        # Denied, argued, or of another sum.
        ("Le taux de CHF 100 par jour ne viole pas le droit fédéral.", set()),
        ("Ein Ansatz von CHF 100 pro Tag verletzt kein Bundesrecht.", set()),
        (
            "Le recourant soutient que CHF 100 par jour viole le droit "
            "fédéral.",
            set(),
        ),
        ("Il a violé la loi et doit CHF 100 de frais.", set()),
    ],
)
def test_a_rate_held_contrary_to_the_law_is_found(
    text: str, rates: set[float]
) -> None:
    assert rejected_rates(text) == rates


@pytest.mark.parametrize("language", ["fr", "de", "it", "en"])
def test_a_low_rate_later_held_unlawful_keeps_a_reservation(
    language: str,
) -> None:
    def checked(later: str) -> tuple[dict[str, Any], list[str]]:
        memo, seen = _low_line("CHF 27'400 [S3]."), []
        check_calculation(
            memo,
            _low_sources(
                dates={"S5": "2013-12-30", "S3": later},
                rejected=(("S3", 100.0),),
            ),
            lambda key, **v: seen.append(key),
            language,
        )
        return memo, seen

    note = t(
        "calculation.base_reserved", language, rate="CHF 100", markers="[S3]"
    )
    memo, seen = checked("2015-07-20")
    calculation = memo["amounts"]["calculation"]
    assert (calculation["low"], calculation["high"]) == (13700, 27400)
    assert note in memo["short_answer"]
    assert note in calculation["text"]
    assert "warn.calculation_base_reserved" in seen
    # An older decision reserves nothing.
    memo, seen = checked("2010-01-01")
    assert note not in memo["short_answer"]
    assert "warn.calculation_base_reserved" not in seen


@pytest.mark.parametrize("language", ["fr", "de", "it", "en"])
def test_the_engine_s_note_on_the_bounds_is_no_unsupported_claim(
    language: str,
) -> None:
    bounds = t("calculation.range_note_bounds", language)
    note = t(
        "calculation.range_note_base",
        language,
        rate="CHF 100",
        markers="[S1]",
        awarded="CHF 30 [S1]",
        result="CHF 1 - 2",
    )
    assert note.endswith(bounds)
