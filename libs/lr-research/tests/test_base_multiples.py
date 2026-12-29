"""A head counted in a base the question does not give (« 2 à 4 mois de
salaire »), and the key questions asked for an amount.

A dismissal question gave no salary: the writer could give no rate, left
the calculation without lines, and the memo said the calculation gave
« neither the duration nor the rate ». The line is now written in units of
the missing base, its multiples grounded like quantities (a cited
decision's multiples, a cited statute's maximum, never above it), and the
lawyer is asked for the base. Fixtures are invented: no test calls a model.
"""

from __future__ import annotations

from typing import Any

import pytest

from lr_research.content_rules import (
    AwardedMultiple,
    CalculationSources,
    base_multiples,
    check_calculation,
    practice_range,
)
from lr_research.i18n import t
from lr_research.intake import AMOUNT_NOTE, asks_for_amount, key_questions
from lr_research.verifying import SourceIndex, calculation_sources
from lr_research.writing import _calculation

QUESTION = (
    "Une employée licenciée après un arrêt maladie soutient que le congé "
    "est abusif. Quelles indemnités peut-elle obtenir et dans quels délais ?"
)
# A statute capping the indemnity at a number of months of the base.
CAP_FR = (
    "3 L'indemnité est fixée par le juge, compte tenu de toutes les "
    "circonstances; toutefois, elle ne peut dépasser le montant "
    "correspondant à six mois de salaire du travailleur."
)
POINT = "Une indemnité correspondant à quatre mois de salaire est équitable."


def _warns() -> tuple[list[tuple[str, dict[str, object]]], Any]:
    seen: list[tuple[str, dict[str, object]]] = []

    def warn(key: str, **values: object) -> None:
        seen.append((key, values))

    return seen, warn


def _line(
    quantity: float | None,
    high: float | None,
    ids: list[str],
    *,
    base: str = "salaire",
) -> dict[str, Any]:
    return {
        "label": "Indemnité pour congé abusif",
        "basis": "",
        "quantity": quantity,
        "quantity_high": high,
        "unit": "month",
        "base": base,
        "rate": None,
        "low_rate": None,
        "low": None,
        "high": None,
        "citations": ids,
    }


def _memo(components: list[dict[str, Any]], **calc: Any) -> dict[str, Any]:
    return {
        "short_answer": "",
        "facts": {"missing_facts": []},
        "to_complete": [
            {
                "theme": "Congé",
                "stakes": "abus",
                "questions": ["Date de la notification du congé ?"],
                "documents": [],
            }
        ],
        "amounts": {
            "calculation": {
                "text": "",
                "components": components,
                "low": None,
                "high": None,
                "currency": "CHF",
                "interest": "",
                "citations": [],
                **calc,
            }
        },
    }


def _sources(multiples: dict[str, set[float]] | None = None) -> Any:
    return CalculationSources(
        {"L1": [CAP_FR], "S1": [POINT]},
        QUESTION,
        multiples={
            source_id: frozenset(("month", value) for value in values)
            for source_id, values in (multiples or {"S1": {2, 4}}).items()
        },
    )


def test_a_line_in_months_of_a_missing_base_says_what_is_missing() -> None:
    memo = _memo([_line(2, 4, ["S1", "L1"])])
    seen, warn = _warns()
    determined = check_calculation(memo, _sources(), warn, "fr")
    calculation = memo["amounts"]["calculation"]
    assert determined == set()
    assert calculation["determined"] is False
    reason = t("calculation.missing_base", "fr", base="salaire")
    assert calculation["reason"] == reason
    assert "la durée et le taux" not in calculation["text"]
    assert (
        "Indemnité pour congé abusif : 2 à 4 mois de salaire [S1] [L1]."
        in calculation["text"]
    )
    line = calculation["components"][0]
    assert (line["quantity"], line["quantity_high"]) == (2, 4)
    assert (line["low"], line["high"]) == (None, None)
    assert calculation["missing_bases"] == ["salaire"]
    # The lawyer is asked for the base.
    question = t("calculation.base_question", "fr", base="salaire")
    assert memo["to_complete"][-1]["questions"] == [question]
    assert memo["to_complete"][-1]["stakes"] == "Indemnité pour congé abusif"
    assert memo["facts"]["missing_facts"] == [question]
    assert ("warn.calculation_undetermined", {"reason": reason}) in seen


