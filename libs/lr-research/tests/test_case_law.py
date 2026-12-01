"""Tests of search planning, merging, ranking and selection."""

from __future__ import annotations

import dataclasses

from lr_contracts.research import CaseLawHit
from lr_research.case_law import (
    FORMER_LAW_FACTOR,
    Search,
    apply_regime_changes,
    build_searches,
    is_leading,
    merge_hits,
    select_decisions,
)
from lr_research.model import Candidate, Plan, PlannedIssue, RegimeChange


def _hit(
    key: str,
    level: str = "federal",
    *,
    source: str = "bundesgericht",
    score: float = 1.0,
    citation: str = "",
    passages: tuple[str, ...] = (),
) -> CaseLawHit:
    return CaseLawHit(
        source=source,
        record_key=key,
        court="",
        level=level,  # type: ignore[arg-type]
        citation=citation or key,
        decision_date=None,
        language="fr",
        title="",
        summary="",
        url="",
        score=score,
        passages=passages,
    )


def _candidate(
    key: str,
    level: str,
    order: int,
    *,
    issues: tuple[str, ...] = ("I1",),
    adverse: bool = False,
    score: float | None = None,
) -> Candidate:
    return Candidate(
        hit=_hit(key, level),
        order=order,
        score=10.0 - order if score is None else score,
        issues=list(issues),
        adverse=adverse,
    )


def _plan() -> Plan:
    return Plan(
        language="fr",
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue(
                "I1",
                "Tort moral",
                queries={
                    "fr": ["tort moral détention", "montant journalier"],
                    "de": ["Genugtuung Haft"],
                },
                adverse_queries={"fr": ["réduction faute"]},
                echr_queries={
                    "en": ["Switzerland compensation detention"],
                    "fr": ["Suisse réparation détention"],
                },
            ),
            PlannedIssue(
                "I2",
                "Perte de gain",
                queries={"fr": ["Tort moral détention", "perte de gain"]},
            ),
        ],
        procedure=[],
        evidence=[],
    )


def test_build_searches_deduplicates_and_scopes_languages() -> None:
    searches, planned = build_searches(
        _plan(),
        languages=["fr", "de", "it"],
        sources=None,
        include_international=True,
    )
    assert planned == len(searches)
    assert searches[0] == Search(
        "fr", "tort moral détention", None, ("I1", "I2"), False
    )
    assert Search("fr", "réduction faute", None, ("I1",), True) in searches
    # ECHR queries run on the ECHR only, in English and in French.
    assert Search(
        "en", "Switzerland compensation detention", ("echr",), ("I1",), False
    ) in (searches)
    assert Search(
        "fr", "Suisse réparation détention", ("echr",), ("I1",), False
    ) in (searches)
    assert [s.query for s in searches].count("tort moral détention") == 1
    assert len(searches) == 7


def test_build_searches_without_echr() -> None:
    searches, _ = build_searches(
        _plan(),
        languages=["fr"],
        sources=("atf", "bundesgericht"),
        include_international=True,
    )
    assert {s.language for s in searches} == {"fr"}
    assert all(s.sources == ("atf", "bundesgericht") for s in searches)
    without, _ = build_searches(
        _plan(),
        languages=["fr"],
        sources=None,
        include_international=False,
    )
    assert not any(s.sources == ("echr",) for s in without)


def test_merge_scores_by_query_hits_issue_count_and_leading() -> None:
    searches = [
        Search("fr", "a", None, ("I1",), False),
        Search("fr", "b", None, ("I2",), True),
    ]
    results = [
        [
            _hit("x", score=10.0, passages=("<em>tort</em> moral",)),
            _hit("y", score=5.0),
            _hit("x", score=10.0),
        ],
        [
            _hit("y", score=8.0),
            _hit("z", score=8.0, citation="ATF 143 IV 339"),
        ],
    ]
    ranked = merge_hits(searches, results)
    by_key = {c.hit.record_key: c for c in ranked}

    assert by_key["x"].score == 1.0
    assert by_key["x"].passages == ["tort moral"]
    assert by_key["y"].issues == ["I1", "I2"]
    # y was found first by the adverse search: it counts as adverse.
    assert by_key["y"].adverse is True
    assert by_key["x"].adverse is False
    assert by_key["z"].leading is True
    # y: 6/7 + 1.0 + issue bonus; z: 6/7 + leading bonus; x: 1.0.
    assert [c.hit.record_key for c in ranked] == ["y", "z", "x"]


def test_merge_survives_zero_scores() -> None:
    ranked = merge_hits(
        [Search("fr", "a", None, ("I1",), False)],
        [[_hit("x", score=0.0), _hit("y", score=0.0)]],
    )
    assert [round(c.score, 3) for c in ranked] == [1.0, 0.857]


