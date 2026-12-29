"""Reading the forum's practice on a daily rate (lr_research.forum_rates)
and the candidates the search trace places (lr_research.memo)."""

from __future__ import annotations

import dataclasses

from typing import Any

import pytest

from research_fixtures import (
    ALL_ARTICLES,
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    french_corpus,
    plan_response,
    reading_response,
    writing_response,
)
from test_after_reading import _case, _llm, _read, _research
from test_memo_v2 import G1_QUESTION

from lr_contracts.research import CaseLawHit
from lr_research import (
    ResearchOptions,
    ResearchPorts,
    forum_rates,
    run_research,
)
from lr_research.case_law import CaseLawResult
from lr_research.forum_rates import (
    forum_rate_missing,
    forum_rate_record,
    forum_rate_round,
)
from lr_research.memo import TRACE_FOUND, candidate_records, found_records
from lr_research.model import Amount, Candidate, Point, ReadDecision

C_LINE = "art. 429 al. 1 let. c CPP"
FRENCH_QUERIES = [
    "429 CPP tort moral détention injustifiée montant généralement admis "
    "Chambre",
    "429 CPP réparation tort moral jours de détention indemnité journalière",
]


def _amount(
    amount: float,
    unit: str = "per_day",
    *,
    days: float | None = None,
    kind: str = "awarded",
    basis: str = C_LINE,
    context: str = "Tort moral pour la détention injustifiée.",
) -> Amount:
    return Amount(amount, "CHF", unit, context, days, basis, kind)


def _rated(
    candidate: Candidate, *amounts: Amount, quote: str = ""
) -> ReadDecision:
    read = _read(candidate, issues=("I1",))
    return dataclasses.replace(
        read,
        amounts=list(amounts),
        points=[Point("", quote, "")] if quote else [],
    )


def _federal_short() -> ReadDecision:
    # The CHF 200 a day for a short detention (6B_909/2015).
    return _rated(
        _case("6B_909/2015"),
        _amount(200, days=9),
    )


def _geneva(citation: str, **kwargs: Any) -> Candidate:
    return _case(
        citation.replace("/", "_"),
        source="ge_cjp",
        citation=citation,
        level="cantonal",
        **kwargs,
    )


# Whether the round runs --------------------------------------------------


def test_the_round_runs_when_no_forum_decision_gives_the_reduced_rate() -> (
    None
):
    assert forum_rate_missing([_federal_short()], "GE", G1_QUESTION) == ""


def test_a_forum_base_rate_for_a_comparable_duration_covers_it() -> None:
    # AARP/605/2013 as read in run 68: CHF 35 a day for 182 days (the
    # claimant lives abroad), from the chamber's CHF 100.
    reduced = _rated(
        _geneva("AARP/605/2013"),
        _amount(
            35,
            days=182,
            context="Taux réduit en fonction du niveau de vie au domicile "
            "tunisien.",
        ),
        _amount(
            100,
            kind="other",
            context="Taux journalier généralement admis par la Chambre.",
        ),
    )
    reads = [_federal_short(), reduced]
    assert forum_rate_missing(reads, "GE", G1_QUESTION) == "covered"


@pytest.mark.parametrize(
    ("days", "reason"),
    [(140, "covered"), (20, ""), (600, "")],
)
def test_a_forum_award_counts_for_a_comparable_duration_only(
    days: float, reason: str
) -> None:
    reads = [
        _federal_short(),
        _rated(_geneva("ACPR/1/2020"), _amount(100, days=days)),
    ]
    assert forum_rate_missing(reads, "GE", G1_QUESTION) == reason


def test_another_cantons_award_does_not_cover_the_forum() -> None:
    vaud = _case("VD_1", source="vd_tc", citation="TC VD 1", level="cantonal")
    vaud = dataclasses.replace(
        vaud, hit=dataclasses.replace(vaud.hit, canton="VD")
    )
    reads = [_federal_short(), _rated(vaud, _amount(100, days=140))]
    assert forum_rate_missing(reads, "GE", G1_QUESTION) == ""