def test_a_base_already_asked_for_is_not_asked_again() -> None:
    memo = _memo([_line(2, 4, ["S1", "L1"])])
    memo["to_complete"][0]["questions"].append("Salaire mensuel brut ?")
    check_calculation(memo, _sources(), _warns()[1], "fr")
    assert len(memo["to_complete"]) == 1


@pytest.mark.parametrize(
    ("quantity", "high", "ids"),
    [
        # A multiple no cited decision gives.
        (2, 5, ["S1", "L1"]),
        # The decision's multiples, but the line does not cite it.
        (2, 4, ["L1"]),
        # One invented multiple.
        (3, None, ["S1"]),
        # The whole range above the statute's maximum.
        (7, 9, ["S1", "L1"]),
    ],
)
def test_a_multiple_no_source_gives_is_dropped(
    quantity: float, high: float | None, ids: list[str]
) -> None:
    memo = _memo([_line(quantity, high, ids)])
    check_calculation(memo, _sources(), _warns()[1], "fr")
    calculation = memo["amounts"]["calculation"]
    line = calculation["components"][0]
    assert (line["quantity"], line["quantity_high"]) == (None, None)
    assert calculation["reason"] == t("calculation.no_multiple", "fr")
    assert "mois de salaire" not in calculation["text"]
    # The base is still missing: the lawyer is asked for it.
    assert calculation["missing_bases"] == ["salaire"]


def test_a_multiple_never_exceeds_the_cited_statutes_maximum() -> None:
    # 2 to 8 months, the decision giving 8, the cited article capping at 6.
    memo = _memo([_line(2, 8, ["S1", "L1"])])
    seen, warn = _warns()
    check_calculation(memo, _sources({"S1": {2, 8}}), warn, "fr")
    calculation = memo["amounts"]["calculation"]
    line = calculation["components"][0]
    assert (line["quantity"], line["quantity_high"]) == (2, 6)
    assert "2 à 6 mois de salaire" in calculation["text"]
    assert any(key == "warn.calculation_multiple_capped" for key, _ in seen)


def test_a_line_giving_only_the_statutes_maximum_runs_from_zero() -> None:
    memo = _memo([_line(None, 6, ["L1"])])
    check_calculation(memo, _sources(), _warns()[1], "fr")
    calculation = memo["amounts"]["calculation"]
    assert "au plus 6 mois de salaire [L1]" in calculation["text"]
    assert calculation["reason"] == t(
        "calculation.missing_base", "fr", base="salaire"
    )


def test_a_line_in_a_base_beside_a_determined_line_keeps_its_figure() -> None:
    rate_line = {
        "label": "Salaire du délai de congé",
        "basis": "",
        "quantity": 3,
        "quantity_high": None,
        "unit": "month",
        "base": "",
        "rate": {
            "amount": 6000,
            "currency": "CHF",
            "unit": "per_month",
            "citations": [],
        },
        "low_rate": None,
        "low": 18000,
        "high": 18000,
        "citations": [],
    }
    question = f"{QUESTION} Préavis de trois mois, salaire mensuel CHF 6'000."
    sources = CalculationSources(
        {"L1": [CAP_FR]},
        question,
        multiples={"S1": frozenset({("month", 2.0), ("month", 4.0)})},
    )
    memo = _memo([rate_line, _line(2, 4, ["S1", "L1"])])
    seen, warn = _warns()
    determined = check_calculation(memo, sources, warn, "fr")
    calculation = memo["amounts"]["calculation"]
    # Research 222: the line with a sum stays the calculation's figure, the
    # base line is added as a head to complete.
    assert calculation["determined"] is True
    assert (calculation["low"], calculation["high"]) == (18000, 18000)
    assert determined == {18000.0}
    assert [c["label"] for c in calculation["components"]] == [
        "Salaire du délai de congé",
        "Indemnité pour congé abusif",
    ]
    assert calculation["missing_bases"] == ["salaire"]
    text = calculation["text"]
    assert "18'000" in text
    assert t("calculation.missing_base_more", "fr", base="salaire") in text
    assert "2 à 4 mois de salaire [S1] [L1]" in text
    assert not any(key == "warn.calculation_undetermined" for key, _ in seen)


