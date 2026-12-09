"""Tests of the merge of one decision held by two sources."""

from __future__ import annotations

import dataclasses

from typing import Any

from lr_contracts.research import CaseLawHit
from lr_research.case_law import (
    Search,
    build_searches,
    merge_hits,
    run_searches,
)
from lr_research.duplicates import merge_duplicates
from lr_research.model import Plan, PlannedIssue


def _hit(
    source: str,
    record_key: str,
    citation: str,
    *,
    score: float = 1.0,
    decision_date: str | None = "2014-09-29",
    canton: str = "GE",
    level: str = "cantonal",
    summary: str = "",
    url: str = "",
    language: str = "",
    title: str = "",
    passages: tuple[str, ...] = (),
    truncated: bool = False,
) -> CaseLawHit:
    return CaseLawHit(
        source=source,
        record_key=record_key,
        court="",
        level=level,  # type: ignore[arg-type]
        citation=citation,
        decision_date=decision_date,
        language=language,
        title=title,
        summary=summary,
        url=url,
        score=score,
        passages=passages,
        canton=canton,
        truncated=truncated,
    )


# The export's record: a summary and descriptors (as title), no URL.
CHAMBER = _hit(
    "chambre_administrative",
    "3201468",
    "ATAS/1030/2014",
    summary="Rente d'invalidité; révision.",
    title="ASSURANCE-INVALIDITÉ;RÉVISION",
    passages=("la rente est supprimée",),
)
# entscheidsuche's record of the same ruling: a URL, a language and a title.
UPSTREAM = _hit(
    "ge_cj_014",
    "GE_CJ_014_A-1951-2013_2014-09-29",
    "ATAS/1030/2014",
    url="https://entscheidsuche.ch/docs/GE_Gerichte/GE_CJ_014_A-1951-2013_2014-09-29.pdf",
    language="fr",
    title="Révision de la rente",
    score=3.0,
    passages=("révision de la rente",),
)
OTHER = _hit("ge_cj_014", "GE_CJ_014_A-1-2014_2014-09-29", "ATAS/1/2014")


def test_lists_without_duplicates_are_unchanged() -> None:
    results = [[CHAMBER, OTHER], [OTHER]]
    assert merge_duplicates(results) is results


def test_copies_become_the_richer_record_filled_from_the_other() -> None:
    richer = _hit(
        "chambre_administrative",
        "3201468",
        "ATAS/1030/2014",
        summary="Rente d'invalidité; révision.",
        title="ASSURANCE-INVALIDITÉ;RÉVISION",
        url="https://example.invalid/ata",
        language="fr",
    )
    [[first], [second]] = merge_duplicates([[richer], [UPSTREAM]])
    assert (first.source, first.record_key) == (
        "chambre_administrative",
        "3201468",
    )
    assert (second.source, second.record_key) == (
        "chambre_administrative",
        "3201468",
    )
    # Each search keeps its own score and passages.
    assert second.score == 3.0
    assert second.passages == ("révision de la rente",)
    assert second.url == "https://example.invalid/ata"


def test_the_kept_record_takes_the_fields_it_lacks() -> None:
    [[first], [second]] = merge_duplicates([[CHAMBER], [UPSTREAM]])
    # entscheidsuche's record holds more of the compared fields: it is kept,
    # with the export's summary.
    assert (first.source, first.record_key) == (
        UPSTREAM.source,
        UPSTREAM.record_key,
    )
    assert first == dataclasses.replace(
        UPSTREAM,
        summary=CHAMBER.summary,
        score=CHAMBER.score,
        passages=CHAMBER.passages,
    )
    assert second == dataclasses.replace(UPSTREAM, summary=CHAMBER.summary)


def test_a_decision_found_twice_in_one_search_appears_once() -> None:
    [hits] = merge_duplicates([[CHAMBER, OTHER, UPSTREAM]])
    assert [(h.source, h.record_key) for h in hits] == [
        (UPSTREAM.source, UPSTREAM.record_key),
        (OTHER.source, OTHER.record_key),
    ]
    assert hits[0].score == 3.0
    assert hits[0].passages == (
        "la rente est supprimée",
        "révision de la rente",
    )


