"""Tests of the retrieval aids: the forum canton and ATF twins."""

from __future__ import annotations

import dataclasses
import logging

import pytest

from research_fixtures import ATF_TEXT, FakeCaseLaw, StoredDecision

from lr_contracts.research import CaseLawHit
from lr_research import case_law
from lr_research.case_law import (
    Search,
    build_searches,
    merge_hits,
    search_case_law,
    search_kind,
    select_decisions,
)
from lr_research.chaining import cited_targets, find_cited, read_keys
from lr_research.citations import decision_keys
from lr_research.model import Candidate, Plan, PlannedIssue, ReadDecision
from lr_research.planning import plan_record, validate_plan


def _hit(
    source: str,
    key: str,
    *,
    level: str = "federal",
    citation: str = "",
    canton: str = "",
    aliases: tuple[str, ...] = (),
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
        score=1.0,
        passages=passages,
        canton=canton,
        aliases=aliases,
    )


def _plan(forum: str = "GE", language: str = "fr") -> Plan:
    return Plan(
        language=language,
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue(
                "I1",
                "Tort moral pour détention injustifiée",
                queries={
                    "fr": ["429 CPP tort moral", "429 CPP montant journalier"],
                    "de": ["429 StPO Genugtuung"],
                },
                adverse_queries={"fr": ["429 CPP tort moral réduit"]},
            ),
            PlannedIssue(
                "I2",
                "Perte de gain",
                queries={"fr": ["429 CPP perte de gain"]},
            ),
        ],
        procedure=[],
        evidence=[],
        forum_canton=forum,
    )


# Searches ---------------------------------------------------------------------


def test_forum_searches_come_first_and_escape_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(case_law, "MAX_SEARCHES", 2)
    searches, dropped = build_searches(
        _plan(),
        languages=["fr", "de"],
        sources=None,
        include_international=False,
    )
    assert [search_kind(s) for s in searches] == [
        "forum",
        "forum",
        "rule",
        "rule",
    ]
    forum = searches[0]
    assert (forum.language, forum.query, forum.cantons) == (
        "fr",
        "429 CPP tort moral",
        ("GE",),
    )
    # The cap only trims keyword searches, and says which.
    assert [s.query for s in dropped] == [
        "429 CPP perte de gain",
        "429 CPP tort moral réduit",
        "429 CPP montant journalier",
    ]
    assert {search_kind(s) for s in dropped} == {"rule", "adverse"}


def test_dropped_searches_are_logged_as_counts_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # The planner's queries carry the client's facts: they stay in the
    # memo's search_trace, never in the logs.
    monkeypatch.setattr(case_law, "MAX_SEARCHES", 1)
    with caplog.at_level(logging.INFO, logger="lr_research.case_law"):
        result = search_case_law(
            _plan(""),
            FakeCaseLaw([]),
            languages=["fr"],
            sources=None,
            include_international=False,
            max_decisions=3,
            per_level_min=1,
            max_workers=1,
            on_step=lambda done, total: None,
        )
    assert result.dropped
    assert "dropped" in caplog.text
    assert not any(search.query in caplog.text for search in result.dropped)


def test_only_the_swiss_keyword_searches_require_most_terms() -> None:
    # Measured on the Swiss searches (rule, adverse, forum) only; the ECHR
    # queries still match on any term.
    plan = _plan()
    plan.issues[0].echr_queries = {"en": ["Article 5 § 5 compensation"]}
    port = FakeCaseLaw([])
    search_case_law(
        plan,
        port,
        languages=["fr", "de"],
        sources=None,
        include_international=True,
        max_decisions=3,
        per_level_min=1,
        max_workers=1,
        on_step=lambda done, total: None,
    )
    assert port.most_terms == {
        "429 CPP tort moral": True,
        "429 StPO Genugtuung": True,
        "429 CPP perte de gain": True,
        "429 CPP tort moral réduit": True,
        "429 CPP montant journalier": True,
        "Article 5 § 5 compensation": False,
    }


