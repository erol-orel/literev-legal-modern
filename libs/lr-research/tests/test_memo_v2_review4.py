"""The memo v2 rules the fourth review found too broad or too narrow.

Each test names the defect it guards against (docs/legal-research.md,
"Memo v2 fields"): a comparable's award rewritten as the client's figure
(C4), a half month in the question, a range of the client's kept for an
end a decision awarded, wrong figures outside page 1, sums of the question
written in words, passive claims, case law said from memory, and a range
recomputed to one sum. Fixtures are trimmed and anonymised: no test calls
a model.
"""

from __future__ import annotations

from typing import Any

import pytest

from test_memo_v2_review3 import G1_QUESTION, RATE, _calc_memo, _component

from lr_research.content_rules import CalculationSources, check_calculation
from lr_research.text import durations_in_days, find_durations, money_values
from lr_research.verifying import _Log, remove_case_law_sentences

LOW_RATE = "100 fr. par jour pour une longue détention"
GE_KEYS = {"S2": frozenset({"cant:ACPR20999001"})}


def _g1(
    short_answer: str,
    *,
    total: tuple[float, float] = (30000, 30000),
    quantity: float = 137,
    rate: float = 200,
    low_rate: bool = False,
    amounts: dict[str, frozenset[float]] | None = None,
    keys: dict[str, frozenset[str]] | None = None,
    question: str = G1_QUESTION,
    memo: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """A G1 calculation (``quantity`` days at CHF 200 [S1], from CHF 100
    [S4] when ``low_rate``) whose model wrote ``total``, checked; the memo
    and the warning keys."""
    component = _component(
        quantity, rate, rate_ids=["S1"], ids=["S1"], stated=total
    )
    if low_rate:
        component["low_rate"] = {
            "amount": 100,
            "currency": "CHF",
            "unit": "per_day",
            "citations": ["S4"],
        }
    checked = _calc_memo([component], short_answer, total)
    checked["amounts"]["calculation"]["citations"] = ["S1"]
    checked.update(memo or {})
    warnings: list[str] = []
    check_calculation(
        checked,
        CalculationSources(
            {"S1": [RATE], "S4": [LOW_RATE]},
            question,
            amounts or {},
            keys or {},
        ),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    return checked, warnings


# C4: a comparable's award is not the client's figure --------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        # Named without a marker (C4: c4_named).
        "Dans l'ACPR/9001/2099, la Chambre pénale de recours retient CHF "
        "14'000.",
        # A past award, in each language, without a marker.
        "La Chambre pénale de recours a alloué CHF 14'000 à la recourante.",
        "La Chambre pénale de recours a accordé CHF 14'000.",
        "Das Obergericht hat dem Beschwerdeführer CHF 14'000 zugesprochen.",
        "Il Tribunale d'appello ha riconosciuto fr. 14'000 al ricorrente.",
        "Il Tribunale ha accordato fr. 14'000.",
        "The court awarded CHF 14'000 to the appellant.",
        "The appellant was allocated CHF 14'000.",
        # A sum for another duration than the client's 137 days.
        "Comparable genevois : CHF 14'000 pour 70 jours.",
    ],
)
def test_a_sentence_speaking_of_a_comparable_keeps_its_award(
    sentence: str,
) -> None:
    memo, warnings = _g1(
        f"La cliente peut obtenir CHF 14'000 [S1]. {sentence}",
        total=(14000, 14000),
        amounts={"S2": frozenset({14000.0})},
        keys=GE_KEYS,
    )
    assert memo["short_answer"] == (
        f"La cliente peut obtenir CHF 27'400 [S1]. {sentence}"
    )
    assert "warn.calculation_figure_is_award" in warnings
    assert "warn.calculation_figure_kept" in warnings