def test_a_copy_cited_by_its_case_number_is_not_merged() -> None:
    chamber = _hit(
        "chambre_administrative", "1", "ATA/9/2021", summary="s", title="t"
    )
    # The TAPI's judgment in the case of the ATA, on its day, cited by its
    # case number (no number in its header): another court's decision. A
    # hit holds no series beside its citation, so no key: never merged.
    upstream = _hit("ge_tapi", "GE_TAPI_001_A-1-2021", "A/1/2021")
    assert merge_duplicates([[chamber, upstream]]) == [[chamber, upstream]]


def test_a_copy_with_the_whole_text_is_kept() -> None:
    cut = dataclasses.replace(UPSTREAM, truncated=True)
    [[first], [second]] = merge_duplicates([[cut], [CHAMBER]])
    # entscheidsuche's record holds more fields but only part of the text:
    # the export's is kept, with the URL and language it lacks.
    assert (first.source, first.record_key) == (
        CHAMBER.source,
        CHAMBER.record_key,
    )
    assert first.truncated is False
    assert first.url == UPSTREAM.url
    assert first.language == "fr"
    assert first.summary == CHAMBER.summary
    assert second == dataclasses.replace(
        first, score=CHAMBER.score, passages=CHAMBER.passages
    )


def test_different_numbers_levels_and_cantons_stay_apart() -> None:
    hits = [
        CHAMBER,
        _hit("ge_cj_014", "a", "ATAS/1031/2014"),
        _hit("bundesgericht", "b", "ATAS/1030/2014", level="federal"),
        _hit("vd_tc", "c", "ATAS/1030/2014", canton="VD"),
        _hit("chambre_administrative", "d", "ATAS/1030/2014"),
    ]
    assert merge_duplicates([hits]) == [hits]


def test_merge_hits_ranks_the_two_copies_as_one_candidate() -> None:
    searches = [
        Search("fr", "rente révision", None, ("I1",), False),
        Search("fr", "invalidité", None, ("I1",), False),
    ]
    ranked = merge_hits(searches, [[CHAMBER, OTHER], [UPSTREAM]])
    keys = [(c.hit.source, c.hit.record_key) for c in ranked]
    assert keys.count((UPSTREAM.source, UPSTREAM.record_key)) == 1
    assert (CHAMBER.source, CHAMBER.record_key) not in keys
    [candidate] = [
        c for c in ranked if c.hit.record_key == UPSTREAM.record_key
    ]
    assert candidate.queries == ["rente révision", "invalidité"]
    assert candidate.hit.summary == CHAMBER.summary
    assert set(candidate.passages) == {
        "la rente est supprimée",
        "révision de la rente",
    }


class _BothSources:
    """A case-law port where both sources return the same decision."""

    def search(
        self, query: str, *, sources: tuple[str, ...] | None = None, **_: Any
    ) -> list[CaseLawHit]:
        return [
            hit
            for hit in (CHAMBER, UPSTREAM)
            if sources is None or hit.source in sources
        ]


def test_a_source_whose_copy_was_merged_is_not_reported_without_results() -> (
    None
):
    plan = Plan(
        language="fr",
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue(
                "I1", "q", queries={"fr": ["assurance invalidité rente"]}
            )
        ],
        procedure=[],
        evidence=[],
    )
    sources = ("chambre_administrative", "ge_cj_014")
    searches, dropped = build_searches(
        plan, languages=["fr"], sources=sources, include_international=False
    )
    result = run_searches(
        plan,
        searches,
        _BothSources(),  # type: ignore[arg-type]
        dropped=dropped,
        sources=sources,
        max_decisions=5,
        per_level_min=1,
        max_workers=1,
        on_step=lambda done, total: None,
    )
    # One candidate for the decision, under the kept copy's source.
    assert {c.hit.source for c in result.ranked} == {"ge_cj_014"}
    assert result.sources_without_results == []
