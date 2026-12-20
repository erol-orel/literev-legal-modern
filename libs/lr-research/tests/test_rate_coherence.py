"""The daily rates a memo writes for a decision are the ones it awarded
(``verifying.rate_mismatches``), and a legal basis counts every provision it
names (``quantum.basis_key``).

The shapes come from the G1 dossier of 12 December 2026: AARP/167/2024
(CPAR, 17 May 2024, P/8063/2020) lowers CHF 200 a day to 120 for a long
excess detention, halves it to 60 for the claimant's standard of living and
awards « CHF 25'500.- (425 x CHF 60.-) » on art. 429 al. 1 let. c and 431
al. 2 CPP; the dossier's table read CHF 120 where its text and appendix read
CHF 60.
"""

from __future__ import annotations

import copy

from typing import Any

from research_fixtures import (
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    french_corpus,
    id_for,
    plan_response,
    reading_response,
    writing_response,
)
from test_regressions import ALL_STATUTES

from lr_research import ResearchOptions, ResearchPorts, run_research
from lr_research.content_rules import per_day_values
from lr_research.i18n import t
from lr_research.prompts import DETAIL_LEVELS, _comparables_block
from lr_research.quantum import basis_key, basis_members, rate_groups
from lr_research.verifying import (
    awarded_daily_rates,
    memo_with_rate_check,
    rate_mismatches,
)

BOTH = "art. 429 al. 1 let. c et 431 al. 2 CPP"


def _amount(
    amount: float,
    unit: str = "per_day",
    days: float | None = None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "amount": amount,
        "currency": "CHF",
        "unit": unit,
        "days": days,
        "basis": BOTH,
        "kind": "awarded",
        "context": "",
        **extra,
    }


def _aarp() -> dict[str, Any]:
    return {
        "id": "S3",
        "citation": "AARP/167/2024",
        "holding": "La Cour alloue CHF 60 par jour de détention excessive.",
        "relevance": "",
        "facts": "",
        "points": [],
        "amounts": [
            _amount(200),
            _amount(120),
            _amount(25500, "total", 425),
        ],
    }


def _memo(text: str, **decision: Any) -> dict[str, Any]:
    return {
        "language": "fr",
        "short_answer": text,
        "issues": [],
        "amounts": {
            "summary": "",
            "comparables": [{"source_id": "S3", "daily_rate": 120}],
        },
        "case_law": [
            {**_aarp(), **decision},
            {
                "id": "S2",
                "citation": "ACPR/5/2025",
                "holding": "",
                "amounts": [
                    {**_amount(180), "basis": "art. 429 al. 1 let. c CPP"}
                ],
            },
        ],
        "verification": {"warnings": [], "unverified": 0},
    }


# Legal bases ---------------------------------------------------------------------


def test_a_basis_counts_every_provision_it_names() -> None:
    assert basis_key(BOTH) == "CPP 429 1 c + CPP 431 2"
    assert basis_key(
        "art. 429 al. 1 let. c CPP en relation avec l'art. 431 al. 2 CPP"
    ) == ("CPP 429 1 c + CPP 431 2")
    assert basis_members(basis_key(BOTH)) == ("CPP 429 1 c", "CPP 431 2")
    # One provision keeps its key; the same provision twice is one.
    assert basis_key("Art. 429 Abs. 1 lit. c StPO") == "CPP 429 1 c"
    assert basis_key(
        "art. 429 al. 1 let. c CPP, art. 429 al. 1 let. c CPP"
    ) == ("CPP 429 1 c")
    assert basis_key("") == ""
    assert basis_members("") == ()


def test_an_award_on_two_provisions_is_its_own_rate_group() -> None:
    rows = [
        {
            "source_id": "S3",
            "kind": "awarded",
            "daily_rate": 60,
            "currency": "CHF",
            "basis": BOTH,
        },
        {
            "source_id": "S2",
            "kind": "awarded",
            "daily_rate": 180,
            "currency": "CHF",
            "basis": "art. 429 al. 1 let. c CPP",
        },
    ]
    assert [(g.basis, g.rates) for g in rate_groups(rows)] == [
        (BOTH, (60.0,)),
        ("art. 429 al. 1 let. c CPP", (180.0,)),
    ]


# The rates a decision awarded --------------------------------------------------------


def test_the_steps_of_a_computation_are_no_awarded_rates() -> None:
    assert awarded_daily_rates(_aarp()) == [(60.0, "CHF")]
    claimed = {"amounts": [_amount(300, kind="claimed")]}
    assert awarded_daily_rates(claimed) == []


# Mismatches ------------------------------------------------------------------------


def test_a_rate_the_decision_did_not_award_is_reported() -> None:
    memo = _memo("AARP/167/2024 [S3] : CHF 120 par jour pour 425 jours.")
    [mismatch] = rate_mismatches(memo)
    assert mismatch.values() == {
        "decision": "AARP/167/2024 [S3]",
        "written": "CHF 120",
        "awarded": "CHF 60",
        "excerpt": "AARP/167/2024 [S3] : CHF 120 par jour pour 425 jours.",
    }


