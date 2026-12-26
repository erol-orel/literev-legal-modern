"""Tests of the co-citation authority step (``lr_research.authority``)."""

from __future__ import annotations

import dataclasses

from collections.abc import Sequence

import pytest

from research_fixtures import FakeCaseLaw, StoredDecision, atf_143_iv_339

from lr_contracts.research import CaseLawHit
from lr_research import authority
from lr_research.authority import (
    add_authorities,
    authority_bonus,
    citing_pool,
    count_citations,
)
from lr_research.case_law import (
    FORMER_LAW_FACTOR,
    RANK_K,
    CaseLawResult,
    Search,
    merge_hits,
    search_case_law,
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
    record_key: str,
    citation: str,
    *,
    source: str = "bundesgericht",
    level: str = "federal",
    language: str = "fr",
    canton: str = "",
) -> CaseLawHit:
    return CaseLawHit(
        source=source,
        record_key=record_key,
        court="",
        level=level,  # type: ignore[arg-type]
        citation=citation,
        decision_date="2020-01-01",
        language=language,
        title="",
        summary="",
        url="",
        score=1.0,
        canton=canton,
    )


def _candidate(
    hit: CaseLawHit,
    order: int,
    *,
    score: float = 0.5,
    passages: Sequence[str] = (),
    issue: str = "I1",
    forum_score: float = 0.0,
) -> Candidate:
    """A candidate ranking high for ``issue`` in a search."""
    return Candidate(
        hit=hit,
        order=order,
        score=score,
        issues=[issue],
        strong_issues=[issue],
        queries=[f"query {order}"],
        passages=list(passages),
        forum_score=forum_score,
    )


def _citing(count: int, cited: str, *, score: float = 0.5) -> list[Candidate]:
    """``count`` federal judgments whose passages cite ``cited``."""
    return [
        _candidate(
            _hit(f"CH_BGer_6B_{n}_2020", f"6B_{n}/2020"),
            n,
            score=score - n / 100,
            passages=[f"Selon la jurisprudence ({cited} consid. 2), ..."],
            issue=f"I{n % 2 + 1}",
        )
        for n in range(count)
    ]


class NoSearch:
    """A port that must not be called."""

    def search(self, query: str, **kwargs: object) -> list[CaseLawHit]:
        raise AssertionError(f"unexpected lookup of {query!r}")

    def fetch_text(self, source: str, record_key: str) -> str:
        return ""


def test_each_candidate_counts_once_and_never_for_itself() -> None:
    first = _candidate(
        _hit("ATF_142_IV_237", "ATF 142 IV 237", source="atf"),
        0,
        passages=[
            "ATF 142 IV 237 consid. 1; voir ATF 143 IV 339 et ATF 143 IV "
            "339 consid. 3",
        ],
    )
    second = _candidate(
        _hit("CH_BGer_6B_1_2020", "6B_1/2020"),
        1,
        passages=["ATF 143 IV 339; 142 IV 237"],
    )

    cited = count_citations([first, second])

    assert cited["atf:143:IV:339"].citing == {first.key, second.key}
    # Its own citation does not count; the list's second ATF is named whole.
    assert cited["atf:142:IV:237"].citing == {second.key}
    assert cited["atf:142:IV:237"].label == "ATF 142 IV 237"
    assert cited["atf:143:IV:339"].issues == ["I1"]


def test_a_decision_found_far_down_lends_no_issue() -> None:
    weak = _candidate(
        _hit("CH_BGer_6B_0_2020", "6B_0/2020"),
        0,
        passages=["ATF 143 IV 339"],
        issue="I2",
    )
    weak.strong_issues = []

    cited = count_citations([weak])

    # Found for I2 below the first ranks of its searches: the decision it
    # cites is not cited for I2.
    assert cited["atf:143:IV:339"].citing == {weak.key}
    assert cited["atf:143:IV:339"].issues == []


def test_the_docket_of_an_atf_is_its_own() -> None:
    atf = _candidate(
        _hit("ATF_143_IV_339", "ATF 143 IV 339", source="atf"),
        0,
        passages=["Arrêt 6B_478/2016 du 8 juin 2017."],
    )
    atf.twin = _hit("CH_BGer_6B_478_2016", "6B_478/2016")

    assert count_citations([atf]) == {}


