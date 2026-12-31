"""Tests of search planning, merging, ranking and selection."""

from __future__ import annotations

import dataclasses

import pytest

from research_fixtures import FakeCaseLaw, french_corpus

from lr_contracts.research import CaseLawHit
from lr_research import case_law
from lr_research.case_law import (
    FORMER_LAW_FACTOR,
    OTHER_LANGUAGE_FACTOR,
    PRACTICE_FACTOR,
    SWISS_SEARCH_LEVELS,
    Search,
    apply_regime_changes,
    build_searches,
    final_score,
    is_leading,
    level_weights,
    merge_hits,
    search_arguments,
    search_kind,
    select_decisions,
)
from lr_research.model import (
    Candidate,
    Plan,
    PlannedBasis,
    PlannedIssue,
    RegimeChange,
)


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


def test_an_english_question_runs_the_leading_searches() -> None:
    # Audit: the planner files an English question's queries under the
    # first query language; the leading search runs in it.
    plan = dataclasses.replace(_plan(), language="en")
    searches, _ = build_searches(
        plan,
        languages=["fr", "de", "it"],
        sources=None,
        include_international=True,
    )
    assert searches[0] == Search(
        "fr", "tort moral détention", ("atf",), ("I1", "I2"), False, "leading"
    )


def test_build_searches_deduplicates_and_scopes_languages() -> None:
    searches, dropped = build_searches(
        _plan(),
        languages=["fr", "de", "it"],
        sources=None,
        include_international=True,
    )
    assert dropped == []
    # Each issue's first query in the question's language, on the leading
    # decisions alone, first: never cut.
    assert searches[0] == Search(
        "fr", "tort moral détention", ("atf",), ("I1", "I2"), False, "leading"
    )
    assert [s.kind for s in searches].count("leading") == 1
    searches = searches[1:]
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
    # Each language (and the ECHR) gives a search in turn, the question's
    # language first; within a language, rule before adverse queries and
    # first queries before second ones.
    assert [(search_kind(s), s.language) for s in searches] == [
        ("rule", "fr"),
        ("rule", "de"),
        ("echr", "en"),
        ("adverse", "fr"),
        ("echr", "fr"),
        ("rule", "fr"),
        ("rule", "fr"),
    ]


def _article_plan() -> Plan:
    return Plan(
        language="fr",
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue(
                "I1",
                "Arbitraire et droit d'être entendu",
                queries={
                    "fr": ["art. 9 Cst arbitraire", "arbitraire art. 29 Cst"]
                },
            )
        ],
        procedure=[],
        evidence=[],
    )


def test_queries_on_different_articles_are_two_searches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 2-F8: numbers of one or two digits were left out of the key, so the
    # query on art. 29 Cst was merged into the one on art. 9 Cst.
    def queries() -> list[str]:
        searches, _ = build_searches(
            _article_plan(),
            languages=["fr"],
            sources=None,
            include_international=False,
        )
        return [s.query for s in searches if s.kind != "leading"]

    assert queries() == ["art. 9 Cst arbitraire", "arbitraire art. 29 Cst"]
    monkeypatch.setattr(case_law, "QUERY_KEY_STEMS", False)
    assert queries() == ["art. 9 Cst arbitraire"]


def test_build_searches_without_echr() -> None:
    searches, _ = build_searches(
        _plan(),
        languages=["fr"],
        sources=("atf", "bundesgericht"),
        include_international=True,
    )
    assert {s.language for s in searches} == {"fr"}
    assert all(
        s.sources
        == (("atf",) if s.kind == "leading" else ("atf", "bundesgericht"))
        for s in searches
    )
    # Without the leading series, no search on it.
    only, _ = build_searches(
        _plan(),
        languages=["fr"],
        sources=("bundesgericht",),
        include_international=False,
    )
    assert not any(s.kind == "leading" for s in only)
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

    # One contribution per search; the score is a quarter of the best
    # contribution and three quarters of the mean of the best three.
    assert by_key["x"].contributions == [1.0]
    assert by_key["x"].score == pytest.approx(0.25 + 0.75 / 3)
    assert by_key["x"].passages == ["tort moral"]
    assert by_key["y"].issues == ["I1", "I2"]
    # y was found first by the adverse search: it counts as adverse.
    assert by_key["y"].adverse is True
    assert by_key["x"].adverse is False
    assert by_key["z"].leading is True
    # y: 1.0 / 2 + (6/7 + 1.0) / 6 + issue bonus; z: 6/7 / 2 + 6/7 / 6 +
    # leading bonus; x: 1.0 / 2 + 1.0 / 6.
    assert by_key["y"].strong_issues == ["I1", "I2"]
    assert [c.hit.record_key for c in ranked] == ["y", "z", "x"]