@pytest.mark.parametrize(
    "sentence",
    [
        # The client is the subject of the award.
        "Vous avez été alloué CHF 30'000 par le tribunal.",
        "Your client was awarded CHF 30'000.",
        # A prospective award.
        "Le tribunal devrait allouer CHF 30'000.",
        "The client may be awarded CHF 30'000.",
        # A sum for the client's own 137 days.
        "L'indemnité est de CHF 30'000 pour 137 jours.",
    ],
)
def test_the_clients_figure_is_corrected_whatever_it_cites(
    sentence: str,
) -> None:
    memo, warnings = _g1(
        sentence,
        amounts={"S2": frozenset({14000.0})},
        keys=GE_KEYS,
    )
    assert memo["short_answer"] == sentence.replace("30'000", "27'400")
    assert "warn.calculation_figure_is_award" not in warnings


def test_a_quoted_figure_stays_unreported() -> None:
    sentence = "Le TF retient « une indemnité de CHF 30'000 » [S1]."
    memo, warnings = _g1(sentence)
    assert memo["short_answer"] == sentence
    assert "warn.calculation_figure_kept" not in warnings


def test_an_undetermined_calculation_keeps_a_comparables_award() -> None:
    sentence = (
        "La Chambre pénale de recours a alloué CHF 30'000 pour 70 jours."
    )
    memo, _ = _g1(
        f"La cliente peut obtenir CHF 30'000 [S1]. {sentence}",
        rate=250,
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert memo["short_answer"].startswith(
        f"La cliente peut obtenir [montant à chiffrer] [S1]. {sentence}"
    )


# Half months in the question --------------------------------------------------

HALF_MONTHS = [
    "4,5 mois",
    "4.5 mois",
    "4,5 Monate",
    "4.5 Monate",
    "4,5 mesi",
    "4.5 months",
    "quatre mois et demi",
    "4 mois et demi",
    "4 mois ½",
    "4½ mois",
    "viereinhalb Monate",
    "vier einhalb Monate",
    "4½ Monate",
    "4 1/2 Monate",
    "quattro mesi e mezzo",
    "quattro mesi e ½",
    "four and a half months",
]


@pytest.mark.parametrize("wording", HALF_MONTHS)
def test_a_half_month_counts_as_half_a_month(wording: str) -> None:
    durations = find_durations(f"Détention de {wording}.")
    assert [(d.unit, sorted(d.values)) for d in durations] == [
        ("month", [4.5])
    ]
    # 28 to 31 days a month, a half month counted the same way.
    days = durations_in_days(wording)
    assert (min(days), max(days)) == (126.0, 140.0)


@pytest.mark.parametrize(
    ("text", "unit", "value"),
    [
        ("un an et demi", "year", 1.5),
        ("anderthalb Jahre", "year", 1.5),
        ("eineinhalb Jahre", "year", 1.5),
        ("1½ Jahre", "year", 1.5),
        ("un anno e mezzo", "year", 1.5),
        ("ein halbes Jahr", "year", 0.5),
        ("half a year", "year", 0.5),
        ("deux semaines et demie", "week", 2.5),
        ("zweieinhalb Wochen", "week", 2.5),
        ("two and a half weeks", "week", 2.5),
        ("un mois et demi", "month", 1.5),
        ("mezzo mese", "month", 0.5),
    ],
)
def test_half_years_and_weeks_count(
    text: str, unit: str, value: float
) -> None:
    assert [(d.unit, sorted(d.values)) for d in find_durations(text)] == [
        (unit, [value])
    ]


def test_a_half_after_a_range_goes_to_its_last_end() -> None:
    for text in ("deux à trois mois et demi", "zwei bis dreieinhalb Monate"):
        assert [sorted(d.values) for d in find_durations(text)] == [[2.0, 3.5]]


def test_months_and_days_add_up() -> None:
    assert 137.0 in durations_in_days("4 mois et 15 jours de détention")
    assert 137.0 in durations_in_days("vier Monate und zwei Wochen Haft")
    assert 137.0 not in durations_in_days("4 mois de détention")


@pytest.mark.parametrize("wording", HALF_MONTHS)
def test_g1_the_right_memo_stays_determined_for_each_wording(
    wording: str,
) -> None:
    question = G1_QUESTION.replace("4,5 mois", wording)
    sentence = "La cliente peut obtenir CHF 27'400 [S1]."
    memo, _ = _g1(sentence, total=(27400, 27400), question=question)
    assert memo["amounts"]["calculation"]["determined"] is True
    assert memo["short_answer"] == sentence


def test_g1_four_months_is_not_four_and_a_half() -> None:
    # Review 4: « quatre mois et demi » read as 4 months grounded a wrong
    # 120-day memo (CHF 24'000).
    question = G1_QUESTION.replace("4,5 mois", "quatre mois et demi")
    memo, _ = _g1(
        "La cliente peut obtenir CHF 24'000 [S1].",
        total=(24000, 24000),
        quantity=120,
        question=question,
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is False
    assert "24'000" not in memo["short_answer"]


# A range of the client's follows the calculation -------------------------------


def test_a_range_of_the_clients_follows_the_calculation() -> None:
    # Review 4 (lo_vd): the low end equal to S4's award kept the range.
    comparable = (
        "Le Tribunal cantonal vaudois a alloué CHF 15'000 pour 150 jours [S4]."
    )
    memo, _ = _g1(
        "Pour 137 jours, l'indemnité se situe entre CHF 15'000 et CHF "
        f"27'400 [S1] [S4]. {comparable}",
        total=(15000, 27400),
        low_rate=True,
        amounts={"S4": frozenset({15000.0})},
    )
    assert memo["short_answer"] == (
        "Pour 137 jours, l'indemnité se situe entre CHF 13'700 et CHF "
        f"27'400 [S1] [S4]. {comparable}"
    )


def test_a_range_of_the_clients_citing_another_decision_is_corrected() -> None:
    memo, _ = _g1(
        "L'indemnité se situe entre CHF 15'000 et CHF 27'400 [S9]. "
        "Le comparable retient CHF 15'000 [S9].",
        total=(15000, 27400),
        low_rate=True,
    )
    assert memo["short_answer"] == (
        "L'indemnité se situe entre CHF 13'700 et CHF 27'400 [S9]. "
        "Le comparable retient CHF 15'000 [S9]."
    )


# The whole memo, not page 1 only ----------------------------------------------


def _rest(figure: str) -> dict[str, Any]:
    return {
        "issues": [
            {
                "id": "I1",
                "analysis": (
                    f"Selon le TF, « une indemnité de CHF {figure} » [S1]. "
                    f"Pour 137 jours, l'estimation est de CHF {figure} [S1]."
                ),
                "conclusion": f"Réparation de l'ordre de CHF {figure} [S1].",
                "citations": ["S1"],
            }
        ],
        "arguments": {
            "for": [{"text": f"CHF {figure} sont dus [S1].", "citations": []}],
            "against": [],
        },
        "court_preparation": {
            "evidence": [f"Chiffrer le tort moral à CHF {figure}"],
            "pleading_outline": [f"Conclure à CHF {figure}"],
        },
        "risks": [
            "Risque principal.",
            f"Réduction possible des CHF {figure}.",
        ],
        "draft": {"title": "", "outline": [f"Chiffrer à CHF {figure}"]},
    }


def _texts(memo: dict[str, Any]) -> list[str]:
    issue = memo["issues"][0]
    return [
        issue["analysis"].split("» [S1]. ")[1],
        issue["conclusion"],
        memo["arguments"]["for"][0]["text"],
        *memo["court_preparation"]["evidence"],
        *memo["court_preparation"]["pleading_outline"],
        memo["risks"][1],
        *memo["draft"]["outline"],
    ]


def test_wrong_figures_are_corrected_outside_page_one() -> None:
    memo, _ = _g1("", memo=_rest("30'000"))
    for text in _texts(memo):
        assert "27'400" in text and "30'000" not in text
    # A quotation stays as the source wrote it.
    assert "« une indemnité de CHF 30'000 »" in memo["issues"][0]["analysis"]


def test_undetermined_figures_leave_the_whole_memo() -> None:
    memo, _ = _g1("", rate=250, memo=_rest("30'000"))
    for text in _texts(memo):
        assert "[montant à chiffrer]" in text and "30'000" not in text


# Sums of the question written in words -----------------------------------------


@pytest.mark.parametrize(
    "claim",
    [
        "trente mille francs",
        "30 000.-",
        "30k",
        "CHF 30'000.\N{EN DASH}",
        "Fr. 30'000.\N{EM DASH}",
        "30 000 fr.",
        "dreissigtausend Franken",
        "trentamila franchi",
        "thirty thousand francs",
    ],
)
def test_the_clients_claim_in_words_stays_when_undetermined(
    claim: str,
) -> None:
    assert 30000.0 in money_values(f"Elle réclame {claim} de tort moral.")
    sentence = "La cliente réclame CHF 30'000 [S1]."
    memo, _ = _g1(
        sentence, rate=250, question=f"{G1_QUESTION} Elle réclame {claim}."
    )
    assert memo["amounts"]["calculation"]["determined"] is False
    assert memo["short_answer"].startswith(sentence)


def test_spelled_sums_add_up() -> None:
    assert money_values("vingt-cinq mille francs") == {25000.0}
    assert money_values("deux cent mille francs") == {200000.0}
    assert money_values("fünfundzwanzigtausend Franken") == {25000.0}
    assert money_values("un million de francs") == {1000000.0}
    # An article and a numbered list are no sums.
    assert money_values("art. 30k CO") == set()
    assert money_values("1.- Le recours est admis.") == set()


# Passive claims --------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "Une indemnité de CHF 30'000 peut être réclamée [S1].",
        "Le montant réclamé sera de CHF 30'000 [S1].",
        "Als Genugtuung können CHF 30'000 verlangt werden [S1].",
        "Si chiede il pagamento di fr. 30'000 [S1].",
        "CHF 30'000 can be claimed [S1].",
    ],
)
def test_a_passive_claim_without_the_client_is_corrected(
    sentence: str,
) -> None:
    memo, _ = _g1(sentence)
    assert memo["short_answer"] == sentence.replace("30'000", "27'400")