def test_a_found_authority_climbs_the_ranking() -> None:
    citing = _citing(3, "ATF 143 IV 339")
    leading = _candidate(
        _hit("ATF_143_IV_339", "ATF 143 IV 339", source="atf"),
        3,
        score=0.05,
    )

    ranked = add_authorities(
        [*citing, leading], NoSearch(), sources=None, max_workers=2
    )

    assert ranked[0] is leading
    assert leading.cited_by == 3
    assert leading.authority == pytest.approx(authority.AUTHORITY_BONUS)
    assert all(c.cited_by == 0 and c.authority == 0 for c in citing)


def test_a_decision_cited_by_too_few_gets_no_bonus() -> None:
    citing = _citing(authority.COCITED_MIN - 1, "ATF 143 IV 339")
    leading = _candidate(
        _hit("ATF_143_IV_339", "ATF 143 IV 339", source="atf"), 9, score=0.05
    )

    ranked = add_authorities(
        [*citing, leading], NoSearch(), sources=None, max_workers=2
    )

    assert ranked[-1] is leading
    assert leading.cited_by == authority.COCITED_MIN - 1
    assert leading.authority == 0


def test_the_bonus_falls_with_the_authority_rank() -> None:
    counts = [7, 5, 5, 3]
    bonus = authority.AUTHORITY_BONUS

    assert authority_bonus(7, counts) == pytest.approx(bonus)
    assert authority_bonus(5, counts) == pytest.approx(
        bonus * (RANK_K + 1) / (RANK_K + 2)
    )
    assert authority_bonus(3, counts) == pytest.approx(
        bonus * (RANK_K + 1) / (RANK_K + 4)
    )
    assert authority_bonus(authority.COCITED_MIN - 1, counts) == 0


def test_an_authority_no_search_found_is_looked_up_and_added() -> None:
    port = FakeCaseLaw([atf_143_iv_339()], citation_only=["ATF_143_IV_339"])
    citing = _citing(3, "ATF 143 IV 339")

    ranked = add_authorities(
        citing, port, sources=None, max_workers=2, language="fr"
    )

    added = next(c for c in ranked if c.hit.record_key == "ATF_143_IV_339")
    assert ranked[0] is added
    assert port.calls == [("ATF 143 IV 339", (), None)]
    assert added.cited_by == 3
    assert added.leading
    # The lookup's highlights only repeat the citation: the reader gets
    # the citing candidates' issues and queries instead.
    assert added.passages == [] and added.hit.passages == ()
    assert sorted(added.issues) == ["I1", "I2"]
    assert added.queries[0] == "ATF 143 IV 339"
    assert "query 0" in added.queries


def test_a_lookup_returning_another_decision_adds_nothing() -> None:
    other = StoredDecision(
        _hit("CH_BGer_6B_9_2020", "6B_9/2020"), "ATF 143 IV 339 cité."
    )
    citing = _citing(3, "ATF 143 IV 339")

    ranked = add_authorities(
        citing, FakeCaseLaw([other]), sources=None, max_workers=2
    )

    assert [c.key for c in ranked] == [c.key for c in citing]


def test_a_lookup_finding_a_decision_already_found_adds_no_twin() -> None:
    docket = _candidate(_hit("CH_BGer_6B_478_2016", "6B_478/2016"), 3)
    ranked = [*_citing(3, "ATF 143 IV 339"), docket]
    atf = dataclasses.replace(
        _hit("ATF_143_IV_339", "ATF 143 IV 339", source="atf"),
        aliases=("6B_478/2016",),
    )
    port = FakeCaseLaw(
        [StoredDecision(atf, "")], citation_only=["ATF_143_IV_339"]
    )

    result = add_authorities(ranked, port, sources=None, max_workers=1)

    # The ATF was published from the judgment found: the judgment takes
    # its citations, and the ATF is not added beside it.
    assert port.calls == [("ATF 143 IV 339", (), None)]
    assert sorted(c.key for c in result) == sorted(c.key for c in ranked)
    assert docket.cited_by == 3
    assert docket.authority == pytest.approx(authority.AUTHORITY_BONUS)


