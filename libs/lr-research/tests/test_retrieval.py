"""Tests of the retrieval aids: the forum canton and ATF twins."""

from __future__ import annotations

import dataclasses
import logging

import pytest

from research_fixtures import (
    ATF_TEXT,
    FakeCaseLaw,
    FakeLLM,
    StoredDecision,
    atf_143_iv_339,
    plan_response,
    writing_response,
)

from lr_contracts.research import CaseLawHit
from lr_research import case_law
from lr_research.case_law import (
    Search,
    build_searches,
    merge_hits,
    search_case_law,
    search_from_record,
    search_kind,
    search_record,
    select_decisions,
)
from lr_research.chaining import cited_targets, find_cited, read_keys
from lr_research.citations import (
    decision_keys,
    find_decision_citations,
    published_from,
)
from lr_research.model import Candidate, Plan, PlannedIssue, ReadDecision
from lr_research.planning import validate_plan
from lr_research.reading import (
    LEADING_READ_CHARS,
    TWIN_READ_CHARS,
    read_budget,
    read_one,
    twin_excerpts,
)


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
        "forum",
        # Each issue's first query on the leading decisions, never cut.
        "leading",
        "leading",
        "rule",
        "rule",
    ]
    assert [(s.query, s.sources) for s in searches[3:5]] == [
        ("429 CPP tort moral", ("atf",)),
        ("429 CPP perte de gain", ("atf",)),
    ]
    # Each issue's first two queries also run on the forum's courts.
    forum = [(s.language, s.query, s.issues, s.cantons) for s in searches]
    assert forum[:3] == [
        ("fr", "429 CPP tort moral", ("I1",), ("GE",)),
        ("fr", "429 CPP montant journalier", ("I1",), ("GE",)),
        ("fr", "429 CPP perte de gain", ("I2",), ("GE",)),
    ]
    # Then each language in turn, the question's first.
    assert [s.language for s in searches[5:]] == ["fr", "de"]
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
    # Each version keeps its passages: the reader reads both.
    assert twin.passages == ["atf text"]
    assert (twin.twin, twin.twin_passages) == (docket, ["docket text"])
    assert len(ranked) == 2
    # Found together by one search, they count once.
    [both] = merge_hits(searches[:1], [[docket, atf]])
    assert both.contributions == [1.0]
    assert both.key == ("atf", "ATF_143_IV_339")
    assert (both.passages, both.twin_passages) == (
        ["atf text"],
        ["docket text"],
    )
    # An ATF alone has no twin.
    [alone] = merge_hits(searches[:1], [[atf]])
    assert alone.twin is None and alone.twin_passages == []


# The judgment ATF 143 IV 339 was published from, trimmed: the facts, the
# considérant on the costs of defence (not published) and the operative part.
DOCKET_TEXT = """\
Bundesgericht
Tribunal fédéral
6B_478/2016
Arrêt du 8 juin 2017
Cour de droit pénal
Faits :
A.
Dans le cadre d'une procédure pénale ouverte à l'encontre de X.________, le \
Ministère public de la République et canton de Genève a rendu une ordonnance \
de non-entrée en matière le 5 novembre 2015 dans laquelle il refuse \
d'allouer à ce dernier une indemnité pour ses frais d'avocat et pour la \
privation de liberté subie.
C.
X.________ forme un recours en matière pénale au Tribunal fédéral contre \
l'arrêt du 17 mars 2016 et conclut, avec suite de dépens, à l'allocation en \
sa faveur d'une indemnité équitable de 500 fr. pour la privation de liberté \
subie et d'une indemnité de 2'600 fr. pour les frais d'avocat encourus pour \
la procédure cantonale.
Considérant en droit :
3.
Le recourant ne fournit aucun élément qui légitimerait de s'écarter du \
montant habituel de 200 fr. (cf. supra consid. 3.1). C'est donc un tel \
montant qui doit être alloué au recourant et l'arrêt attaqué sera réformé en \
conséquence.
4.
Le recourant se plaint d'une violation de l'art. 429 al. 1 let. a CPP. Il \
prétend au paiement de 2'600 fr. pour les « frais de défense encourus pour \
la procédure cantonale », correspondant à 600 fr. pour les frais d'avocat \
devant le ministère public et à 2'000 fr. à titre d'indemnité pour la \
procédure de recours (cf. arrêt cantonal let. A p. 2).
4.1. L'allocation d'une indemnité pour frais de défense selon l'art. 429 \
al. 1 let. a CPP n'est pas limitée aux cas de défense obligatoire visés par \
l'art. 130 CPP. Elle peut être accordée dans les cas où le recours à un \
avocat apparaît tout simplement raisonnable.
Par ces motifs, le Tribunal fédéral prononce :
3.
Le canton de Genève versera au conseil du recourant une indemnité de \
3'000 fr. à titre de dépens pour la procédure devant le Tribunal fédéral.
"""