def test_a_decision_named_without_its_marker_is_checked() -> None:
    memo = _memo("La CPAR a retenu CHF 120 par jour dans l'AARP/167/2024.")
    assert [m.written for m in rate_mismatches(memo)] == ["CHF 120"]


def test_the_awarded_rate_and_the_courts_steps_are_not_reported() -> None:
    for text in (
        "AARP/167/2024 [S3] : CHF 60 par jour pour 425 jours.",
        # A total over its days is the same award.
        "AARP/167/2024 [S3] : CHF 25'500 pour 425 jours, soit CHF 60.00 "
        "par jour.",
        # The court's steps, the award among them.
        "La CPAR réduit le montant à CHF 120 par jour, puis à CHF 60 par "
        "jour [S3].",
        # A step told as such: a base rate, a reduction.
        "La CPAR part d'un montant de base de CHF 200 par jour [S3].",
        "Le taux de CHF 120 par jour, réduit ensuite de moitié [S3].",
        # The decision's own words.
        "Selon [S3], « une indemnité journalière de CHF 120.- par jour "
        "apparaît proportionnée ».",
        # A rule or a reference rate, not the award; a denial (research
        # of the eval account on art. 431 al. 2 CPP, December 2026).
        "La jurisprudence admet en principe CHF 120 par jour [S3].",
        # A reference rate the decision states (G1 dossier, ACPR/5/2025:
        # CHF 200 for a short detention, CHF 180 awarded).
        "Selon [S3], le montant de référence de CHF 120 par jour concerne "
        "la détention injustifiée de courte durée.",
        "Laut [S3] gilt ein Referenzbetrag von CHF 120 pro Tag.",
        "Secondo [S3], l'importo di riferimento è di CHF 120 al giorno.",
        "Selon [S3], les 120 fr. par jour ne constituent pas un tarif "
        "acquis lorsque seul l'excédent donne lieu à réparation.",
        # A range whose low end is the award, each end with its currency.
        "La fourchette va de CHF 60 à CHF 200 par jour [S3].",
        # Another decision, rightly.
        "ACPR/5/2025 [S2] : CHF 180 par jour.",
        # Two decisions: whose rate it is cannot be told.
        "Entre CHF 120 par jour [S3] et CHF 180 par jour [S2].",
        # No decision.
        "La cliente peut demander CHF 200 par jour.",
        # A point of comparison, not the rate given (G1 dossier of 20
        # December 2026, ATF 149 IV 289: CHF 35 awarded).
        "Selon [S3], le risque est une indemnité nettement inférieure à "
        "200 fr. par jour.",
        "Laut [S3] liegt die Genugtuung deutlich unter CHF 200 pro Tag.",
        "Per [S3], meno di CHF 200 al giorno.",
        "Under [S3], well below CHF 200 per day.",
    ):
        assert rate_mismatches(_memo(text)) == [], text


def test_both_ends_of_a_range_are_written_per_day() -> None:
    for text in (
        "de CHF 100 à CHF 200 par jour",
        "entre CHF 100 et CHF 200 par jour",
        "Fr. 100.- à Fr. 200.- par jour",
        "CHF 100 \N{EN DASH} CHF 200 par jour",
        "von CHF 100 bis CHF 200 pro Tag",
    ):
        assert per_day_values(text) == {100, 200}, text
    # A larger sum before a daily rate is no end of its range.
    assert per_day_values("CHF 25'500 et CHF 200 par jour") == {200}


def test_what_the_reader_wrote_of_a_decision_is_checked() -> None:
    memo = _memo("", holding="La Cour alloue CHF 120 par jour.")
    assert [m.decision for m in rate_mismatches(memo)] == [
        "AARP/167/2024 [S3]"
    ]


def test_the_base_rate_a_decision_states_is_not_reported() -> None:
    # G1, AARP/605/2013: CHF 35 a day for 182 days to a claimant living
    # abroad, from the CHF 100 a day the chamber generally admits.
    unjustified = "art. 429 al. 1 let. c CPP"
    amounts = [
        _amount(35, basis=unjustified, days=182),
        _amount(
            100,
            basis=unjustified,
            kind="other",
            context="Taux journalier généralement admis par la Chambre "
            "avant adaptation aux circonstances",
        ),
    ]
    memo = _memo(
        "AARP/605/2013 [S3] : taux généralement admis de CHF 100 par jour.",
        citation="AARP/605/2013",
        holding="",
        amounts=amounts,
    )
    assert rate_mismatches(memo) == []
    memo = _memo(
        "AARP/605/2013 [S3] : CHF 150 par jour.",
        citation="AARP/605/2013",
        holding="",
        amounts=amounts,
    )
    assert [m.written for m in rate_mismatches(memo)] == ["CHF 150"]


def test_a_decision_without_a_daily_award_is_not_checked() -> None:
    memo = _memo(
        "Selon l'ATF 143 IV 339 [S3], CHF 200 par jour.",
        amounts=[_amount(5000, "total")],
    )
    assert rate_mismatches(memo) == []