def test_the_forum_search_uses_a_language_of_the_forum_courts() -> None:
    def forum_searches(plan: Plan) -> list[Search]:
        searches, _ = build_searches(
            plan,
            languages=["fr", "de", "it"],
            sources=None,
            include_international=False,
        )
        return [s for s in searches if s.kind == "forum"]

    # A French question about a Zurich matter: the German query.
    [zurich] = forum_searches(_plan("ZH"))
    assert (zurich.language, zurich.query) == ("de", "429 StPO Genugtuung")
    # Fribourg's courts use French and German: the question's language.
    assert {s.language for s in forum_searches(_plan("FR"))} == {"fr"}
    # No Italian query for a Ticino matter, and no forum: no forum search.
    assert forum_searches(_plan("TI")) == []
    assert forum_searches(_plan("")) == []


# Merging and selection ----------------------------------------------------------


def test_an_atf_and_its_docket_are_one_decision_under_the_atf() -> None:
    docket = _hit(
        "bundesgericht",
        "CH_BGer_6B_478_2016",
        citation="6B_478/2016",
        passages=("docket text",),
    )
    atf = _hit(
        "atf",
        "ATF_143_IV_339",
        citation="ATF 143 IV 339",
        aliases=("6B_478/2016",),
        passages=("atf text",),
    )
    other = _hit("bundesgericht", "other")
    searches = [
        Search("fr", "a", None, ("I1",), False),
        Search("de", "b", None, ("I2",), False),
    ]
    # The docket ranks first in the first search, the ATF second in the
    # second: one candidate, the ATF, with the better rank of each search.
    ranked = merge_hits(searches, [[docket, other], [other, atf]])
    [twin] = [c for c in ranked if c.hit.record_key != "other"]
    assert twin.key == ("atf", "ATF_143_IV_339")
    assert twin.leading is True
    assert twin.best_rank == 0
    assert twin.issues == ["I1", "I2"]
    assert twin.passages == ["atf text"]
    assert len(ranked) == 2
    # Found together by one search, they count once.
    [both] = merge_hits(searches[:1], [[atf, docket]])
    assert both.contributions == [1.0]
    assert both.key == ("atf", "ATF_143_IV_339")


def test_decisions_without_aliases_are_never_merged() -> None:
    # The French and English versions of an ECtHR judgment cite the same
    # application but carry no aliases: two documents, two candidates.
    french = _hit("echr", "001-1", level="international", citation="n° 1/20")
    english = _hit("echr", "001-2", level="international", citation="no. 1/20")
    ranked = merge_hits(
        [Search("fr", "a", None, ("I1",), False)], [[french, english]]
    )
    assert len(ranked) == 2


def _forum_case() -> tuple[list[Search], list[list[CaseLawHit]]]:
    """G1 « à Genève »: the rule searches find federal decisions and other
    cantons' practice; only the Geneva-scoped search ranks AARP/318/2021."""
    federal = [
        _hit("atf", f"atf{n}", citation=f"ATF 14{n} IV 1") for n in "12"
    ]
    federal += [
        _hit("bundesgericht", f"6B_{n}", citation=f"6B_{n}/2020")
        for n in range(1, 5)
    ]
    others = [
        _hit("ne_tc", "ARMP.2021.73", level="cantonal", canton="NE"),
        _hit("ne_tc", "ARMP.2014.71", level="cantonal", canton="NE"),
        _hit("fr_tc", "502 2022 42", level="cantonal", canton="FR"),
    ]
    aarp = _hit(
        "chambre_penale",
        "AARP_318_2021",
        level="cantonal",
        canton="GE",
        citation="AARP/318/2021",
    )
    searches = [
        Search("fr", "rule 1", None, ("I1",), False),
        Search("fr", "rule 2", None, ("I1",), False),
        Search(
            "fr", "forum", None, ("I1",), False, kind="forum", cantons=("GE",)
        ),
    ]
    results = [federal + others, federal + others + [aarp], [aarp]]
    return searches, results


