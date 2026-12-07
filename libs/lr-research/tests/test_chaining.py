"""Tests of citation chaining: following the leading decisions cited."""

from __future__ import annotations

import dataclasses

from typing import Any

from research_fixtures import (
    ALL_ARTICLES,
    ATF_TEXT,
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    StoredDecision,
    atf_143_iv_339,
    french_corpus,
    plan_response,
    reading_response,
    writing_response,
)

from lr_contracts.research import CaseLawHit
from lr_research import ResearchOptions, ResearchPorts, run_research
from lr_research.case_law import Search, is_leading, merge_hits
from lr_research.chaining import (
    MAX_CHAIN_LOOKUPS,
    MAX_CHAINED,
    cited_targets,
    dedupe_reads,
    find_cited,
    read_keys,
)
from lr_research.model import Candidate, ReadDecision
from lr_research.preview import Preview


def _read(
    hit: CaseLawHit,
    *,
    cited: list[str] = (),  # type: ignore[assignment]
    issues: tuple[str, ...] = ("I1",),
    relevance: str = "high",
    text: str = "",
    ok: bool = True,
) -> ReadDecision:
    return ReadDecision(
        candidate=Candidate(
            hit=hit,
            order=0,
            issues=list(issues),
            queries=[f"query {hit.record_key}"],
            leading=is_leading(hit),
        ),
        ok=ok,
        holding="",
        relevance="",
        relevance_level=relevance,
        stance="neutral",
        pinpoint="",
        quote="",
        quote_verified=False,
        amounts=[],
        issues=list(issues),
        source_text=text,
        cited=list(cited),
    )


def _stored(citation: str) -> StoredDecision:
    return next(d for d in french_corpus() if d.hit.citation == citation)


def test_leading_decisions_are_followed_first() -> None:
    geneva = _stored("ACPR/9001/2099").hit
    vaud = _stored("CREP 2099/9001").hit
    reads = [
        _read(geneva, cited=["6B_909/2015", "ATF 143 IV 339 consid. 3.1"]),
        _read(vaud, cited=["6B_909/2015"], issues=("I2",)),
        _read(vaud, cited=["ATF 999 IV 1"], relevance="none"),
    ]
    targets = cited_targets(reads, known=set())
    # ATF first although the docket is cited more often; the irrelevant
    # read's citation is not followed.
    assert [(key, label) for key, label, _, _ in targets] == [
        ("atf:143:IV:339", "ATF 143 IV 339"),
        ("docket:6B:909:2015", "6B_909/2015"),
    ]
    assert targets[1][2] == ["I1", "I2"]
    assert cited_targets(reads, known={"atf:143:IV:339"})[0][1] == (
        "6B_909/2015"
    )

    many = [_read(geneva, cited=[f"ATF {n} IV 1" for n in range(120, 140)])]
    assert len(cited_targets(many, known=set())) == MAX_CHAIN_LOOKUPS


def test_a_lookup_is_accepted_only_for_the_cited_decision() -> None:
    atf = atf_143_iv_339()
    other = dataclasses.replace(
        atf,
        hit=dataclasses.replace(
            atf.hit, record_key="other", citation="ATF 143 IV 340"
        ),
    )
    port = FakeCaseLaw([other, atf])
    targets = [("atf:143:IV:339", "ATF 143 IV 339", ["I1"], ["q"])]
    [found] = find_cited(port, targets, first_order=10)
    assert found.hit.record_key == "ATF_143_IV_339"
    assert found.chained and found.leading
    assert (found.order, found.issues, found.queries) == (
        10,
        ["I1"],
        ["ATF 143 IV 339", "q"],
    )
    # Only the wrong decision answers the lookup: nothing is added.
    assert find_cited(FakeCaseLaw([other]), targets, first_order=10) == []
    # A failing lookup is skipped.
    failing = FakeCaseLaw([atf], failing_queries=["ATF 143 IV 339"])
    assert find_cited(failing, targets, first_order=10) == []


def test_a_judgment_read_as_atf_and_as_docket_is_kept_once() -> None:
    atf_hit = atf_143_iv_339().hit
    docket_hit = dataclasses.replace(
        atf_hit,
        source="bundesgericht",
        record_key="CH_BGer_6B_478_2016",
        citation="6B_478/2016",
    )
    atf = _read(atf_hit, text=ATF_TEXT, issues=("I1",))
    docket = _read(docket_hit, text=ATF_TEXT, issues=("I2",))
    assert "docket:6B:478:2016" in read_keys(atf)
    [kept] = dedupe_reads([docket, atf])
    assert kept is atf
    assert kept.issues == ["I1", "I2"]