def test_merge_survives_zero_scores() -> None:
    ranked = merge_hits(
        [Search("fr", "a", None, ("I1",), False)],
        [[_hit("x", score=0.0), _hit("y", score=0.0)]],
    )
    assert [round(c.contributions[0], 3) for c in ranked] == [1.0, 0.857]


def test_leading_decisions() -> None:
    assert is_leading(_hit("k", citation="ATF 143 IV 339"))
    assert is_leading(_hit("k", citation="BGE 146 IV 231"))
    assert is_leading(_hit("k", source="atf", citation="143 IV 339"))
    assert not is_leading(_hit("k", citation="6B_9001/2099"))
    buzadji = _hit(
        "k",
        "international",
        source="echr",
        citation="Buzadji v. the Republic of Moldova [GC], no. 23755/07",
    )
    # A Grand Chamber case against another State leads only as a key case.
    assert not is_leading(buzadji)
    assert is_leading(dataclasses.replace(buzadji, key_case=True))
    assert not is_leading(
        _hit("k", "international", source="echr", citation="X v. Y, no. 1/19")
    )


def test_foreign_ecthr_cases_leave_the_swiss_quotas_alone() -> None:
    """The ECHR index holds the Court's leading case law of every State.

    Its search ranks the cases against Switzerland first for the same match
    (the case-law port's authority factors), so a foreign Grand Chamber case
    ranks above a Swiss one only on a clearly better match. It is then read
    as a leading decision; an ordinary judgment against another State is
    not, and the federal, cantonal and forum quotas still hold.
    """

    def in_geneva(hit: CaseLawHit) -> CaseLawHit:
        return dataclasses.replace(hit, canton="GE")

    federal = [
        _hit("F1", score=9),
        _hit("F2", source="atf", score=8, citation="ATF 143 IV 339"),
        _hit("F3", score=7),
    ]
    c1 = in_geneva(_hit("C1", "cantonal", source="chambre_penale", score=6))
    c2 = _hit("C2", "cantonal", source="vd_tc", score=5)
    c3 = in_geneva(_hit("C3", "cantonal", source="chambre_penale", score=4))

    def ecthr(key: str, score: float, citation: str) -> CaseLawHit:
        return _hit(
            key, "international", source="echr", score=score, citation=citation
        )

    swiss = ecthr("CH1", 5, "X c. Suisse, n° 1/10")
    grand_chamber = ecthr("GC", 4, "Salduz c. Turquie [GC], n° 36391/02")
    swiss_2 = ecthr("CH2", 3, "Y c. Suisse, n° 2/10")
    ordinary = ecthr("IT", 2, "C.D. c. Italie, n° 12002/16")
    searches = [
        Search("fr", "tort moral détention", None, ("I1",), False),
        Search("fr", "indemnité détention injustifiée", None, ("I1",), False),
        Search(
            "fr", "tort moral", None, ("I1",), False, "forum", cantons=("GE",)
        ),
        Search("fr", "Suisse réparation détention", ("echr",), ("I1",), False),
        Search("en", "compensation detention", ("echr",), ("I1",), False),
    ]
    echr = [swiss, grand_chamber, swiss_2, ordinary]
    results = [
        [federal[0], federal[1], c1, c2, swiss],
        [federal[1], federal[2], c2, c1, swiss],
        [c3, c1],
        echr,
        echr,
    ]

    ranked = merge_hits(searches, results, language="fr")
    selected = select_decisions(
        ranked,
        max_decisions=8,
        per_level_min=2,
        issue_ids=["I1"],
        forum="GE",
    )
    keys = [c.hit.record_key for c in selected]

    # The case against Switzerland ranks above the foreign Grand Chamber.
    assert keys.index("CH1") < keys.index("GC")
    assert "IT" not in keys
    levels = [c.hit.level for c in selected]
    assert levels.count("federal") >= 2
    assert levels.count("cantonal") >= 2
    # Both decisions of the forum's courts are read.
    assert {"C1", "C3"} <= set(keys)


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