def test_an_added_authority_stands_in_for_no_issue() -> None:
    """Each of four issues finds its own decision, then one citing an old
    ATF no search found. Cited for every issue, the ATF added by the lookup
    must not take the four issues' places in the reading set."""
    issue_ids = ["I1", "I2", "I3", "I4"]
    searches = [Search("fr", f"q{i}", None, (i,), False) for i in issue_ids]
    results = [
        [
            _hit(f"CH_BGer_6B_{n}00_2022", f"6B_{n}00/2022"),
            dataclasses.replace(
                _hit(f"CH_BGer_6B_{n}01_2022", f"6B_{n}01/2022"),
                passages=("Selon la jurisprudence (ATF 113 IV 93), ...",),
            ),
        ]
        for n in range(len(issue_ids))
    ]
    old = _hit("ATF_113_IV_93", "ATF 113 IV 93", source="atf")
    port = FakeCaseLaw(
        [StoredDecision(old, "")], citation_only=["ATF_113_IV_93"]
    )

    ranked = add_authorities(
        merge_hits(searches, results, language="fr"),
        port,
        sources=None,
        max_workers=2,
        language="fr",
    )
    added = next(c for c in ranked if c.hit.record_key == "ATF_113_IV_93")
    selected = select_decisions(
        ranked, max_decisions=4, per_level_min=0, issue_ids=issue_ids
    )

    assert added.cited_by == 4
    assert sorted(added.issues) == issue_ids and added.strong_issues == []
    assert sorted(c.hit.record_key for c in selected) == [
        f"CH_BGer_6B_{n}00_2022" for n in range(len(issue_ids))
    ]


def test_an_authority_cited_by_the_forum_alone_answers_no_issue() -> None:
    """An issue found only by the forum's searches (its keyword searches
    cut by the budget) has no decision ranking high for it. Three of its
    Geneva decisions cite an ATF no search found: the ATF added by the
    lookup must not take that issue's place in the reading set."""
    keyword = Search("fr", "q1", None, ("I1",), False)
    forum = Search(
        "fr", "q3", None, ("I3",), False, kind="forum", cantons=("GE",)
    )
    results = [
        [_hit("CH_BGer_6B_1_2022", "6B_1/2022")],
        [
            dataclasses.replace(
                _hit(
                    f"GE_ACPR_{n}",
                    f"ACPR/{n}/2021",
                    source="chambre_penale",
                    level="cantonal",
                    canton="GE",
                ),
                passages=("Selon la jurisprudence (ATF 113 IV 93), ...",),
            )
            for n in range(3)
        ],
    ]
    old = _hit("ATF_113_IV_93", "ATF 113 IV 93", source="atf")
    port = FakeCaseLaw(
        [StoredDecision(old, "")], citation_only=["ATF_113_IV_93"]
    )

    ranked = add_authorities(
        merge_hits([keyword, forum], results, language="fr"),
        port,
        sources=None,
        max_workers=1,
        forum="GE",
        language="fr",
    )
    added = next(c for c in ranked if c.hit.record_key == "ATF_113_IV_93")
    selected = select_decisions(
        ranked,
        max_decisions=2,
        per_level_min=0,
        issue_ids=["I1", "I3"],
        forum="GE",
    )

    assert added.cited_by == 3 and added.issues == []
    # I3 is answered by a decision its searches found.
    assert [c.hit.record_key for c in selected] == [
        "CH_BGer_6B_1_2022",
        "GE_ACPR_0",
    ]


def test_a_failing_lookup_is_skipped() -> None:
    port = FakeCaseLaw([atf_143_iv_339()], failing_queries=["ATF 143 IV 339"])
    citing = _citing(3, "ATF 143 IV 339")

    ranked = add_authorities(citing, port, sources=None, max_workers=2)

    assert len(ranked) == 3


def test_the_lookups_are_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(authority, "AUTHORITY_LOOKUPS", 1)
    citing = [
        _candidate(
            _hit(f"CH_BGer_6B_{n}_2020", f"6B_{n}/2020"),
            n,
            passages=["ATF 140 III 1, ATF 141 III 2 et ATF 141 III 2."],
        )
        for n in range(3)
    ]
    citing[0].passages.append("ATF 141 III 2")
    citing.append(
        _candidate(
            _hit("CH_BGer_6B_7_2020", "6B_7/2020"),
            7,
            passages=["ATF 141 III 2"],
        )
    )
    port = FakeCaseLaw([])

    add_authorities(citing, port, sources=("atf",), max_workers=2)

    # The most cited first: ATF 141 III 2 (4 candidates) before 140 III 1.
    assert port.calls == [("ATF 141 III 2", (), ("atf",))]