@pytest.mark.parametrize(
    "sentence",
    [
        "Une indemnité de CHF 30'000 peut être réclamée par la cliente [S1].",
        "Von Ihrer Mandantin können CHF 30'000 verlangt werden [S1].",
        "La cliente réclame CHF 30'000 [S1].",
        "La cliente a réclamé CHF 30'000 [S1].",
    ],
)
def test_the_clients_own_claim_stays(sentence: str) -> None:
    memo, _ = _g1(sentence)
    assert memo["short_answer"] == sentence


# Case law said from memory ---------------------------------------------------

SUMS = frozenset({30000.0, 3000.0})


@pytest.mark.parametrize(
    "sentence",
    [
        "Le Tribunal fédéral examine librement l'application du droit "
        "fédéral (art. 95 LTF) [L5].",
        "La Chambre pénale d'appel a confirmé en 2024 l'indemnité de CHF "
        "6'000 allouée à votre mandante.",
        "Das Obergericht reduzierte die Genugtuung Ihres Klienten auf CHF "
        "8'000.",
        "Il Tribunale federale applica d'ufficio il diritto (art. 106 cpv. 1 "
        "LTF) [L5].",
        "Il Tribunale federale esamina liberamente l'applicazione del diritto "
        "federale (art. 95 LTF) [L5].",
    ],
)
def test_a_statute_or_a_fact_of_the_case_stays(sentence: str) -> None:
    kept = remove_case_law_sentences(
        sentence, _Log("fr"), statute_backed=True, statute_sums=SUMS
    )
    assert kept == sentence