def test_the_co_citation_bonus_takes_the_score_factors() -> None:
    practice = _candidate("p", "administrative", 0, score=1.0)
    practice.authority = 1.0
    foreign = _candidate("x", "federal", 1, score=1.0)
    foreign.authority, foreign.language_factor = 1.0, OTHER_LANGUAGE_FACTOR

    # Practice and a decision in another language keep their share of the
    # bonus as of their score.
    assert final_score(practice) == pytest.approx(2.0 * PRACTICE_FACTOR)
    assert final_score(practice, authority=False) == pytest.approx(
        PRACTICE_FACTOR
    )
    assert final_score(foreign) == pytest.approx(2.0 * OTHER_LANGUAGE_FACTOR)


def test_the_co_citation_bonus_does_not_raise_the_floors() -> None:
    most_cited = _candidate("f0", "federal", 0, score=4.0)
    most_cited.authority, most_cited.cited_by = 4.0, 3
    ranked = [
        most_cited,
        _candidate("f1", "federal", 1, score=3.9),
        _candidate("f2", "federal", 2, score=3.8),
        _candidate("c0", "cantonal", 3, score=1.5),
    ]

    selected = select_decisions(
        ranked, max_decisions=3, per_level_min=1, issue_ids=["I1"]
    )

    # The cantonal decision clears a quarter of the best score without its
    # bonus (4.0), not with it (8.0).
    assert [c.hit.record_key for c in selected] == ["f0", "f1", "c0"]


def test_decisions_under_the_former_law_rank_lower() -> None:
    old = _candidate("old", "federal", 0, score=10.0)
    old.hit = dataclasses.replace(old.hit, decision_date="2009-05-04")
    old.authority = 1.0
    new = _candidate("new", "federal", 1, score=7.0)
    new.hit = dataclasses.replace(new.hit, decision_date="2015-02-01")
    undated = _candidate("undated", "federal", 2, score=6.0)
    plan = _plan()
    assert apply_regime_changes([old, new, undated], plan) == [
        old,
        new,
        undated,
    ]
    # The issue is on the CPP (a change applies to the issues on its act).
    plan.issues[0].bases.append(PlannedBasis("art. 429 al. 1 let. c CPP", ""))
    plan.regime_changes = [RegimeChange("CPP", "2011-01-01")]
    ranked = apply_regime_changes([old, new, undated], plan)
    assert [c.hit.record_key for c in ranked] == ["new", "undated", "old"]
    assert old.score == 10.0 * FORMER_LAW_FACTOR
    # Its co-citation bonus too: the former law's leading decisions are
    # those the older judgments cite most.
    assert old.authority == FORMER_LAW_FACTOR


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


def _lang_hit(
    key: str, level: str, language: str, citation: str = "", source: str = ""
) -> CaseLawHit:
    return dataclasses.replace(
        _hit(key, level, source=source or level, citation=citation or key),
        language=language,
    )