def test_the_round_needs_a_forum_a_daily_rate_and_a_duration() -> None:
    assert forum_rate_missing([_federal_short()], "", G1_QUESTION) == (
        "no_forum"
    )
    wages = _rated(
        _case("4A_1/2020"),
        _amount(5600, "per_month", basis="art. 337c al. 3 CO"),
    )
    assert forum_rate_missing([wages], "GE", G1_QUESTION) == "no_rate"
    assert (
        forum_rate_missing(
            [_federal_short()],
            "GE",
            "Quelle indemnité après un acquittement ?",
        )
        == "no_duration"
    )


# The round ---------------------------------------------------------------


class _Port:
    def __init__(self, hits: list[CaseLawHit]) -> None:
        self.hits = hits
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def search(self, query: str, **kwargs: Any) -> list[CaseLawHit]:
        self.calls.append((query, kwargs))
        return list(self.hits)

    def fetch_text(self, source: str, record_key: str) -> str:
        return ""


def _round(
    port: _Port,
    reads: list[ReadDecision],
    ranked: list[Candidate] = (),  # type: ignore[assignment]
    **kwargs: Any,
) -> Any:
    case_law = CaseLawResult(
        selected=[],
        ranked=list(ranked),
        searches=[],
        sources_searched=[],
        sources_without_results=[],
    )
    arguments: dict[str, Any] = {
        "question": G1_QUESTION,
        "forum": "GE",
        "reads": reads,
        "case_law": case_law,
        "languages": ("fr", "de", "it"),
        "sources": None,
        "elapsed_s": 300.0,
        "time_limit_s": 1800.0,
        "max_workers": 2,
        "on_step": lambda done, total: None,
    }
    arguments.update(kwargs)
    return forum_rate_round(port, **arguments)


def test_the_round_searches_the_forum_in_its_language_and_reads_two() -> None:
    first = _geneva("AARP/605/2013").hit
    second = _geneva("ACPR/434/2014").hit
    read = _geneva("AARP/328/2015")
    third = _geneva("ACPR/9/2019").hit
    port = _Port([read.hit, first, second, third])
    found = _round(port, [_federal_short(), _rated(read)])
    assert [query for query, _ in port.calls] == FRENCH_QUERIES
    arguments = port.calls[0][1]
    assert arguments["cantons"] == ("GE",)
    assert arguments["require_most_terms"] is True
    assert found.outcome == "ran"
    assert [c.hit.citation for c in found.selected] == [
        "AARP/605/2013",
        "ACPR/434/2014",
    ]
    assert forum_rate_record(found) == {
        "outcome": "ran",
        "queries": FRENCH_QUERIES,
        "read": ["AARP/605/2013", "ACPR/434/2014"],
    }
    assert {search.kind for search in found.searches} == {"after_reading"}


def test_the_stage_s_forum_decisions_writing_a_rate_fill_the_round() -> None:
    stated = _geneva("ACPR/434/2014")
    stated.forum_score = 0.5
    stated.passages = ["la fixation d'un montant de CHF 30.- par jour"]
    silent = _geneva("ACPR/1/2019")
    silent.forum_score = 0.9
    silent.passages = ["Le recours est rejeté."]
    found = _round(_Port([]), [_federal_short()], [silent, stated])
    assert found.outcome == "ran"
    assert [c.hit.citation for c in found.selected] == ["ACPR/434/2014"]


def test_nothing_to_read_ends_the_round() -> None:
    found = _round(_Port([_case("6B_2/2020").hit]), [_federal_short()])
    assert found.outcome == "nothing_found"
    assert found.selected == []


def test_the_round_is_skipped_late_or_when_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    port = _Port([_geneva("AARP/605/2013").hit])
    late = _round(port, [_federal_short()], elapsed_s=1000.0)
    assert late.outcome == "time"
    monkeypatch.setattr(forum_rates, "FORUM_RATE_READS", 0)
    assert _round(port, [_federal_short()]).outcome == "off"
    assert port.calls == []


