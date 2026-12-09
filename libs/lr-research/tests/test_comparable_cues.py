"""A comparable's own award told without naming the decision is not the
client's figure, even when the comparable is also the rate's source; the
client's figure stays corrected."""

from __future__ import annotations

from typing import Any

import pytest

from test_memo_v2_review4 import _g1

# S1 gives the daily rate (CHF 200) and awarded CHF 14'000 itself; the model
# wrote CHF 14'000 as the client's total for 137 days (CHF 27'400).
_KEYS = {"S1": frozenset({"cant:ACPR20999001"})}


def _reason(
    sentence: str, award: frozenset[float] = frozenset({14000.0})
) -> tuple[str, list[str]]:
    base: dict[str, Any] = {
        "assessment": {
            "scenarios": [],
            "chances": {"rating": "good", "reason": sentence},
            "next_action": {"action": "", "deadline": "", "citations": []},
        }
    }
    memo, warnings = _g1(
        "La cliente peut obtenir CHF 14'000 [S1].",
        total=(14000, 14000),
        amounts={"S1": award},
        keys=_KEYS,
        memo=base,
    )
    assert memo["short_answer"] == "La cliente peut obtenir CHF 27'400 [S1]."
    return memo["assessment"]["chances"]["reason"], warnings


@pytest.mark.parametrize(
    "sentence",
    [
        "Comparable : CHF 14'000 [S1].",
        "Cas de référence : CHF 14'000 [S1]",
        "Indemnité accordée dans un cas proche : CHF 14'000 [S1].",
        "Dans un cas proche, CHF 14'000 [S1].",
        "Une indemnité de CHF 14'000 [S1] a été jugée adéquate.",
        "Un montant de CHF 14'000 [S1] a été retenu dans une affaire "
        "genevoise.",
        "La jurisprudence genevoise retient CHF 14'000 [S1].",
        "Vergleichsfall: CHF 14'000 [S1].",
        "Zugesprochen wurden CHF 14'000 [S1].",
        "Eine Genugtuung von CHF 14'000 [S1] wurde als angemessen erachtet.",
        "Caso analogo: fr. 14'000 [S1].",
        "Un'indennità di fr. 14'000 [S1] è stata ritenuta adeguata.",
        "In a similar case, CHF 14'000 was held adequate [S1].",
    ],
)
def test_a_comparable_award_stays(sentence: str) -> None:
    reason, warnings = _reason(sentence)
    assert reason == sentence
    # The lawyer is told the figure is both the model's and an award.
    assert "warn.calculation_figure_is_award" in warnings


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        # The client named: her figure, whatever the cue.
        (
            "La cliente peut obtenir CHF 14'000 [S1], comme dans un cas "
            "proche.",
            "La cliente peut obtenir CHF 27'400 [S1], comme dans un cas "
            "proche.",
        ),
        (
            "Comparable : votre cliente obtiendrait CHF 14'000 [S1].",
            "Comparable : votre cliente obtiendrait CHF 27'400 [S1].",
        ),
        # « comparable » as an adjective is no comparable.
        (
            "Un montant comparable de CHF 14'000 [S1] est réaliste.",
            "Un montant comparable de CHF 27'400 [S1] est réaliste.",
        ),
        # The cue in another clause of the sentence does not carry over.
        (
            "La jurisprudence retient CHF 200 par jour ; l'indemnité "
            "s'élève à CHF 14'000 [S1].",
            "La jurisprudence retient CHF 200 par jour ; l'indemnité "
            "s'élève à CHF 27'400 [S1].",
        ),
        # A marker alone still does not protect.
        (
            "L'indemnité s'élève à CHF 14'000 [S1].",
            "L'indemnité s'élève à CHF 27'400 [S1].",
        ),
    ],
)
def test_the_clients_figure_is_still_corrected(
    sentence: str, expected: str
) -> None:
    reason, _ = _reason(sentence)
    assert reason == expected


def test_a_comparable_cue_keeps_only_the_cited_decisions_figure() -> None:
    # The comparable awarded CHF 15'000: the model's CHF 14'000 told as its
    # award is still the client's wrong figure.
    reason, _ = _reason(
        "Comparable : CHF 14'000 [S1].", award=frozenset({15000.0})
    )
    assert reason == "Comparable : CHF 27'400 [S1]."