def test_a_small_language_pool_cannot_crowd_out_leading_decisions() -> None:
    """Real-data regression (benchmark question, local index).

    The Italian pool was small (44 decisions against 104 French), so every
    Italian query returned the same decisions. Summed over 13 searches, with
    a bonus per issue, they took half the reading budget of a French
    question while the leading federal decisions ranked 30th to 147th.
    """
    issues = [f"I{n}" for n in range(1, 7)]
    searches: list[Search] = []
    results: list[list[CaseLawHit]] = []
    atf = _lang_hit("atf", "federal", "fr", "ATF 149 IV 289", source="atf")
    italian = [_lang_hit(f"ti{n}", "cantonal", "it") for n in range(6)]
    italian_federal = [_lang_hit(f"6b-it{n}", "federal", "it") for n in (0, 1)]
    for number, issue in enumerate(issues):
        # French, a large pool: each issue has its own decisions, which its
        # two queries and those of the next issue return.
        for query in range(2):
            searches.append(
                Search("fr", f"fr {issue} {query}", None, (issue,), False)
            )
            hits = [atf] if number in (1, 4) else []
            for owner in (number, number - 1):
                hits += [
                    _lang_hit(f"6b-{owner % 6}-{k}", "federal", "fr")
                    for k in range(3)
                ]
                hits += [
                    _lang_hit(f"fr-{owner % 6}-{k}", "cantonal", "fr")
                    for k in range(6)
                ]
            results.append(hits)
        # Italian, a small pool: every query returns the same decisions.
        for query in range(2):
            searches.append(
                Search("it", f"it {issue} {query}", None, (issue,), False)
            )
            shift = (number + query) % 6
            results.append(italian[shift:] + italian[:shift] + italian_federal)

    ranked = merge_hits(searches, results, language="fr")
    assert ranked[0].hit.citation == "ATF 149 IV 289"
    selected = select_decisions(
        ranked, max_decisions=12, per_level_min=2, issue_ids=issues
    )
    assert "atf" in {c.hit.record_key for c in selected}
    # Summing contributions read eight Italian decisions; now they take at
    # most a quarter of the budget of a French question.
    assert sum(1 for c in selected if c.hit.language == "it") <= 3
    # Being returned by all twelve Italian searches is worth no more than
    # ranking first in three of them.
    top_italian = max(c.score for c in ranked if c.hit.language == "it")
    assert top_italian == 1.0


def _scored(
    key: str,
    score: float,
    *,
    leading: bool = False,
    best_rank: int = 10,
    level: str = "federal",
) -> Candidate:
    return Candidate(
        hit=_hit(key, level),
        order=0,
        score=score,
        issues=["I1"],
        strong_issues=["I1"],
        contributions=[score],
        leading=leading,
        best_rank=best_rank,
    )


def test_a_leading_decision_ranking_first_somewhere_is_read() -> None:
    ranked = [_scored(f"f{n}", 1.0 - n / 100) for n in range(8)]
    ranked += [
        _scored("strong-atf", 0.45, leading=True, best_rank=1),
        _scored("weak-atf", 0.1, leading=True, best_rank=0),
    ]
    ranked.sort(key=lambda c: -final_score(c))
    selected = select_decisions(
        ranked, max_decisions=4, per_level_min=0, issue_ids=["I1"]
    )
    keys = {c.hit.record_key for c in selected}
    # Its score is below the next decisions', but it ranked second in a
    # search: it is read. The other ranked first only because a search
    # matched little (its score is far below the best): it is not.
    assert "strong-atf" in keys
    assert "weak-atf" not in keys


def test_leading_decisions_leave_room_for_the_courts_practice() -> None:
    ranked = [
        _scored(f"atf{n}", 1.0, leading=True, best_rank=0) for n in range(10)
    ]
    ranked += [
        _scored(f"c{n}", 0.5, level="cantonal", best_rank=3) for n in range(10)
    ]
    selected = select_decisions(
        ranked, max_decisions=8, per_level_min=1, issue_ids=["I1"]
    )
    assert sum(1 for c in selected if c.leading) == 4
    # Without other decisions, leading ones fill the budget.
    only_leading = select_decisions(
        ranked[:10], max_decisions=8, per_level_min=1, issue_ids=["I1"]
    )
    assert len(only_leading) == 8


def test_co_cited_decisions_leave_the_forum_and_leading_quotas_alone() -> None:
    cited = [_scored(f"f{n}", 1.0 - n / 100) for n in range(4)]
    for candidate in cited:
        candidate.authority, candidate.cited_by = 2.0, 5
    leading = _scored("atf", 0.6, leading=True, best_rank=0)
    local = [_scored(f"ge{n}", 0.4, level="cantonal") for n in range(2)]
    for n, candidate in enumerate(local):
        candidate.hit = dataclasses.replace(candidate.hit, canton="GE")
        candidate.forum_score = 0.5 - n / 10
    ranked = sorted([*cited, leading, *local], key=lambda c: -final_score(c))

    selected = select_decisions(
        ranked,
        max_decisions=4,
        per_level_min=0,
        issue_ids=["I1"],
        forum="GE",
    )

    # Four places: one of the forum's courts (a third of four), the issue's
    # best decision, the leading decision ranking first in a search, then
    # the best remaining one; the forum's best by its forum score.
    assert sorted(c.hit.record_key for c in selected) == [
        "atf",
        "f0",
        "f1",
        "ge0",
    ]