def test_the_pipeline_records_the_round() -> None:
    # The fixture question states no daily rate on art. 429 CPP: the round
    # does not run, and the trace says why.
    memo, _ = _research(_llm({}), french_corpus())
    assert memo["search_trace"]["forum_rates"]["outcome"] in {
        "no_rate",
        "no_forum",
        "no_duration",
    }


# The candidates of the trace ----------------------------------------------


def test_candidate_records_place_the_decisions_found() -> None:
    federal = _case("6B_1/2020")
    forum_low = _geneva("AARP/605/2013")
    forum_low.forum_score = 0.9
    forum_high = _geneva("ACPR/434/2014")
    forum_high.forum_score = 0.4
    result = CaseLawResult(
        selected=[federal],
        ranked=[federal, forum_high, forum_low],
        searches=[],
        sources_searched=[],
        sources_without_results=[],
    )
    records = candidate_records(result, "GE")
    assert [
        (r["citation"], r["rank"], r["read"]) for r in records["ranked"]
    ] == [
        ("6B_1/2020", 1, True),
        ("ACPR/434/2014", 2, False),
        ("AARP/605/2013", 3, False),
    ]
    assert [
        (r["citation"], r["rank"], r["forum_rank"]) for r in records["forum"]
    ] == [("AARP/605/2013", 3, 1), ("ACPR/434/2014", 2, 2)]
    assert candidate_records(result, "")["forum"] == []


def test_the_pipeline_searches_the_forum_when_its_rate_is_not_read() -> None:
    # The fixture reads a CHF 200 daily rate on art. 429 CPP, for a question
    # stating a duration in Geneva, and no Geneva decision giving a lower
    # base rate: the round searches the forum, whose only decision found,
    # ACPR/9001/2099, is read already.
    plan = plan_response()
    plan["forum_canton"] = "GE"
    llm = FakeLLM(
        planning=lambda s, u: plan,
        reading=reading_response,
        writing=writing_response,
    )
    memo = run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(french_corpus()),
            statutes=FakeStatutes(ALL_ARTICLES),
            llm=llm,
        ),
        ResearchOptions(),
    )
    trace = memo["search_trace"]
    assert trace["forum_rates"] == {
        "outcome": "nothing_found",
        "queries": FRENCH_QUERIES,
        "read": [],
    }
    assert trace["queries"][-1]["kind"] == "after_reading"
    assert "ACPR/9001/2099" in [d["citation"] for d in memo["case_law"]]


# The forum's comparable awards ----------------------------------------------

# Trimmed from the Geneva chambers' texts (AARP/605/2013, AARP/328/2015,
# ACPR/604/2022).
AWARD_182_DAYS = (
    "X______ a subi 182 jours de détention avant jugement. Le Tribunal "
    "correctionnel l'a indemnisé pour la détention avant jugement à hauteur "
    "de CHF 100.- par jour de détention, soit un montant total de "
    "CHF 18'200.-."
)
AWARD_95_DAYS = (
    "L'intimée a été détenue provisoirement durant 95 jours, ce qui lui "
    "ouvre le droit à l'octroi d'une indemnité pour détention injustifiée. "
    "L'indemnité journalière de base doit être fixée à CHF 200.- selon la "
    "jurisprudence fédérale. En principe, un montant de CHF 200.- par jour "
    "en cas de détention injustifiée de courte durée constitue une "
    "indemnité appropriée."
)
AWARD_23_DAYS = (
    "CHF 5'400.-, plus intérêts à 5% l'an, pour les 23 jours de détention "
    "subis du 15 octobre au 7 novembre 2021 à raison de CHF 200.- par jour."
)