def test_leading_decisions() -> None:
    assert is_leading(_hit("k", citation="ATF 143 IV 339"))
    assert is_leading(_hit("k", citation="BGE 146 IV 231"))
    assert is_leading(_hit("k", source="atf", citation="143 IV 339"))
    assert not is_leading(_hit("k", citation="6B_9001/2099"))
    assert is_leading(
        _hit(
            "k",
            "international",
            source="echr",
            citation="Buzadji v. the Republic of Moldova [GC], no. 23755/07",
        )
    )
    assert not is_leading(
        _hit("k", "international", source="echr", citation="X v. Y, no. 1/19")
    )


def test_selection_keeps_a_minimum_per_level() -> None:
    ranked = [_candidate(f"f{n}", "federal", n) for n in range(10)]
    ranked += [
        _candidate("c0", "cantonal", 10, score=5.0),
        _candidate("c1", "cantonal", 11, score=4.0),
        _candidate("c2", "cantonal", 12, score=3.5),
        _candidate("i0", "international", 13, score=3.5),
    ]
    selected = select_decisions(
        ranked, max_decisions=6, per_level_min=2, issue_ids=["I1"]
    )
    keys = [c.hit.record_key for c in selected]

    assert keys == ["f0", "f1", "f2", "c0", "c1", "i0"]


def test_quotas_skip_decisions_far_below_the_best() -> None:
    ranked = [_candidate(f"f{n}", "federal", n) for n in range(6)]
    ranked += [
        _candidate("c0", "cantonal", 6, score=5.0),
        _candidate("i0", "international", 7, score=0.5),
    ]
    selected = select_decisions(
        ranked, max_decisions=4, per_level_min=1, issue_ids=["I1"]
    )
    # The weak ECtHR hit is not worth a reading slot just for its level.
    assert [c.hit.record_key for c in selected] == ["f0", "f1", "f2", "c0"]


def test_decisions_under_the_former_law_rank_lower() -> None:
    old = _candidate("old", "federal", 0, score=10.0)
    old.hit = dataclasses.replace(old.hit, decision_date="2009-05-04")
    new = _candidate("new", "federal", 1, score=7.0)
    new.hit = dataclasses.replace(new.hit, decision_date="2015-02-01")
    undated = _candidate("undated", "federal", 2, score=6.0)
    plan = _plan()
    assert apply_regime_changes([old, new, undated], plan) == [
        old,
        new,
        undated,
    ]
    plan.regime_changes = [RegimeChange("CPP", "2011-01-01")]
    ranked = apply_regime_changes([old, new, undated], plan)
    assert [c.hit.record_key for c in ranked] == ["new", "undated", "old"]
    assert old.score == 10.0 * FORMER_LAW_FACTOR


def test_selection_without_diversity_is_pure_rank() -> None:
    ranked = [_candidate(f"f{n}", "federal", n) for n in range(5)]
    ranked.append(_candidate("c0", "cantonal", 5))
    selected = select_decisions(
        ranked, max_decisions=3, per_level_min=0, issue_ids=[]
    )
    assert [c.hit.record_key for c in selected] == ["f0", "f1", "f2"]


def test_selection_never_exceeds_the_maximum() -> None:
    ranked = [
        _candidate("f0", "federal", 0),
        _candidate("c0", "cantonal", 1),
        _candidate("i0", "international", 2),
    ]
    selected = select_decisions(
        ranked, max_decisions=2, per_level_min=2, issue_ids=["I1"]
    )
    assert [c.hit.record_key for c in selected] == ["f0", "c0"]


def test_selection_includes_adverse_authority_and_covers_issues() -> None:
    ranked = [_candidate(f"f{n}", "federal", n) for n in range(6)]
    ranked += [
        _candidate("adv", "federal", 6, adverse=True),
        _candidate("i2", "federal", 7, issues=("I2",)),
    ]
    selected = select_decisions(
        ranked, max_decisions=4, per_level_min=1, issue_ids=["I1", "I2"]
    )
    keys = [c.hit.record_key for c in selected]

    assert keys == ["f0", "f1", "adv", "i2"]


def test_reader_is_primed_only_for_mainly_adverse_finds() -> None:
    from lr_research.prompts import reading_messages

    searches = [
        Search("fr", "principe", None, ("I1",), False),
        Search("fr", "réduction", None, ("I1",), True),
    ]
    ranked = merge_hits(
        searches,
        [
            [_hit("both", score=10.0), _hit("support", score=5.0)],
            [_hit("adverse", score=10.0), _hit("both", score=1.0)],
        ],
    )
    by_key = {c.hit.record_key: c for c in ranked}
    assert by_key["adverse"].adverse is True
    assert by_key["both"].adverse is False
    assert by_key["support"].adverse is False
    plan = _plan()
    _, primed = reading_messages(
        "Q",
        language="fr",
        issues=plan.issues,
        candidate=by_key["adverse"],
        excerpts=[],
    )
    _, plain = reading_messages(
        "Q",
        language="fr",
        issues=plan.issues,
        candidate=by_key["both"],
        excerpts=[],
    )
    assert "reduced or refused such claims" in primed
    assert "reduced or refused such claims" not in plain