def test_pool_zero_turns_the_step_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(authority, "AUTHORITY_POOL", 0)
    citing = _citing(3, "ATF 143 IV 339")

    assert (
        add_authorities(citing, NoSearch(), sources=None, max_workers=1)
        == citing
    )
    assert all(c.cited_by == 0 for c in citing)


def test_the_forum_decisions_cite_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(authority, "AUTHORITY_POOL", 2)
    ranked = _citing(3, "ATF 143 IV 339")
    local = _candidate(
        _hit(
            "AARP_1_2021",
            "AARP/1/2021",
            source="chambre_penale",
            level="cantonal",
            canton="GE",
        ),
        3,
        score=0.0,
        forum_score=0.4,
    )
    ranked.append(local)

    pool = citing_pool(ranked, "GE")

    assert [c.key for c in pool] == [
        ranked[0].key,
        ranked[1].key,
        local.key,
    ]
    assert citing_pool(ranked, "") == ranked[:2]


def _geneva_stage(
    regime_changes: Sequence[RegimeChange] = (),
) -> CaseLawResult:
    """The case-law stage over three Geneva judgments citing ATF 143 IV
    339, which no query finds."""
    decisions = [
        StoredDecision(
            _hit(
                f"GE_{n}",
                f"ACPR/{n}/2021",
                source="chambre_penale",
                level="cantonal",
                canton="GE",
            ),
            "Indemnisation de la détention injustifiée: le montant "
            "journalier suit l'ATF 143 IV 339 consid. 3.1.",
        )
        for n in range(3)
    ]
    port = FakeCaseLaw(
        [*decisions, atf_143_iv_339()],
        passages=True,
        citation_only=["ATF_143_IV_339"],
    )
    plan = Plan(
        language="fr",
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue(
                "I1",
                "Montant de l'indemnité ?",
                bases=[PlannedBasis("art. 429 al. 1 let. c CPP", "")],
                queries={"fr": ["indemnisation détention journalier"]},
            )
        ],
        procedure=[],
        evidence=[],
        regime_changes=list(regime_changes),
    )
    return search_case_law(
        plan,
        port,
        languages=["fr"],
        sources=None,
        include_international=False,
        max_decisions=4,
        per_level_min=1,
        max_workers=2,
        on_step=lambda done, total: None,
    )


def test_the_case_law_stage_adds_the_authority() -> None:
    """End to end: three judgments cite a leading decision whose own words
    no query matches; it joins the candidates before the selection."""
    result = _geneva_stage()

    leading = next(
        c for c in result.ranked if c.hit.record_key == "ATF_143_IV_339"
    )
    assert leading.cited_by == 3
    assert leading in result.selected
    assert len(result.results) == len(result.searches)


def test_an_added_authority_under_the_former_law_is_demoted() -> None:
    result = _geneva_stage([RegimeChange("CPP", "2018-01-01")])

    # Dated 8 June 2017, the ATF added by the lookup keeps the former law's
    # share of its bonus, as a decision a search found does.
    leading = next(
        c for c in result.ranked if c.hit.record_key == "ATF_143_IV_339"
    )
    assert leading.cited_by == 3
    assert leading.authority == pytest.approx(
        authority.AUTHORITY_BONUS * FORMER_LAW_FACTOR
    )


def test_forum_own_is_what_the_forum_searches_alone_gave() -> None:
    keyword = Search("fr", "q1", None, ("I1",), False)
    forum = Search(
        "fr", "q3", None, ("I1",), False, kind="forum", cantons=("GE",)
    )
    local = [
        _hit(
            f"GE_CAPH_{n}",
            f"CAPH/{n}/2021",
            source="chambre_civile",
            level="cantonal",
            canton="GE",
        )
        for n in range(2)
    ]
    ranked = merge_hits(
        [keyword, forum], [[local[0]], [local[1], local[0]]], language="fr"
    )
    first = next(c for c in ranked if c.hit.record_key == "GE_CAPH_0")
    second = next(c for c in ranked if c.hit.record_key == "GE_CAPH_1")
    # First of a search of every court: the best forum_score, but the
    # forum's own search ranked it second.
    assert first.forum_score == 1.0
    assert first.forum_own < 1.0
    assert second.forum_own == second.forum_score == 1.0
