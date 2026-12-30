"""« Mettre à jour avec ma sélection »: the lawyer's reads and exclusions."""

from __future__ import annotations

from research_fixtures import (
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    StoredDecision,
)

from lr_contracts.research import CaseLawHits, SearchReport
from lr_research import ResearchOptions, ResearchPorts, run_research
from lr_research.lawyer import ExcludingCaseLaw, lawyer_first

ATF = ("atf", "ATF_143_IV_339")
OTHER = ("bundesgericht", "CH_BGer_6B_9002_2099")
TENANCY = ("bundesgericht", "CH_BGer_4A_9003_2099", "4A_9003/2099")


def _memo(
    llm: FakeLLM,
    corpus: list[StoredDecision],
    statutes: FakeStatutes,
    options: ResearchOptions,
    case_law: FakeCaseLaw | None = None,
) -> dict:
    return run_research(
        QUESTION,
        ResearchPorts(
            case_law=case_law or FakeCaseLaw(corpus),
            statutes=statutes,
            llm=llm,
        ),
        options,
    )


def _found(memo: dict) -> set[tuple[str, str]]:
    return {
        (d["source"], d["record_key"]) for d in memo["search_trace"]["found"]
    }


def test_a_decision_set_aside_is_never_found_nor_read(
    llm: FakeLLM, corpus: list[StoredDecision], statutes: FakeStatutes
) -> None:
    before = _memo(llm, corpus, statutes, ResearchOptions())
    assert OTHER in _found(before)

    memo = _memo(
        llm, corpus, statutes, ResearchOptions(lawyer_excluded=(OTHER,))
    )

    assert OTHER not in _found(memo)
    assert all(d["citation"] != "6B_9002/2099" for d in memo["case_law"])
    assert memo["search_trace"]["lawyer"]["excluded"] == 1


def test_a_chosen_decision_is_read_and_traced(
    llm: FakeLLM, corpus: list[StoredDecision], statutes: FakeStatutes
) -> None:
    memo = _memo(
        llm,
        corpus,
        statutes,
        ResearchOptions(lawyer_reads=(TENANCY,)),
        case_law=FakeCaseLaw(corpus, citation_only=["4A_9003/2099"]),
    )

    lawyer = memo["search_trace"]["lawyer"]
    assert lawyer["read"] == ["4A_9003/2099"]
    assert lawyer["not_found"] == []
    assert TENANCY[:2] in _found(memo)


def test_no_trace_without_a_lawyer_choice(
    llm: FakeLLM, corpus: list[StoredDecision], statutes: FakeStatutes
) -> None:
    memo = _memo(llm, corpus, statutes, ResearchOptions())
    assert "lawyer" not in memo["search_trace"]


def test_the_lawyer_reads_come_first_and_the_engine_fills_the_rest(
    corpus: list[StoredDecision],
) -> None:
    from lr_research.model import Candidate

    candidates = [
        Candidate(hit=d.hit, order=i) for i, d in enumerate(corpus[:4])
    ]
    picks = [
        (candidates[2].hit.source, candidates[2].hit.record_key, "x"),
        ("nowhere", "missing", "6B_1/2000"),
    ]
    reads, trace = lawyer_first(
        candidates[:2],
        list(candidates),
        picks,
        FakeCaseLaw([]),
        max_decisions=2,
    )
    assert reads == [candidates[2], candidates[0]]
    assert trace == {
        "read": [candidates[2].hit.citation],
        "not_found": ["6B_1/2000"],
    }


def test_the_excluding_port_keeps_the_search_report(
    corpus: list[StoredDecision],
) -> None:
    class Reporting(FakeCaseLaw):
        def search(self, query: str, **kwargs: object) -> CaseLawHits:  # type: ignore[override]
            hits = super().search(query, **kwargs)  # type: ignore[arg-type]
            return CaseLawHits(
                hits, SearchReport(failed_shards=1, total_shards=3)
            )

    port = ExcludingCaseLaw(Reporting(corpus), frozenset({ATF}))
    hits = port.search("ATF 143 IV 339 tort moral détention")
    assert isinstance(hits, CaseLawHits)
    assert hits.report.failed_shards == 1
    assert all((h.source, h.record_key) != ATF for h in hits)


def test_an_update_reads_again_what_the_memo_relied_on(
    llm: FakeLLM, corpus: list[StoredDecision], statutes: FakeStatutes
) -> None:
    chosen = {
        (d["source"], d["record_key"])
        for d in _memo(llm, corpus, statutes, ResearchOptions())["case_law"]
    }
    assert ATF in chosen
    memo = _memo(
        llm,
        corpus,
        statutes,
        ResearchOptions(
            known_reads=(
                (*ATF, "ATF 143 IV 339"),
                TENANCY,
                ("atf", "ATF_1_I_1", "ATF 1 I 1"),
            )
        ),
        case_law=FakeCaseLaw(corpus, citation_only=[TENANCY[1]]),
    )
    assert memo["search_trace"]["known"] == {
        "again": ["ATF 143 IV 339"],
        "added": ["4A_9003/2099"],
        "not_found": ["ATF 1 I 1"],
    }
    # Nothing chosen in this run loses its place.
    reads = {
        d["record_key"] for d in memo["search_trace"]["found"] if d["read"]
    }
    assert {key for _, key in chosen} <= reads


def test_a_known_decision_set_aside_since_is_not_read(
    llm: FakeLLM, corpus: list[StoredDecision], statutes: FakeStatutes
) -> None:
    memo = _memo(
        llm,
        corpus,
        statutes,
        ResearchOptions(
            known_reads=((*OTHER, "6B_9002/2099"),), lawyer_excluded=(OTHER,)
        ),
    )
    assert OTHER not in _found(memo)
    assert memo["search_trace"]["known"]["added"] == []