def test_forum_decisions_get_reserved_slots_not_a_better_rank() -> None:
    searches, results = _forum_case()
    ranked = merge_hits(searches, results, language="fr")
    aarp = next(c for c in ranked if c.hit.citation == "AARP/318/2021")
    # The forum search does not rank it among all decisions...
    assert ranked[-1] is aarp
    assert aarp.forum_score > aarp.score
    # ...but it is read when the matter is pleaded in Geneva.
    chosen = select_decisions(
        ranked, max_decisions=6, per_level_min=2, issue_ids=["I1"], forum="GE"
    )
    assert aarp in chosen
    assert len(chosen) == 6
    without = select_decisions(
        ranked, max_decisions=6, per_level_min=2, issue_ids=["I1"]
    )
    assert aarp not in without


def test_the_forum_reserve_respects_the_score_floor() -> None:
    searches, results = _forum_case()
    # Found only far down another search, never by the forum search.
    ranked = merge_hits(searches[:2], results[:2], language="fr")
    aarp = next(c for c in ranked if c.hit.citation == "AARP/318/2021")
    aarp.forum_score = 0.01
    chosen = select_decisions(
        ranked, max_decisions=6, per_level_min=2, issue_ids=["I1"], forum="GE"
    )
    assert aarp not in chosen


def test_each_forum_search_gets_its_best_decision_read() -> None:
    # Two issues whose forum searches find different Geneva decisions, none
    # found by the keyword searches, which rank a leading decision first.
    atf = _hit("atf", "atf", citation="ATF 149 IV 289")
    federal = [_hit("bundesgericht", f"F{n}") for n in range(8)]
    vaud = [
        _hit("vd_tc", f"V{n}", level="cantonal", canton="VD") for n in range(8)
    ]
    geneva = [
        _hit("ge_tp", f"G{n}", level="cantonal", canton="GE") for n in range(6)
    ]
    searches: list[Search] = []
    results: list[list[CaseLawHit]] = []
    for n, issue in enumerate(("I1", "I2")):
        for q in range(3):
            searches.append(
                Search("fr", f"{issue} {q}", None, (issue,), False)
            )
            results.append([atf, *federal[q : q + 4], *vaud[q : q + 4]])
        searches.append(
            Search(
                "fr",
                f"{issue} forum",
                None,
                (issue,),
                False,
                kind="forum",
                cantons=("GE",),
            )
        )
        results.append(geneva[3 * n : 3 * n + 3])
    ranked = merge_hits(searches, results, language="fr")
    chosen = select_decisions(
        ranked,
        max_decisions=12,
        per_level_min=2,
        issue_ids=["I1", "I2"],
        forum="GE",
    )
    # Each forum search's first decision, scored by its best hit.
    assert [c.hit.record_key for c in chosen if c.hit.canton == "GE"] == [
        "G0",
        "G3",
    ]


def test_the_case_law_stage_searches_and_reads_the_forum_courts() -> None:
    text = "429 CPP tort moral détention injustifiée indemnité "
    corpus = [
        StoredDecision(
            _hit("atf", "atf1", citation="ATF 143 IV 339"), text * 4
        ),
        StoredDecision(
            _hit("ne_tc", "ARMP.2021.73", level="cantonal", canton="NE"),
            text * 3,
        ),
        StoredDecision(
            _hit("fr_tc", "502 2022 42", level="cantonal", canton="FR"),
            text * 2,
        ),
        StoredDecision(
            _hit(
                "chambre_penale",
                "AARP_318_2021",
                level="cantonal",
                canton="GE",
                citation="AARP/318/2021",
            ),
            "Chambre pénale d'appel : tort moral, 100 fr. par jour.",
        ),
    ]
    port = FakeCaseLaw(corpus)

    def read(forum: str) -> list[str]:
        result = search_case_law(
            _plan(forum),
            port,
            languages=["fr"],
            sources=None,
            include_international=False,
            max_decisions=3,
            per_level_min=1,
            max_workers=1,
            on_step=lambda done, total: None,
        )
        return [c.hit.citation for c in result.selected]

    assert "AARP/318/2021" not in read("")
    assert "AARP/318/2021" in read("GE")
    assert ("429 CPP tort moral", ("GE",)) in port.scoped