def _twins() -> tuple[StoredDecision, StoredDecision]:
    atf = atf_143_iv_339()
    published = StoredDecision(
        dataclasses.replace(
            atf.hit,
            aliases=("6B_478/2016",),
            # A highlight of the ATF's own text.
            passages=("Le taux journalier n'est qu'un critère",),
        ),
        atf.text,
    )
    docket = StoredDecision(
        dataclasses.replace(
            atf.hit,
            source="bundesgericht",
            record_key="CH_BGer_006_6B-478-2016_2017-06-08",
            citation="6B_478/2016",
            passages=(
                # Published in the ATF too: not repeated.
                "Le taux journalier n'est qu'un critère qui permet de "
                "déterminer un ordre de grandeur pour le tort moral.",
                "correspondant à 600 fr. pour les frais d'avocat devant le "
                "ministère public et à 2'000 fr. à titre d'indemnité",
            ),
        ),
        DOCKET_TEXT,
    )
    return published, docket


READING = {
    "relevance_level": "high",
    "stance": "favourable",
    "issues": ["I1"],
    "holding": "Frais de défense indemnisés dès que l'avocat est raisonnable.",
    "relevance": "Frais de défense (I1).",
    "quote": "Elle peut être accordée dans les cas où le recours à un avocat "
    "apparaît tout simplement raisonnable.",
    "points": [
        {
            "rule": "Le taux journalier n'est qu'un ordre de grandeur.",
            "quote": "Le taux journalier n'est qu'un critère qui permet de "
            "déterminer un ordre de grandeur pour le tort moral.",
        }
    ],
    "amounts": [
        {
            "amount": 2000,
            "currency": "CHF",
            "unit": "total",
            "basis": "art. 429 al. 1 let. a CPP",
            "context": "indemnité pour la procédure de recours",
        }
    ],
}


def _read_twins(*stored: StoredDecision) -> tuple[ReadDecision, str]:
    search = Search("fr", "429 CPP frais de défense", None, ("I1",), False)
    [candidate] = merge_hits([search], [[s.hit for s in stored]])
    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=lambda s, u: READING,
        writing=writing_response,
    )
    decision = read_one(
        candidate,
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(list(stored)),
        llm=llm,
    )
    [(_, _, prompt)] = llm.calls
    return decision, prompt


def test_the_reader_reads_the_judgment_an_atf_was_published_from() -> None:
    published, docket = _twins()
    decision, prompt = _read_twins(published, docket)

    # The model reads the judgment's passages the ATF does not hold, then
    # the judgment itself, labelled with its docket.
    assert "Published from the judgment 6B_478/2016" in prompt
    assert "[6B_478/2016, 1]\ncorrespondant à 600 fr." in prompt
    assert "[6B_478/2016, 2]" not in prompt
    assert "[6B_478/2016, full text]" in prompt
    # A quote found only in the judgment is pinpointed in it, marked
    # unpublished (the ATF has no consid. 4.1), the docket in brackets: it
    # never stands where the ATF reference is expected. A quote of the ATF
    # is pinpointed in the ATF; the judgment's amounts are accepted.
    assert decision.quote_verified
    assert decision.pinpoint == "consid. 4.1 (6B_478/2016, non publié)"
    assert [p.pinpoint for p in decision.points] == ["consid. 3.1"]
    [amount] = decision.amounts
    assert (amount.amount, amount.basis) == (2000, "art. 429 al. 1 let. a CPP")
    # The verifier checks the memo against both versions, ATF first.
    assert decision.source_text == f"{ATF_TEXT}\n\n{DOCKET_TEXT}"
    assert decision.candidate.key == ("atf", "ATF_143_IV_339")

    # Without the judgment, its quote and amount cannot be checked.
    alone, prompt = _read_twins(published)
    assert "6B_478/2016, " not in prompt
    assert not alone.quote_verified and alone.amounts == []