@pytest.mark.parametrize(
    "sentence",
    [
        "Die Instanzen setzen den Tagessatz üblicherweise auf CHF 200 fest "
        "[L1].",
        "Die Gerichte erachten einen Tagessatz von CHF 200 als angemessen "
        "[L1].",
        "Die Gerichte gehen in der Regel von CHF 200 pro Tag aus [L1].",
        "Die Gerichte legen den Tagessatz in der Regel bei CHF 200 fest [L1].",
        "Die Gerichte billigen in der Regel CHF 200 pro Tag zu [L1].",
        "Die Gerichte veranschlagen den Tagessatz regelmässig mit CHF 200 "
        "[L1].",
        "I tribunali dimezzano abitualmente l'indennità in caso di colpa "
        "concomitante [L3].",
        "I tribunali stabiliscono di regola un'indennità di fr. 200 al giorno "
        "[L1].",
        "I tribunali assegnano solitamente fr. 200 al giorno [L1].",
        "I giudici calcolano di regola l'indennità in base a fr. 200 al "
        "giorno [L1].",
    ],
)
def test_a_courts_practice_needs_a_decision(sentence: str) -> None:
    kept = remove_case_law_sentences(
        sentence, _Log("fr"), statute_backed=True, statute_sums=SUMS
    )
    assert kept == ""