@pytest.mark.parametrize(
    ("text", "comparable"),
    [
        (AWARD_182_DAYS, True),
        (AWARD_95_DAYS, True),
        (AWARD_23_DAYS, False),
        # A duration of the right length but no rate per day.
        ("Il a subi 120 jours de détention. Le recours est rejeté.", False),
        # A rate per day and a comparable duration that is no detention.
        (
            "Le délai de 120 jours est échu. CHF 200.- par jour de "
            "détention injustifiée constitue la règle.",
            False,
        ),
    ],
)
def test_a_comparable_award_writes_a_rate_and_a_comparable_detention(
    text: str, comparable: bool
) -> None:
    assert forum_rates.comparable_award(text, 137.0) is comparable


class _TextPort(_Port):
    def __init__(
        self,
        hits: list[CaseLawHit],
        texts: dict[str, str],
        missing: tuple[str, ...] = (),
    ) -> None:
        super().__init__(hits)
        self.texts = texts
        self.missing = missing
        self.fetched: list[str] = []

    def fetch_text(self, source: str, record_key: str) -> str:
        self.fetched.append(record_key)
        if record_key in self.missing:
            raise KeyError(record_key)
        return self.texts.get(record_key, "Le recours est rejeté.")


def _covered() -> list[ReadDecision]:
    # The forum's base rate for the duration is read already.
    return [
        _federal_short(),
        _rated(_geneva("ACPR/1/2020"), _amount(100, days=140)),
    ]


def test_the_round_reads_the_forum_s_comparable_awards_when_covered() -> None:
    short = _geneva("ACPR/604/2022").hit
    first = _geneva("AARP/605/2013").hit
    silent = _geneva("ACPR/9/2019").hit
    second = _geneva("AARP/328/2015").hit
    port = _TextPort(
        [short, first, silent, second],
        {
            "ACPR_604_2022": AWARD_23_DAYS,
            "AARP_605_2013": AWARD_182_DAYS,
            "AARP_328_2015": AWARD_95_DAYS,
        },
    )
    reads = _covered()
    assert forum_rate_missing(reads, "GE", G1_QUESTION) == "covered"
    found = _round(port, reads)
    assert found.outcome == "ran"
    assert [c.hit.citation for c in found.selected] == [
        "AARP/605/2013",
        "AARP/328/2015",
    ]


def test_comparable_awards_read_already_count_among_the_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(forum_rates, "COMPARABLE_AWARDS", 2)
    first = _geneva("AARP/605/2013")
    second = _geneva("AARP/328/2015").hit
    third = _geneva("AARP/1/2016").hit
    texts = {
        "AARP_328_2015": AWARD_95_DAYS,
        "AARP_1_2016": AWARD_95_DAYS,
    }
    port = _TextPort([first.hit, second, third], texts)
    read = dataclasses.replace(
        _rated(first, _amount(100, days=182)), source_text=AWARD_182_DAYS
    )
    found = _round(port, [*_covered(), read])
    assert [c.hit.citation for c in found.selected] == ["AARP/328/2015"]
    # The text read is not fetched again; the third is not needed.
    assert port.fetched == ["AARP_328_2015"]


def test_every_comparable_award_read_leaves_the_round_covered() -> None:
    first = _geneva("AARP/605/2013")
    port = _TextPort([first.hit], {})
    read = dataclasses.replace(
        _rated(first, _amount(100, days=182)), source_text=AWARD_182_DAYS
    )
    found = _round(port, [*_covered(), read])
    assert found.outcome == "covered"
    assert found.selected == []
    assert len(port.calls) == 2


def test_a_text_that_cannot_be_fetched_is_skipped() -> None:
    lost = _geneva("AARP/1/2014").hit
    award = _geneva("AARP/605/2013").hit
    port = _TextPort(
        [lost, award],
        {"AARP_605_2013": AWARD_182_DAYS},
        missing=("AARP_1_2014",),
    )
    found = _round(port, _covered())
    assert [c.hit.citation for c in found.selected] == ["AARP/605/2013"]