def test_a_special_cases_lower_maximum_does_not_cap_the_line() -> None:
    # Research 222, art. 336a CO: six months' salary (al. 2), two for one
    # ground of dismissal (al. 3); which case is the client's, the engine
    # cannot tell, so the line keeps up to the rule's six.
    special = (
        "4 En cas de congé abusif au sens d'une autre lettre, l'indemnité "
        "ne peut s'élever au maximum qu'au montant correspondant à deux "
        "mois de salaire du travailleur."
    )
    sources = CalculationSources(
        {"L1": [f"{CAP_FR}\n{special}"]},
        QUESTION,
        multiples={},
    )
    memo = _memo([_line(0, 6, ["L1"])])
    seen, warn = _warns()
    check_calculation(memo, sources, warn, "fr")
    line = memo["amounts"]["calculation"]["components"][0]
    assert line["quantity_high"] == 6
    assert not any(
        key == "warn.calculation_multiple_capped" for key, _ in seen
    )


def test_no_line_with_the_missing_base_named() -> None:
    memo = _memo([], missing_bases=["salaire mensuel"])
    check_calculation(memo, _sources(), _warns()[1], "fr")
    calculation = memo["amounts"]["calculation"]
    assert calculation["reason"] == t(
        "calculation.missing_base", "fr", base="salaire mensuel"
    )
    assert memo["to_complete"][-1]["theme"] == "Chiffrage"


def test_no_line_and_no_base_is_still_incomplete() -> None:
    memo = _memo([])
    check_calculation(memo, _sources(), _warns()[1], "fr")
    calculation = memo["amounts"]["calculation"]
    assert calculation["reason"] == t("calculation.incomplete", "fr")
    assert calculation["missing_bases"] == []
    assert len(memo["to_complete"]) == 1


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("une indemnité de trois mois de salaire", {("month", 3.0)}),
        ("die Entschädigung beträgt sechs Monatslöhne", {("month", 6.0)}),
        ("un'indennità di due mesi di stipendio", {("month", 2.0)}),
        ("two months' rent", {("month", 2.0)}),
        ("30 jours de salaire", {("day", 30.0)}),
        # A duration alone is no multiple of a base.
        ("un délai de congé de trois mois", set()),
        ("trois mois. Le salaire était de 6'000", set()),
    ],
)
def test_the_multiples_a_text_states(
    text: str, found: set[tuple[str, float]]
) -> None:
    assert base_multiples(text) == found


def test_a_decisions_multiples_come_from_its_awards_and_points() -> None:
    memo = {
        "case_law": [
            {
                "id": "S1",
                "quote": "",
                "quote_verified": False,
                "points": [{"quote": POINT}],
                "amounts": [
                    {
                        "amount": 12000,
                        "currency": "CHF",
                        "context": "indemnité pour congé abusif",
                        "kind": "awarded",
                        "months": 2,
                    },
                    {
                        "amount": 30000,
                        "currency": "CHF",
                        "context": "réclamé : cinq mois de salaire",
                        "kind": "claimed",
                        "months": 5,
                    },
                ],
            }
        ]
    }
    sources = calculation_sources(memo, SourceIndex([], []), QUESTION)
    assert sources.multiples == {
        "S1": frozenset({("month", 2.0), ("month", 4.0)})
    }


def test_the_writer_names_the_base_of_a_line_without_rate() -> None:
    calculation = _calculation(
        {
            "components": [
                {
                    "label": "Indemnité",
                    "quantity": 2,
                    "quantity_high": 4,
                    "unit": "month",
                    "rate": None,
                    "base": "salaire",
                },
                {
                    "label": "Salaire",
                    "quantity": 3,
                    "unit": "month",
                    "rate": {"amount": 6000},
                    "base": "salaire",
                },
                {"label": "Rien", "rate": None},
            ],
            "missing_bases": "salaire",
        }
    )
    assert calculation is not None
    first, second = calculation["components"]
    assert first["base"] == "salaire"
    assert first["rate"] is None
    # A line with a rate is counted in money, not in a base.
    assert second["base"] == ""
    assert calculation["missing_bases"] == ["salaire"]
    # Only the missing base: still a calculation.
    assert _calculation({"missing_bases": ["loyer"]}) is not None


# The key questions --------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "amount"),
    [
        (QUESTION, True),
        ("Welche Entschädigung und Genugtuung kann er verlangen?", True),
        ("Quale risarcimento può ottenere?", True),
        ("How much compensation can she claim?", True),
        ("Le recours est-il recevable et dans quel délai ?", False),
        ("Ist die Kündigung missbräuchlich?", False),
    ],
)
def test_a_question_asking_for_an_amount(question: str, amount: bool) -> None:
    assert asks_for_amount(question) is amount


class _LLM:
    def __init__(self) -> None:
        self.users: list[str] = []
        self.systems: list[str] = []

    def complete_json(self, *, system: str, user: str, **_: Any) -> Any:
        self.systems.append(system)
        self.users.append(user)
        return {"questions": ["A ?", "B ?", "C ?"]}

    def complete_text(self, *, system: str, user: str, **_: Any) -> str:
        raise AssertionError