# A range recomputed to one sum -----------------------------------------------


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        (
            "L'indemnité pourrait atteindre entre CHF 20'000 et 30'000 [S1].",
            "L'indemnité pourrait atteindre CHF 27'400 [S1].",
        ),
        (
            "Le tort moral représente entre CHF 20'000 et 30'000 [S1].",
            "Le tort moral représente CHF 27'400 [S1].",
        ),
        (
            "Il faut compter entre CHF 20'000 et 30'000 [S1].",
            "Il faut compter CHF 27'400 [S1].",
        ),
        (
            "De CHF 20'000 à 30'000 peuvent être alloués [S1].",
            "CHF 27'400 peuvent être alloués [S1].",
        ),
        (
            "Il est réaliste d'obtenir de CHF 20'000 à 30'000 [S1].",
            "Il est réaliste d'obtenir CHF 27'400 [S1].",
        ),
        (
            "Le juge allouera vraisemblablement entre CHF 20'000 et 30'000 "
            "[S1].",
            "Le juge allouera vraisemblablement CHF 27'400 [S1].",
        ),
        (
            "Une demande de CHF 20'000 à 30'000 est réaliste [S1].",
            "Une demande de CHF 27'400 est réaliste [S1].",
        ),
        (
            "Die Genugtuung dürfte zwischen CHF 20'000 und 30'000 betragen "
            "[S1].",
            "Die Genugtuung dürfte CHF 27'400 betragen [S1].",
        ),
        (
            "Die Genugtuung dürfte sich zwischen CHF 20'000 und 30'000 "
            "bewegen [S1].",
            "Die Genugtuung dürfte sich um CHF 27'400 bewegen [S1].",
        ),
        (
            "Es kann zwischen CHF 20'000 und 30'000 verlangt werden [S1].",
            "Es kann CHF 27'400 verlangt werden [S1].",
        ),
        (
            "Von CHF 20'000 bis 30'000 sind realistisch [S1].",
            "CHF 27'400 sind realistisch [S1].",
        ),
        (
            "Die Mandantin kann mit zwischen CHF 20'000 und 30'000 rechnen "
            "[S1].",
            "Die Mandantin kann mit CHF 27'400 rechnen [S1].",
        ),
        (
            "L'indennità si aggira tra fr. 20'000 e 30'000 [S1].",
            "L'indennità si aggira intorno a fr. 27'400 [S1].",
        ),
        (
            "Da fr. 20'000 a 30'000 possono essere riconosciuti [S1].",
            "Fr. 27'400 possono essere riconosciuti [S1].",
        ),
        (
            "L'indennità potrebbe raggiungere tra fr. 20'000 e 30'000 [S1].",
            "L'indennità potrebbe raggiungere fr. 27'400 [S1].",
        ),
    ],
)
def test_a_collapsed_range_reads_as_one_sum(
    sentence: str, expected: str
) -> None:
    # Both ends recomputed to 27'400: one sum.
    memo, _ = _g1(sentence, total=(20000, 30000))
    assert memo["short_answer"] == expected