def test_the_comparable_awards_are_capped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(forum_rates, "COMPARABLE_CHECKS", 1)
    silent = _geneva("ACPR/9/2019").hit
    award = _geneva("AARP/605/2013").hit
    port = _TextPort([silent, award], {"AARP_605_2013": AWARD_182_DAYS})
    found = _round(port, _covered())
    # One text fetched, not an award: nothing comparable to read.
    assert port.fetched == ["ACPR_9_2019"]
    assert found.outcome == "covered"


def test_found_records_list_every_decision_found() -> None:
    federal = _case("6B_1/2020")
    federal.issues = ["I1", "I2", "I1"]
    forum = _geneva("AARP/605/2013")
    result = CaseLawResult(
        selected=[federal],
        ranked=[federal, forum],
        searches=[],
        sources_searched=[],
        sources_without_results=[],
    )
    records = found_records(result)
    assert [(r["citation"], r["rank"], r["read"]) for r in records] == [
        ("6B_1/2020", 1, True),
        ("AARP/605/2013", 2, False),
    ]
    assert records[0]["issues"] == ["I1", "I2"]
    assert records[1]["source"] == forum.hit.source
    assert set(records[0]) == {
        "citation",
        "source",
        "record_key",
        "court",
        "level",
        "canton",
        "decision_date",
        "language",
        "title",
        "rank",
        "issues",
        "read",
    }


def test_found_records_stop_at_the_cap() -> None:
    many = [_case(f"6B_{n}/2020") for n in range(TRACE_FOUND + 5)]
    result = CaseLawResult(
        selected=[],
        ranked=many,
        searches=[],
        sources_searched=[],
        sources_without_results=[],
    )
    assert len(found_records(result)) == TRACE_FOUND


# Any basis, not only the detention's ------------------------------------------


RENT = "art. 259d CO"


def test_the_line_is_the_detention_s_or_the_reads_most_frequent_basis() -> (
    None
):
    reads = [
        _rated(_case("4A_1/2020"), _amount(40, basis=RENT)),
        _rated(_case("4A_2/2020"), _amount(35, basis="art. 259d CO")),
        _rated(
            _case("4A_3/2020"),
            _amount(900, "total", days=30, basis="art. 49 CO"),
        ),
    ]
    assert forum_rates.line_basis(reads) == RENT
    # A detention's award decides: its measured queries apply.
    assert forum_rates.line_basis([*reads, _federal_short()]) == C_LINE
    # Claims and sums without a duration set no line.
    claimed = _rated(
        _case("4A_4/2020"), _amount(50, kind="claimed", basis=RENT)
    )
    lump = _rated(_case("4A_5/2020"), _amount(5000, "total", basis=RENT))
    assert forum_rates.line_basis([claimed, lump]) == ""


def test_another_basis_is_searched_on_its_article_in_each_language() -> None:
    assert forum_rates.rate_queries(RENT, [], "fr") == (
        "259d CO montant par jour indemnité journalière",
    )
    assert forum_rates.rate_queries(RENT, [], "de") == (
        "259d OR Betrag pro Tag Tagessatz",
    )
    assert forum_rates.rate_queries(RENT, [], "en") == ()
    # The detention keeps its measured queries.
    assert (
        list(forum_rates.rate_queries(C_LINE, [_federal_short()], "fr"))
        == FRENCH_QUERIES
    )


def test_a_comparable_award_on_another_basis_needs_no_detention() -> None:
    text = (
        "Le loyer est réduit de CHF 40 par jour. Les défauts ont duré 120 "
        "jours."
    )
    assert not forum_rates.comparable_award(text, 137.0)
    assert forum_rates.comparable_award(text, 137.0, detention=False)
    assert not forum_rates.comparable_award(text, 20.0, detention=False)


def test_an_age_is_no_duration_of_the_detention() -> None:
    assert forum_rates._question_days("Cliente de 30 ans, 10 jours.") == [10]
    assert forum_rates._question_days("Détenue un an.") == [365, 366]