def test_the_preview_shows_a_judgment_read_twice_once() -> None:
    atf_hit = atf_143_iv_339().hit
    docket_hit = dataclasses.replace(
        atf_hit,
        source="bundesgericht",
        record_key="CH_BGer_6B_478_2016",
        citation="6B_478/2016",
    )
    atf = _read(atf_hit, text=ATF_TEXT, issues=("I1",))
    docket = _read(docket_hit, text=ATF_TEXT, issues=("I2",))
    snapshots: list[dict[str, Any]] = []
    preview = Preview(snapshots.append, QUESTION)
    preview.decisions([docket.candidate, atf.candidate], found=2)
    preview.read(docket)
    assert [d["status"] for d in snapshots[-1]["decisions"]] == [
        "read",
        "pending",
    ]
    preview.read(atf)
    [shown] = snapshots[-1]["decisions"]
    assert (shown["citation"], shown["status"]) == ("ATF 143 IV 339", "read")
    assert shown["issues"] == ["I1", "I2"]
    # The pipeline's own readings are left as they were.
    assert (atf.issues, docket.issues) == (["I1"], ["I2"])


def test_pipeline_reads_a_leading_decision_found_only_by_citation() -> None:
    corpus = french_corpus()
    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writing_response,
    )
    case_law = FakeCaseLaw(corpus, citation_only=["ATF_143_IV_339"])
    memo: dict[str, Any] = run_research(
        QUESTION,
        ResearchPorts(
            case_law=case_law, statutes=FakeStatutes(ALL_ARTICLES), llm=llm
        ),
        ResearchOptions(),
    )
    # No keyword search found it; the decisions citing it led to it.
    lookups = [
        query for query, languages, _ in case_law.calls if not languages
    ]
    assert lookups[0] == "ATF 143 IV 339"
    atf = next(
        d for d in memo["case_law"] if d["citation"] == "ATF 143 IV 339"
    )
    assert atf["pinpoint"] == "consid. 3.1"
    assert memo["case_law"][0]["citation"] == "ATF 143 IV 339"
    assert (
        sum(
            "Citation: ATF 143 IV 339" in user
            for _, _, user in llm.stage_calls("reading")
        )
        == 1
    )


def test_chaining_skips_cited_decisions_missing_from_the_index() -> None:
    atf = atf_143_iv_339()
    port = FakeCaseLaw([atf])
    # Five more-cited decisions are not in the index: the lookups go on
    # until the cited decision that is there has been found.
    targets = [
        (f"atf:{n}:IV:1", f"ATF {n} IV 1", ["I1"], ["q"])
        for n in range(130, 135)
    ] + [("atf:143:IV:339", "ATF 143 IV 339", ["I1"], ["q"])]
    [found] = find_cited(port, targets, first_order=0)
    assert found.hit.citation == "ATF 143 IV 339"
    assert len(port.calls) == 6


def test_chaining_takes_a_decision_the_searches_already_found() -> None:
    atf = atf_143_iv_339()
    port = FakeCaseLaw([atf])
    [candidate] = merge_hits(
        [Search("fr", "429 CPP", None, ("I1",), False)], [[atf.hit]]
    )
    targets = [("atf:143:IV:339", "BGE 143 IV 339", ["I2"], ["q"])]
    [found] = find_cited(port, targets, first_order=0, found=[candidate])
    # No lookup: the candidate (with its passages and queries) is reused.
    assert found is candidate and found.chained
    assert found.issues == ["I1", "I2"]
    assert port.calls == []


def test_chaining_stops_once_enough_decisions_are_found() -> None:
    stored = [
        dataclasses.replace(
            atf_143_iv_339(),
            hit=dataclasses.replace(
                atf_143_iv_339().hit,
                record_key=f"ATF_{n}",
                citation=f"ATF {n} IV 1",
            ),
        )
        for n in range(130, 140)
    ]
    port = FakeCaseLaw(stored)
    targets = [
        (f"atf:{n}:IV:1", f"ATF {n} IV 1", ["I1"], ["q"])
        for n in range(130, 140)
    ]
    found = find_cited(port, targets, first_order=0)
    assert len(found) == MAX_CHAINED
    assert len(port.calls) == MAX_CHAINED
