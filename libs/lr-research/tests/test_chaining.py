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
from lr_research import ResearchOptions, ResearchPorts, chaining, run_research
from lr_research.case_law import Search, is_leading, merge_hits
from lr_research.chaining import (
    MAX_CHAIN_LOOKUPS,
    MAX_CHAINED,
    authority_targets,
    cited_targets,
    dedupe_reads,
    find_cited,
    read_keys,
    read_part,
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


def _atf(citation: str) -> CaseLawHit:
    volume, part, page = citation.split()[1:]
    return dataclasses.replace(
        _stored("ACPR/9001/2099").hit,
        source="atf",
        record_key=f"CH_BGE_{volume}_{part}_{page}",
        citation=citation,
        level="federal",
        canton="",
    )


def test_chaining_prefers_the_part_the_reads_belong_to_then_recent() -> None:
    # G1 run 93: the reads, criminal-law ATF (part IV), cited the victim
    # support ATF 125 II 554 three times and ATF 142 IV 237, the proof of
    # lost earnings, once.
    geneva = _stored("ACPR/9001/2099").hit
    reads = [
        _read(_atf("ATF 143 IV 339"), cited=["ATF 125 II 554"]),
        _read(_atf("ATF 149 IV 289"), cited=["ATF 125 II 554"]),
        _read(
            geneva,
            cited=[
                "ATF 125 II 554",
                "ATF 113 IV 93",
                "ATF 142 IV 237 consid. 1.3.1",
                "ATF 135 IV 43",
                "ATF 135 IV 43",
            ],
        ),
        _read(_atf("ATF 141 IV 236"), cited=["ATF 135 IV 43"]),
    ]
    assert read_part(reads) == "IV"
    keys = [key for key, _, _, _ in cited_targets(reads, known=set())]
    assert keys == [
        "atf:135:IV:43",
        "atf:142:IV:237",
        "atf:113:IV:93",
        "atf:125:II:554",
    ]


def test_no_part_prevails_without_leading_reads_or_on_a_tie() -> None:
    geneva = _stored("ACPR/9001/2099").hit
    assert read_part([_read(geneva, cited=["ATF 143 IV 339"])]) == ""
    tie = [_read(_atf("ATF 143 IV 339")), _read(_atf("ATF 140 I 246"))]
    assert read_part(tie) == ""
    # Without a part, the most cited first, then the most recent.
    reads = [
        *tie,
        _read(geneva, cited=["ATF 125 II 554", "ATF 142 IV 237"]),
        _read(geneva, cited=["ATF 125 II 554"]),
    ]
    keys = [key for key, _, _, _ in cited_targets(reads, known=set())]
    assert keys == ["atf:125:II:554", "atf:142:IV:237"]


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
    preview = Preview(snapshots.append)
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


def _found(citation: str, cited_by: int, order: int) -> Candidate:
    """A decision the searches found, cited by ``cited_by`` of them."""
    hit = dataclasses.replace(
        atf_143_iv_339().hit,
        source="atf" if citation.startswith("ATF") else "bundesgericht",
        record_key=citation.replace(" ", "_").replace("/", "_"),
        citation=citation,
    )
    return Candidate(
        hit=hit,
        order=order,
        issues=["I1"],
        queries=[f"query {order}"],
        leading=is_leading(hit),
        cited_by=cited_by,
    )


def test_authorities_are_read_on_the_reads_and_the_decisions_found() -> None:
    # G1: the model left out ATF 141 IV 236 (cited by five decisions found)
    # and one read cited it; chaining took four others cited once.
    geneva = _stored("ACPR/9001/2099").hit
    vaud = _stored("CREP 2099/9001").hit
    ranked = [
        _found("6B_472/2012", 4, 0),  # cited, but not a leading decision
        _found("ATF 145 IV 359", 2, 1),  # found and cited by two: too few
        _found("ATF 142 IV 163", 3, 2),  # an authority of the search
        _found("ATF 141 IV 236", 5, 3),
        _found("ATF 140 I 246", 3, 4),
    ]
    reads = [
        _read(geneva, cited=["ATF 141 IV 236", "ATF 113 Ib 155"]),
        _read(vaud, cited=["ATF 113 Ib 155 consid. 3b", "ATF 135 IV 43"]),
        # An irrelevant read counts for nothing.
        _read(
            vaud, cited=["ATF 135 IV 43", "ATF 145 IV 359"], relevance="none"
        ),
    ]
    targets = authority_targets(reads, ranked, known=set())
    assert [(key, label) for key, label, _, _ in targets] == [
        # one read (2) and five found (5)
        ("atf:141:IV:236", "ATF 141 IV 236"),
        # two reads, no search found it: looked up by its citation
        ("atf:113:Ib:155", "ATF 113 Ib 155"),
        # three found each: the better ranked first
        ("atf:142:IV:163", "ATF 142 IV 163"),
        ("atf:140:I:246", "ATF 140 I 246"),
    ]
    assert targets[0][2] == ["I1"] and targets[0][3] == [
        f"query {geneva.record_key}"
    ]
    # A decision read is never read again.
    assert "atf:141:IV:236" not in [
        key
        for key, *_ in authority_targets(
            reads, ranked, known={"atf:141:IV:236"}
        )
    ]


def test_a_read_citing_a_decision_in_its_passages_counts_once() -> None:
    # A cantonal decision read whose search passages cite ATF 141 IV 236
    # made it cited by one decision found (``cited_by``); its reading
    # citing it too counted 2 more, so one decision reached the evidence
    # of three. It counts once, as a read.
    geneva = _stored("ACPR/9001/2099").hit
    read = _read(geneva, cited=["ATF 141 IV 236 consid. 3.3"])
    read.candidate.passages = [
        "Selon l'ATF 141 IV 236 consid. 3.3, le juge fixe l'indemnité."
    ]
    ranked = [_found("ATF 141 IV 236", 1, 0)]
    assert authority_targets([read], ranked, known=set()) == []
    # Another decision found citing it: one read and one found.
    ranked = [_found("ATF 141 IV 236", 2, 0)]
    assert [key for key, *_ in authority_targets([read], ranked, set())] == [
        "atf:141:IV:236"
    ]
    # A read whose passages do not cite it adds to the found ones.
    read.candidate.passages = ["Le juge fixe l'indemnité en équité."]
    ranked = [_found("ATF 141 IV 236", 1, 0)]
    assert [key for key, *_ in authority_targets([read], ranked, set())] == [
        "atf:141:IV:236"
    ]


def test_authorities_found_are_taken_without_a_lookup(
    monkeypatch: Any,
) -> None:
    geneva = _stored("ACPR/9001/2099").hit
    ranked = [_found("ATF 142 IV 163", 3, 0), _found("ATF 141 IV 236", 5, 1)]
    reads = [_read(geneva, cited=["ATF 141 IV 236"])]
    port = FakeCaseLaw([])
    added = find_cited(
        port,
        authority_targets(reads, ranked, known=set()),
        first_order=10,
        found=ranked,
        limit=1,
    )
    assert added == [ranked[1]] and added[0].chained
    assert port.calls == []
    monkeypatch.setattr(chaining, "AUTHORITY_CHAINED", 0)
    assert authority_targets(reads, ranked, known=set()) == []


def test_pipeline_reads_the_authority_the_reads_cite_without_chaining(
    monkeypatch: Any,
) -> None:
    # Chaining off: the decisions read that cite ATF 143 IV 339 still lead
    # to it, looked up once and read once.
    monkeypatch.setattr(chaining, "MAX_CHAINED", 0)
    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writing_response,
    )
    case_law = FakeCaseLaw(french_corpus(), citation_only=["ATF_143_IV_339"])
    memo: dict[str, Any] = run_research(
        QUESTION,
        ResearchPorts(
            case_law=case_law, statutes=FakeStatutes(ALL_ARTICLES), llm=llm
        ),
        ResearchOptions(),
    )
    lookups = [
        query for query, languages, _ in case_law.calls if not languages
    ]
    assert lookups.count("ATF 143 IV 339") == 1
    assert "ATF 143 IV 339" in [d["citation"] for d in memo["case_law"]]
    assert (
        sum(
            "Citation: ATF 143 IV 339" in user
            for _, _, user in llm.stage_calls("reading")
        )
        == 1
    )
