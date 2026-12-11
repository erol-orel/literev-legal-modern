"""Audit S7: under the caps, the bases the planner queried come first.

The G4 plans listed art. 321 al. 2 CPC (the appeal deadline) thirteenth of
their legal bases and searched « 321 CPC délai recours »: the cap of 12
bases per issue cut it, without naming it, and it was missing from all four
memos.
"""

from __future__ import annotations

from typing import Any

from research_fixtures import ART_5_CEDH, ART_429, ART_430, FakeStatutes

from lr_research import planning
from lr_research import statutes as statutes_stage
from lr_research.model import Plan, PlannedBasis, PlannedIssue
from lr_research.planning import MAX_BASES_PER_ISSUE, validate_plan
from lr_research.statutes import resolve_statutes

G4_BASES = [
    *[f"art. {n} CPC" for n in range(300, 312)],
    "art. 321 al. 2 CPC",
]


def _g4_plan() -> Any:
    return validate_plan(
        {
            "language": "fr",
            "issues": [
                {
                    "question": "Délai de recours",
                    "legal_bases": G4_BASES,
                    "queries": {"fr": ["321 CPC délai recours"]},
                }
            ],
        },
        query_languages=["fr"],
        fallback_language="fr",
    )


def test_a_queried_basis_beyond_the_cap_is_kept() -> None:
    plan = _g4_plan()

    references = [basis.reference for basis in plan.issues[0].bases]
    assert len(references) == MAX_BASES_PER_ISSUE
    # The queried basis stays, the others keep the reply's order and the
    # last unqueried one goes.
    assert references == [*G4_BASES[:11], "art. 321 al. 2 CPC"]
    assert plan.warnings == [
        "Dispositions proposées limitées à 12 par question ; non retenues "
        ": art. 311 CPC."
    ]


def test_without_the_switch_the_reply_order_decides(monkeypatch: Any) -> None:
    monkeypatch.setattr(planning, "KEEP_QUERIED_BASES", False)

    plan = _g4_plan()

    references = [basis.reference for basis in plan.issues[0].bases]
    assert "art. 321 al. 2 CPC" not in references
    assert plan.warnings == [
        "Dispositions proposées limitées à 12 par question ; non retenues "
        ": art. 321 al. 2 CPC."
    ]


def test_a_long_list_of_cut_bases_is_shortened() -> None:
    assert planning.named_cuts([f"art. {n} CO" for n in range(1, 11)]) == (
        "art. 1 CO, art. 2 CO, art. 3 CO, art. 4 CO, art. 5 CO, art. 6 CO, "
        "art. 7 CO, art. 8 CO (+2)"
    )


def _statutes_plan() -> Plan:
    issue = PlannedIssue(
        "I1",
        "Tort moral",
        bases=[
            PlannedBasis("art. 429 al. 1 let. c CPP", ""),
            PlannedBasis("art. 5 par. 5 CEDH", ""),
            PlannedBasis("art. 430 al. 1 let. a CPP", ""),
        ],
        queries={"fr": ["430 CPP réduction indemnité"]},
    )
    return Plan("fr", "", "", [], [], [issue], [], [])


def _resolve(monkeypatch: Any) -> Any:
    monkeypatch.setattr(statutes_stage, "MAX_STATUTES", 2)
    return resolve_statutes(
        _statutes_plan(),
        FakeStatutes([ART_429, ART_430, ART_5_CEDH]),
        languages=["fr"],
        on_step=lambda done, total: None,
    )


def test_the_statutes_cap_keeps_the_queried_articles_first(
    monkeypatch: Any,
) -> None:
    result = _resolve(monkeypatch)

    # Art. 430 CPP is queried and comes first; art. 429 CPP and art. 5 CEDH
    # take turns for the place left.
    assert result.cut == ["Art. 5 par. 5 CEDH"]
    assert result.warnings == [
        "Dispositions légales limitées aux 2 plus pertinentes sur 3 trouvées "
        "; non retenues : Art. 5 par. 5 CEDH."
    ]


def test_without_the_switch_the_acts_take_turns(monkeypatch: Any) -> None:
    monkeypatch.setattr(planning, "KEEP_QUERIED_BASES", False)

    result = _resolve(monkeypatch)

    assert result.cut == ["Art. 430 al. 1 let. a CPP"]