# C2: a regime change applies to the decisions on its act, at its date ------


def _regime_plan() -> Plan:
    """G2: a dismissal with immediate effect (art. 337 CO) and the
    simplified procedure (CPC), with the ZPO revision of 2025."""
    plan = _plan()
    plan.issues = [
        PlannedIssue(
            "I1",
            "Licenciement immédiat",
            bases=[PlannedBasis("art. 337 CO", "Justes motifs.")],
            queries={"de": ["337 OR fristlose Kündigung wichtiger Grund"]},
        ),
        PlannedIssue(
            "I2",
            "Procédure simplifiée",
            bases=[PlannedBasis("art. 243 CPC", "Valeur litigieuse.")],
            queries={"de": ["243 ZPO vereinfachtes Verfahren"]},
        ),
    ]
    plan.regime_changes = [
        RegimeChange("ZPO", "2025-01-01"),
        RegimeChange("AIG: Einführung der migra", "2019-01-01"),
    ]
    return plan


def _dated(
    key: str, date: str, order: int, issues: tuple[str, ...]
) -> Candidate:
    candidate = _candidate(key, "federal", order, issues=issues, score=5.0)
    candidate.hit = dataclasses.replace(candidate.hit, decision_date=date)
    return candidate


def test_a_regime_change_demotes_only_the_decisions_on_its_act() -> None:
    # G2: the ZPO revision of 2025 halved the four leading cases on art. 337
    # CO; 1 of 4 gold decisions was read, 2 of 4 without the change.
    leading = _dated("337_co", "2016-03-01", 0, ("I1",))
    procedure = _dated("243_zpo", "2016-03-01", 1, ("I2",))
    both = _dated("both", "2016-03-01", 2, ("I1", "I2"))
    unfound = _dated("authority", "2016-03-01", 3, ())
    recent = _dated("recent", "2025-06-01", 4, ("I2",))

    ranked = apply_regime_changes(
        [leading, procedure, both, unfound, recent], _regime_plan()
    )

    assert procedure.score == 5.0 * FORMER_LAW_FACTOR
    assert [c.score for c in (leading, both, unfound, recent)] == [5.0] * 4
    assert ranked[-1] is procedure


def test_a_regime_change_on_an_unknown_act_is_ignored() -> None:
    # G5: the « acts » were the planner's descriptions cut at 40 characters.
    old = _dated("old", "2015-01-01", 0, ("I1",))
    plan = _regime_plan()
    plan.regime_changes = plan.regime_changes[1:]

    apply_regime_changes([old], plan)

    assert old.score == 5.0


def test_the_searches_give_a_replayed_plan_its_acts() -> None:
    # A replayed plan holds its issues' ids only, not their queries.
    plan = _regime_plan()
    plan.issues = [PlannedIssue(issue.id, "") for issue in plan.issues]
    searches = [
        Search("de", "243 ZPO vereinfachtes Verfahren", None, ("I2",), False)
    ]
    procedure = _dated("243_zpo", "2016-03-01", 0, ("I2",))

    apply_regime_changes([procedure], plan)
    assert procedure.score == 5.0
    apply_regime_changes([procedure], plan, searches)
    assert procedure.score == 5.0 * FORMER_LAW_FACTOR


def test_the_latest_change_for_every_decision_can_be_restored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(case_law, "REGIME_CHANGES_BY_ACT", False)
    leading = _dated("337_co", "2016-03-01", 0, ("I1",))

    apply_regime_changes([leading], _regime_plan())

    assert leading.score == 5.0 * FORMER_LAW_FACTOR


# S1: the ECtHR's first hit no longer scores as much as the first ATF -------


def _ecthr(key: str, score: float, citation: str) -> CaseLawHit:
    return _hit(
        key, "international", source="echr", score=score, citation=citation
    )


def test_a_grand_chamber_case_leads_against_switzerland() -> None:
    assert is_leading(_ecthr("CH", 1, "Ilnseher c. Suisse [GC], n° 10211/12"))
    assert is_leading(
        dataclasses.replace(
            _ecthr("CH", 1, "Ilnseher [GC], no. 10211/12"),
            respondents=("CHE",),
        )
    )
    assert not is_leading(
        dataclasses.replace(
            _ecthr("TR", 1, "Demirtaş c. Suisse [GC]"), respondents=("TUR",)
        )
    )