def test_an_older_memo_shape_is_read() -> None:
    memo = {
        "language": "fr",
        "short_answer": "AARP/167/2024 [S3] : CHF 120 par jour.",
        "case_law": [
            {
                "id": "S3",
                "citation": "AARP/167/2024",
                "amounts": [
                    {
                        "amount": 25500,
                        "currency": "CHF",
                        "unit": "total",
                        "days": 425,
                    }
                ],
            }
        ],
    }
    assert [m.awarded for m in rate_mismatches(memo)] == ["CHF 60"]


# Served memos ----------------------------------------------------------------------


def test_a_served_memo_gets_the_warning_once() -> None:
    memo = _memo("AARP/167/2024 [S3] : CHF 120 par jour pour 425 jours.")
    stored = copy.deepcopy(memo)
    served = memo_with_rate_check(memo)
    [mismatch] = rate_mismatches(memo)
    message = t("warn.rate_mismatch", "fr", **mismatch.values())
    assert served["verification"] == {"warnings": [message], "unverified": 1}
    assert memo == stored
    # Served again, or checked by the engine already: no second warning.
    assert (
        memo_with_rate_check(served)["verification"] == served["verification"]
    )
    assert message.startswith(
        "Taux journalier à vérifier : CHF 120 par jour est attribué à "
        "AARP/167/2024 [S3], qui a alloué CHF 60 par jour"
    )


def test_a_stored_rate_warning_the_check_no_longer_finds_is_dropped() -> None:
    # G1 dossier of 20 December 2026: « nettement inférieure à 200 fr. par
    # jour » was taken for a rate given by ATF 149 IV 289.
    memo = _memo(
        "Selon [S3], le risque est une indemnité nettement inférieure à "
        "200 fr. par jour."
    )
    stale = (
        "Taux journalier à vérifier : CHF 200 par jour est attribué à "
        "AARP/167/2024 [S3], qui a alloué CHF 60 par jour (« … »)."
    )
    memo["verification"] = {
        "warnings": ["Autre avertissement.", stale],
        "unverified": 2,
    }
    served = memo_with_rate_check(memo)
    assert served["verification"] == {
        "warnings": ["Autre avertissement."],
        "unverified": 1,
    }
    assert memo["verification"]["warnings"][1] == stale


def test_a_memo_without_a_verification_report_is_left_alone() -> None:
    memo = _memo("AARP/167/2024 [S3] : CHF 120 par jour.")
    del memo["verification"]
    assert memo_with_rate_check(memo) == memo
    clean = _memo("AARP/167/2024 [S3] : CHF 60 par jour.")
    assert memo_with_rate_check(clean) == clean


def test_the_engine_reports_a_rate_the_decision_did_not_award() -> None:
    # ATF 143 IV 339 awards CHF 200 a day in the fixture.
    def writer(system: str, user: str) -> dict[str, Any]:
        atf = id_for(user, "ATF 143 IV 339")
        reply = writing_response(system, user)
        reply["risks"] = [
            *reply.get("risks", []),
            f"L'ATF 143 IV 339 [{atf}] retient CHF 150 par jour.",
        ]
        return reply

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writer,
    )
    memo = run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(french_corpus()),
            statutes=FakeStatutes(ALL_STATUTES),
            llm=llm,
        ),
        ResearchOptions(),
    )
    warnings = memo["verification"]["warnings"]
    assert any(
        w.startswith("Taux journalier à vérifier : CHF 150 par jour")
        for w in warnings
    ), warnings
    assert memo["verification"]["unverified"] >= 1


# The writing brief ---------------------------------------------------------------


def _row(
    source_id: str, canton: str, rate: float, basis: str
) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "court": "Cour",
        "canton": canton,
        "year": 2011,
        "amount": rate,
        "currency": "CHF",
        "unit": "per_day",
        "kind": "awarded",
        "days": 132,
        "months": None,
        "daily_rate": rate,
        "basis": basis,
        "context": "",
    }


def test_the_brief_marks_another_canton_a_former_law_and_each_basis() -> None:
    """CPEN.2011.24, a Neuchâtel award of CHF 200 a day under the former
    law, is no Geneva tariff; an excess detention sets no unjustified
    detention's rate (review of the G1 dossier, 12 December 2026)."""
    lines = _comparables_block(
        [
            _row("S1", "NE", 200, "art. 429 al. 1 let. c CPP"),
            _row("S2", "GE", 60, BOTH),
            _row("S3", "CH", 200, "art. 429 al. 1 let. c CPP"),
        ],
        DETAIL_LEVELS[0],
        "GE",
        frozenset({"S1"}),
    )
    neuchatel, geneva, federal = (
        next(line for line in lines if line.startswith(f"- [{i}]"))
        for i in ("S1", "S2", "S3")
    )
    assert "ANOTHER CANTON than the forum (GE)" in neuchatel
    assert "FORMER LAW" in neuchatel
    for line in (geneva, federal):
        assert "ANOTHER CANTON" not in line and "FORMER LAW" not in line
    assert any(line.startswith("Each basis is its own") for line in lines)
    # One basis: nothing to keep apart.
    alone = _comparables_block(
        [_row("S2", "GE", 60, BOTH)], DETAIL_LEVELS[0], "GE"
    )
    assert not any(line.startswith("Each basis is its own") for line in alone)
