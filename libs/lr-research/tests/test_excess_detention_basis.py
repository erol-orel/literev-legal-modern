"""An excess detention keeps art. 431 al. 2 CPP once the reader gives one
basis per sum, and the forum round leaves it out of the line's rate."""

from __future__ import annotations

import pytest

from lr_contracts.research import CaseLawHit
from lr_research.case_law import Search, merge_hits
from lr_research.forum_rates import _family
from lr_research.quantum import basis_key
from lr_research.reading import _Evidence, excess_detention_basis

# AARP/167/2024 cites both provisions: CHF 200 a day as the base of an
# unjustified detention, CHF 60 a day for 425 days of excess detention.
TEXT = (
    "Selon l'art. 429 al. 1 let. c CPP, le prévenu acquitté a droit à une "
    "réparation du tort moral. L'art. 431 al. 2 CPP s'applique à la "
    "détention excessive. La Cour alloue CHF 60.- par jour pour 425 jours."
)


def _evidence(text: str = TEXT, language: str = "fr") -> _Evidence:
    hit = CaseLawHit(
        source="geneve_penale",
        record_key="K1",
        court="Chambre pénale d'appel et de révision",
        level="cantonal",
        citation="AARP/167/2024",
        decision_date="2024-05-17",
        language=language,
        title="Arrêt",
        summary="",
        url="",
        score=1.0,
        canton="GE",
    )
    [candidate] = merge_hits(
        [Search("fr", "détention excessive tort moral", None, ("I1",), False)],
        [[hit]],
    )
    return _Evidence(text, candidate)


@pytest.mark.parametrize(
    ("basis", "context", "expected"),
    [
        # An excess detention read on art. 429: art. 431 al. 2.
        (
            "art. 429 al. 1 let. c CPP",
            "tort moral pour 425 jours de détention excessive",
            "art. 431 al. 2 CPP",
        ),
        (
            "art. 429 CPP",
            "indemnité pour la surdétention, réduite de moitié",
            "art. 431 al. 2 CPP",
        ),
        # An unjustified detention stays on art. 429.
        (
            "art. 429 al. 1 let. c CPP",
            "tort moral pour 120 jours de détention injustifiée",
            "art. 429 al. 1 let. c CPP",
        ),
        # A negated excess detention is none.
        (
            "art. 429 al. 1 let. c CPP",
            "tort moral, la détention n'étant pas une détention excessive",
            "art. 429 al. 1 let. c CPP",
        ),
        # Art. 431 al. 2 already: unchanged.
        (
            "art. 431 al. 2 CPP",
            "425 jours de détention excessive",
            "art. 431 al. 2 CPP",
        ),
        # Lost earnings: another head of claim, unchanged.
        (
            "art. 429 al. 1 let. b CPP",
            "perte de gain pendant la détention excessive",
            "art. 429 al. 1 let. b CPP",
        ),
        # Both provisions already: unchanged.
        (
            "art. 429 al. 1 let. c et 431 al. 2 CPP",
            "425 jours de détention excessive",
            "art. 429 al. 1 let. c et 431 al. 2 CPP",
        ),
        # No basis read: none given.
        ("", "425 jours de détention excessive", ""),
    ],
)
def test_an_excess_detention_keeps_art_431_al_2(
    basis: str, context: str, expected: str
) -> None:
    assert excess_detention_basis(basis, context, _evidence()) == expected


def test_the_decision_must_cite_art_431() -> None:
    text = (
        "Selon l'art. 429 al. 1 let. c CPP, CHF 60.- par jour pour 425 jours."
    )
    evidence = _evidence(text)
    assert (
        excess_detention_basis(
            "art. 429 al. 1 let. c CPP",
            "425 jours de détention excessive",
            evidence,
        )
        == "art. 429 al. 1 let. c CPP"
    )


def test_the_basis_follows_the_decision_language() -> None:
    text = (
        "Gemäss Art. 429 Abs. 1 lit. c StPO und Art. 431 Abs. 2 StPO wird für "
        "die Überhaft eine Genugtuung von Fr. 100.- pro Tag zugesprochen."
    )
    assert (
        excess_detention_basis(
            "Art. 429 Abs. 1 lit. c StPO",
            "Genugtuung für 30 Tage Überhaft",
            _evidence(text, "de"),
        )
        == "Art. 431 Abs. 2 StPO"
    )


@pytest.mark.parametrize(
    ("basis", "family"),
    [
        ("art. 429 al. 1 let. c CPP", True),
        ("art. 429 CPP", True),
        ("art. 431 al. 1 CPP", True),
        ("art. 431 al. 2 CPP", False),
        ("art. 429 al. 1 let. c et 431 al. 2 CPP", False),
        ("art. 429 al. 1 let. b CPP", False),
        ("", False),
    ],
)
def test_the_forum_round_leaves_excess_detention_out(
    basis: str, family: bool
) -> None:
    assert _family(basis_key(basis)) is family