def test_the_key_questions_ask_for_the_base_of_an_amount() -> None:
    llm = _LLM()
    key_questions(QUESTION, llm)  # type: ignore[arg-type]
    assert AMOUNT_NOTE in llm.users[0]
    assert "base amount" in llm.systems[0]
    llm = _LLM()
    key_questions(
        "Le recours est-il recevable et dans quel délai ?",
        llm,  # type: ignore[arg-type]
    )
    assert AMOUNT_NOTE not in llm.users[0]


def _awards(*awards: tuple[str, float, str, bool]) -> Any:
    return CalculationSources(
        {"L1": [CAP_FR], "S1": [POINT]},
        QUESTION,
        multiples={"S1": frozenset({("month", 2.0), ("month", 4.0)})},
        awarded_multiples=tuple(
            AwardedMultiple(i, "month", value, basis, forum=local)
            for i, value, basis, local in awards
        ),
        forum="GE",
    )


def test_the_practice_of_the_decisions_read_on_the_same_basis() -> None:
    line = {**_line(2, 4, ["S1", "L1"]), "basis": "art. 336a al. 2 CO"}
    sources = _awards(
        ("S2", 1, "CO 336a", False),
        ("S3", 6, "CO 336a 2", True),
        ("S3", 3, "CO 336a", True),  # one decision counts once, at most
        ("S4", 3, "CO 336a + CO 336", False),  # 336 is not cited: out
        ("S5", 3, "CO 337c 3", False),  # another basis: out
        ("S6", 2, "", False),  # no stated basis: out
        ("S7", 4, "CO 336a", False),
    )
    practice = practice_range(line, sources)
    assert practice == {
        "low": 1,
        "high": 6,
        "median": 4,
        "decisions": 3,
        "citations": ["S2", "S7", "S3"],
        "forum": {
            "low": 6,
            "high": 6,
            "median": None,
            "decisions": 1,
            "citations": ["S3"],
            "canton": "GE",
        },
    }
    memo = _memo([line])
    _, warn = _warns()
    check_calculation(memo, sources, warn, "fr")
    calculation = memo["amounts"]["calculation"]
    assert calculation["components"][0]["practice"] == practice
    assert (
        "Les décisions lues sur la même base ont alloué 1 à 6 mois de "
        "salaire, médiane 4 (3 décisions : [S2] [S7] [S3]) ; devant les "
        "tribunaux du canton (GE) : 6 mois [S3]." in calculation["text"]
    )
    for source_id in ("S2", "S7", "S3"):
        assert source_id in calculation["citations"]


def test_one_decision_is_no_practice() -> None:
    line = {**_line(2, 4, ["S1", "L1"]), "basis": "art. 336a CO"}
    sources = _awards(("S2", 3, "CO 336a", False))
    assert practice_range(line, sources) is None
    memo = _memo([line])
    _, warn = _warns()
    check_calculation(memo, sources, warn, "fr")
    calculation = memo["amounts"]["calculation"]
    assert "practice" not in calculation["components"][0]
    assert "décisions lues sur la même base" not in calculation["text"]


def test_the_awards_a_reading_checked_are_the_practice() -> None:
    memo = {
        "case_law": [
            {
                "id": "S1",
                "level": "cantonal",
                "canton": "GE",
                "quote": "",
                "quote_verified": False,
                "points": [],
                "amounts": [
                    {
                        "amount": 12000,
                        "currency": "CHF",
                        "context": "indemnité pour congé abusif",
                        "kind": "awarded",
                        "months": 2,
                        "basis": "art. 336a CO",
                    },
                    {
                        "amount": 30000,
                        "currency": "CHF",
                        "context": "réclamé",
                        "kind": "claimed",
                        "months": 5,
                        "basis": "art. 336a CO",
                    },
                ],
            },
            {
                "id": "S2",
                "level": "federal",
                "quote": "",
                "quote_verified": False,
                "points": [],
                "amounts": [
                    {
                        "amount": 9000,
                        "currency": "CHF",
                        "context": "indemnité",
                        "kind": "awarded",
                        "months": 3,
                    }
                ],
            },
        ]
    }
    sources = calculation_sources(
        memo, SourceIndex([], []), QUESTION, forum="GE"
    )
    assert sources.forum == "GE"
    assert sources.awarded_multiples == (
        AwardedMultiple("S1", "month", 2.0, "CO 336a", forum=True),
    )