# Planning -----------------------------------------------------------------------


def _raw_plan(**issue: object) -> dict[str, object]:
    return {
        "language": "fr",
        "issues": [
            {"question": "Tort moral", "queries": {"fr": ["429 CPP"]}, **issue}
        ],
    }


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("GE", "GE"),
        ("vd", "VD"),
        (" ZH ", "ZH"),
        ("Genève", ""),
        ("XX", ""),
        (None, ""),
        (12, ""),
    ],
)
def test_validate_plan_reads_the_forum_canton(
    value: object, expected: str
) -> None:
    raw = {**_raw_plan(), "forum_canton": value}
    plan = validate_plan(raw, query_languages=["fr"], fallback_language="fr")
    assert plan.forum_canton == expected


def test_the_traced_plan_rebuilds_the_same_searches() -> None:
    raw = {
        "language": "fr",
        "forum_canton": "GE",
        "regime_changes": [{"act": "CPP", "since": "2011-01-01"}],
        "issues": [
            {
                "question": "Tort moral",
                "queries": {"fr": ["429 CPP tort moral"], "de": ["429 StPO"]},
                "adverse_queries": {"fr": ["429 CPP réduit"]},
                "echr_queries": {"en": ["Article 5 § 5 compensation"]},
            }
        ],
    }
    options = {"query_languages": ["fr", "de"], "fallback_language": "fr"}
    plan = validate_plan(raw, **options)  # type: ignore[arg-type]
    replayed = validate_plan(plan_record(plan), **options)  # type: ignore[arg-type]
    assert replayed.forum_canton == "GE"
    assert replayed.regime_changes == plan.regime_changes
    assert replayed.issues == plan.issues
    assert build_searches(
        replayed,
        languages=["fr", "de"],
        sources=None,
        include_international=True,
    ) == build_searches(
        plan, languages=["fr", "de"], sources=None, include_international=True
    )


# Chaining -----------------------------------------------------------------------


def _read(
    hit: CaseLawHit, *, text: str = "", cited: tuple[str, ...] = ()
) -> ReadDecision:
    return ReadDecision(
        candidate=Candidate(hit=hit, order=0, issues=["I1"], leading=True),
        ok=True,
        holding="",
        relevance="",
        relevance_level="high",
        stance="neutral",
        pinpoint="",
        quote="",
        quote_verified=False,
        amounts=[],
        issues=["I1"],
        source_text=text,
        cited=list(cited),
    )


def test_the_stored_docket_names_the_atf_without_its_header() -> None:
    atf = _hit(
        "atf",
        "ATF_143_IV_339",
        citation="ATF 143 IV 339",
        aliases=("6B_478/2016",),
    )
    # A text without its header (an excerpt): the stored docket still counts.
    read = _read(atf, text="3.1 Afin d'avoir droit à l'indemnité")
    assert "docket:6B:478:2016" in read_keys(read)
    other = _read(
        _hit("ge", "x", level="cantonal"), cited=("6B_478/2016 consid. 3",)
    )
    assert cited_targets([read, other], read_keys(read)) == []
    # A search that found the ATF answers a citation of its docket.
    found = Candidate(hit=atf, order=0)
    target = ("docket:6B:478:2016", "6B_478/2016", ["I2"], [])
    assert find_cited(FakeCaseLaw([]), [target], 5, found=[found]) == [found]


def test_documents_imported_before_the_docket_field_still_dedupe() -> None:
    # No aliases: the docket comes from the ATF's header, as before.
    atf = _hit("atf", "ATF_143_IV_339", citation="ATF 143 IV 339")
    assert "docket:6B:478:2016" in read_keys(_read(atf, text=ATF_TEXT))
    assert "docket:6B:478:2016" not in decision_keys(atf)
    with_alias = dataclasses.replace(atf, aliases=("6B_478/2016",))
    assert "docket:6B:478:2016" in decision_keys(with_alias)