def test_a_weak_ecthr_match_does_not_outrank_the_leading_atf(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # G1 hand plan: Demirtaş c. Turquie [GC] was the pool's second, ahead of
    # ATF 143 IV 339 (sixth), on a match a third as good as the ATF's.
    searches = [
        Search("fr", "429 CPP tort moral détention", None, ("I1",), False),
        Search("fr", "indemnité détention injustifiée", None, ("I1",), False),
    ]
    demirtas = _ecthr("GC_TR", 9.0, "Demirtaş c. Turquie (n° 2) [GC]")
    results = [
        [
            _hit("F1", score=30.0),
            _hit("ATF", source="atf", score=27.0, citation="ATF 143 IV 339"),
            _hit("C1", "cantonal", source="chambre_penale", score=20.0),
            demirtas,
        ],
        [
            _hit("F2", score=24.0),
            _hit("F1", score=22.0),
            _hit("ATF", source="atf", score=21.0, citation="ATF 143 IV 339"),
            demirtas,
        ],
    ]

    assert level_weights(results[0]) == {"international": 9.0 / 30.0}
    ranked = [c.hit.record_key for c in merge_hits(searches, results)]
    assert ranked.index("ATF") < ranked.index("GC_TR")
    assert ranked[-1] == "GC_TR"

    monkeypatch.setattr(case_law, "SCORE_WEIGHTED_LEVELS", ())
    monkeypatch.setattr(case_law, "GRAND_CHAMBER_SWISS_OR_KEY", False)
    before = [c.hit.record_key for c in merge_hits(searches, results)]
    assert before.index("GC_TR") < before.index("ATF")


def test_an_echr_search_keeps_its_own_ranks() -> None:
    # No Swiss court in the search: nothing to compare with.
    hits = [_ecthr("E1", 3.0, "A c. Suisse"), _ecthr("E2", 2.0, "B c. Suisse")]
    assert level_weights(hits) == {}
    # Nor with scores that are not positive.
    assert level_weights([_hit("F1", score=-1.0), *hits]) == {}


# S2: the Swiss searches leave their places to the Swiss courts ------------


def test_the_swiss_searches_leave_the_ecthr_to_its_own_searches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # In a French search the ECtHR shared the 40 hits with the federal and
    # cantonal courts: about 13 each, against 20 in German or Italian.
    rule = Search("fr", "tort moral détention", None, ("I1",), False)
    adverse = Search("fr", "réduction faute", None, ("I1",), True)
    echr = Search("fr", "Suisse article 5 § 5", ("echr",), ("I1",), False)
    forum = Search(
        "fr", "tort moral", None, ("I1",), False, "forum", cantons=("GE",)
    )
    after_reading = Search(
        "fr", "perte de gain", None, ("I2",), False, "after_reading"
    )

    assert search_arguments(rule)["levels"] == SWISS_SEARCH_LEVELS
    assert search_arguments(adverse)["levels"] == SWISS_SEARCH_LEVELS
    assert search_arguments(after_reading)["levels"] == SWISS_SEARCH_LEVELS
    assert "international" not in SWISS_SEARCH_LEVELS
    assert {"federal", "cantonal", "administrative"} <= set(
        SWISS_SEARCH_LEVELS
    )
    assert "levels" not in search_arguments(echr)
    assert "levels" not in search_arguments(forum)

    # The ECtHR's judgment in French, which a French search can find.
    corpus = [
        dataclasses.replace(
            stored, hit=dataclasses.replace(stored.hit, language="fr")
        )
        if stored.hit.level == "international"
        else stored
        for stored in french_corpus()
    ]
    port = FakeCaseLaw(corpus)
    swiss = Search("fr", "compensation détention", None, ("I1",), False)

    def levels_found(search: Search) -> set[str]:
        return {hit.level for hit in case_law.run_search(port, search)}

    assert levels_found(swiss) == {"federal", "cantonal"}
    assert levels_found(dataclasses.replace(swiss, sources=("echr",))) == {
        "international"
    }
    monkeypatch.setattr(case_law, "SWISS_SEARCHES_WITHOUT_ECHR", False)
    assert "levels" not in search_arguments(rule)
    assert "international" in levels_found(swiss)