@pytest.mark.parametrize("language", ["fr", "de", "it", "en"])
def test_the_practice_sentence_is_no_time_limit(language: str) -> None:
    # « Dans les décisions lues … 6 mois » read as « dans les 6 mois »
    # warned of a time limit without statute (research 225).
    from lr_research.verifying import _DEADLINE_RE

    text = t(
        "calculation.practice",
        language,
        quantity="1 - 6",
        unit="mois",
        base="salaire",
        median="",
        count="2",
        markers="[S1] [S2]",
    )
    assert not _DEADLINE_RE.search(text)


# Art. 336a CO as Fedlex publishes it: six months at most, two in one case.
ART_336A = {
    "fr": (
        "L'indemnité est fixée par le juge, compte tenu de toutes les "
        "circonstances; toutefois, elle ne peut dépasser le montant "
        "correspondant à six mois de salaire du travailleur.\n3 En cas de "
        "congé abusif au sens de l'art. 336, al. 2, let. c, l'indemnité "
        "ne peut s'élever au maximum qu'au montant correspondant à deux "
        "mois de salaire du travailleur."
    ),
    "de": (
        "Die Entschädigung wird vom Richter unter Würdigung aller Umstände "
        "festgesetzt, darf aber den Betrag nicht übersteigen, der dem Lohn "
        "des Arbeitnehmers für sechs Monate entspricht.\n3 Ist die Kündigung "
        "nach Artikel 336 Absatz 2 Buchstabe c missbräuchlich, so darf die "
        "Entschädigung nicht mehr als den Lohn des Arbeitnehmers für zwei "
        "Monate betragen."
    ),
    "it": (
        "L'indennità è stabilita dal giudice, tenuto conto di tutte le "
        "circostanze, ma non può superare l'equivalente di sei mesi di "
        "salario del lavoratore.\n3 Se la disdetta è abusiva perché data nel "
        "quadro di un licenziamento collettivo (art. 336 cpv. 2 lett. c), "
        "l'indennità non può superare l'equivalente di due mesi di "
        "salario del lavoratore."
    ),
}


@pytest.mark.parametrize("language", ["fr", "de", "it"])
def test_a_statutes_maximum_is_read_in_its_three_languages(
    language: str,
) -> None:
    for high, kept in ((6, 6), (8, 6)):
        memo = _memo([_line(0, high, ["L1"])])
        check_calculation(
            memo,
            CalculationSources({"L1": [ART_336A[language]]}, QUESTION),
            lambda key, **values: None,
            language,
        )
        line = memo["amounts"]["calculation"]["components"][0]
        assert line["quantity_high"] == kept


def _wages(count: int) -> dict[str, Any]:
    return {
        "components": [
            {
                "label": f"Poste {n}",
                "quantity": 1,
                "unit": "month",
                "rate": {"amount": 6000},
                "citations": ["L1"],
            }
            for n in range(count)
        ],
        "low": count * 6000,
        "high": count * 6000,
        "text": "Total.",
    }


def _checked(raw: dict[str, Any], short: str) -> dict[str, Any]:
    calculation = _calculation(raw)
    memo = _memo([])
    memo["short_answer"] = short
    memo["amounts"]["calculation"] = calculation
    check_calculation(
        memo,
        CalculationSources(
            {"L1": [""]}, "Salaire de CHF 6'000 ; un mois par poste."
        ),
        lambda key, **values: None,
        "fr",
    )
    return memo


def test_every_head_of_claim_is_in_the_total() -> None:
    memo = _checked(_wages(6), "Il peut réclamer CHF 36'000.")
    assert memo["short_answer"] == "Il peut réclamer CHF 36'000."
    assert memo["amounts"]["calculation"]["high"] == 36000


def test_a_calculation_cut_short_is_never_summed() -> None:
    memo = _checked(_wages(13), "Il peut réclamer CHF 78'000.")
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is False
    assert calculation["reason"] == t("calculation.lines_cut", "fr", count=12)
    assert "CHF" not in memo["short_answer"]
    assert "lines_cut" not in calculation


def test_a_lump_sum_among_the_heads_is_not_left_out_in_silence() -> None:
    raw = _wages(2)
    raw["components"].append({"label": "Frais", "low": 500, "high": 500})
    raw.update(low=12500, high=12500)
    memo = _checked(raw, "Il peut réclamer CHF 12'500.")
    assert memo["amounts"]["calculation"]["determined"] is False
    assert "12'000" not in memo["short_answer"]