def test_the_judgment_is_read_within_the_atfs_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    published, docket = _twins()
    search = Search("fr", "429 CPP frais de défense", None, ("I1",), False)
    [candidate] = merge_hits([search], [[published.hit, docket.hit]])
    assert read_budget(candidate) == LEADING_READ_CHARS - TWIN_READ_CHARS

    # A judgment too long for its share: the passage, then the facts (from
    # their heading) and the operative part, where the costs are.
    monkeypatch.setattr("lr_research.reading.TWIN_READ_CHARS", 700)
    excerpts = twin_excerpts(candidate, DOCKET_TEXT, ATF_TEXT)
    assert [label for label, _ in excerpts] == [
        "6B_478/2016, 1",
        "6B_478/2016, facts",
        "6B_478/2016, operative part",
    ]
    assert excerpts[1][1].startswith("Faits :\nA.")
    assert excerpts[2][1].startswith("Par ces motifs, le Tribunal fédéral")
    assert excerpts[2][1].endswith("devant le Tribunal fédéral.")
    assert sum(len(text) for _, text in excerpts) <= 700

    # Without an operative heading, the judgment's last characters.
    inline = DOCKET_TEXT.replace("Par ces motifs, le Tribunal fédéral", "Le")
    excerpts = twin_excerpts(candidate, inline, ATF_TEXT)
    assert excerpts[-1][0] == "6B_478/2016, end of the judgment"
    assert excerpts[-1][1].endswith("devant le Tribunal fédéral.")
    assert sum(len(text) for _, text in excerpts) <= 700


def test_an_atf_and_its_insurance_court_docket_are_one_decision() -> None:
    # Before 2007 the Federal Insurance Court numbered its judgments
    # "U 123/04": the ATF V published from one is its twin too.
    docket = _hit("bundesgericht", "U_123_2004", citation="U 123/04")
    atf = _hit(
        "atf", "ATF_130_V_121", citation="ATF 130 V 121", aliases=("U 123/04",)
    )
    assert "docket:U:123:2004" in decision_keys(docket) & decision_keys(atf)
    [merged] = merge_hits(
        [Search("de", "a", None, ("I1",), False)], [[docket, atf]]
    )
    assert merged.key == ("atf", "ATF_130_V_121")
    assert merged.twin == docket


@pytest.mark.parametrize(
    ("text", "keys"),
    [
        ("arrêt U 49/98 consid. 2", ["docket:U:49:1998"]),
        ("Urteil I 106/95 vom 3. Juli 1995", ["docket:I:106:1995"]),
        ("arrêt 6B_478/2016", ["docket:6B:478:2016"]),
        # Not an insurance-court docket.
        ("art. 80 LP 12/03", []),
        ("Annexe U 12/2003", []),
    ],
)
def test_insurance_court_dockets_are_citations(
    text: str, keys: list[str]
) -> None:
    assert [c.key for c in find_decision_citations(text)] == keys


def test_only_the_header_line_naming_the_judgment_gives_its_docket() -> None:
    header = (
        "Urteilskopf\n\n145 III 1\n\n1. Extrait de l'arrêt dans la cause A. "
        "contre B. (demande de révision de l'arrêt 4A_123/2018 du 1er mai "
        "2018)\n\n4F_1/2019 du 5 mars 2019\n\nRegeste\n\n6B_1/2010"
    )
    assert [c.label for c in published_from(header)] == ["4F_1/2019"]
    assert [c.label for c in published_from(ATF_TEXT)] == ["6B_478/2016"]
    # The fallback for documents imported without `dockets` reads the same
    # line: the revised judgment is not an alias of the ATF.
    atf = _hit("atf", "ATF_145_III_1", citation="ATF 145 III 1")
    keys = read_keys(_read(atf, text=header))
    assert "docket:4F:1:2019" in keys
    assert "docket:4A:123:2018" not in keys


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
    # A third of twelve slots: each forum search's first decision, scored by
    # its best hit, then each one's second.
    assert [c.hit.record_key for c in chosen if c.hit.canton == "GE"] == [
        "G0",
        "G1",
        "G3",
        "G4",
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


def test_the_traced_searches_rebuild_the_same_searches() -> None:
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
    plan = validate_plan(
        raw, query_languages=["fr", "de"], fallback_language="fr"
    )
    for sources in (None, ("atf", "echr", "ge_cj")):
        searches, _ = build_searches(
            plan,
            languages=["fr", "de"],
            sources=sources,
            include_international=True,
        )
        assert {search_kind(s) for s in searches} == {
            "forum",
            "leading",
            "rule",
            "adverse",
            "echr",
        }
        rebuilt = [
            search_from_record(
                search_record(search), sources=sources, forum_canton="GE"
            )
            for search in searches
        ]
        assert rebuilt == searches
    # A search written after the reading keeps its kind.
    after = Search(
        "fr", "perte de gain", None, ("I1",), False, "after_reading"
    )
    record = search_record(after)
    assert record["kind"] == "after_reading"
    assert search_from_record(record, sources=None, forum_canton="GE") == after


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
