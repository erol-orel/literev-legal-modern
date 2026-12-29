"""Regression tests for the independent review of the research engine.

Each test reproduces one probe of the review (fabricated citations that
passed, permissive number grounding, mosaic quotes, ...) and pins the fixed
behaviour.
"""

from __future__ import annotations

import dataclasses
import time

from typing import Any

import pytest

from research_fixtures import (
    ALL_ARTICLES,
    ART_429,
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    french_corpus,
    id_for,
    plan_response,
    reading_response,
    writing_response,
)

from lr_contracts.research import CaseLawHit
from lr_research import (
    ResearchError,
    ResearchOptions,
    ResearchPorts,
    run_research,
)
from lr_research import statutes as statutes_module
from lr_research.case_law import (
    MAX_SEARCHES,
    Search,
    build_searches,
    merge_hits,
    select_decisions,
)
from lr_research.model import (
    Amount,
    Candidate,
    Plan,
    PlannedBasis,
    PlannedIssue,
    Point,
    ReadDecision,
    StatuteEntry,
)
from lr_research.planning import PLANNING_MAX_TOKENS, validate_plan
from lr_research.prompts import fit_writing_messages
from lr_research.quantum import build_comparables
from lr_research.search_budget import MAX_ECHR_SEARCHES
from lr_research.text import (
    _normalized_source,
    day_values,
    durations_in_days,
    match_quote,
)
from lr_research.verifying import (
    DecisionSource,
    Grounds,
    SourceIndex,
    StatuteSource,
    VerificationInput,
    money_grounds,
    question_numbers,
    verify_memo,
)

ALL_STATUTES = list(ALL_ARTICLES)


def _run(
    *,
    writer: Any = None,
    reader: Any = None,
    planner: Any = None,
    corpus: Any = None,
    options: ResearchOptions = ResearchOptions(),
) -> tuple[dict[str, Any], FakeLLM]:
    llm = FakeLLM(
        planning=planner or (lambda s, u: plan_response()),
        reading=reader or reading_response,
        writing=writer or writing_response,
    )
    memo = run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(
                french_corpus() if corpus is None else corpus
            ),
            statutes=FakeStatutes(ALL_STATUTES),
            llm=llm,
        ),
        options,
    )
    return memo, llm


def _warnings(memo: dict[str, Any]) -> str:
    return "\n".join(memo["verification"]["warnings"])


# B1 / B2 — fabricated citations -------------------------------------------------


def test_fabricated_prose_citations_and_marker_forms_do_not_survive() -> None:
    def writer(system: str, user: str) -> dict[str, Any]:
        atf = id_for(user, "ATF 143 IV 339")
        reply = writing_response(system, user)
        reply["short_answer"] = (
            f"Selon l'ATF 999 IV 1 consid. 7.4 [{atf}], la cliente a droit à "
            f"500 fr. par jour. L'art. 999 al. 3 CPP [L1] prévoit un délai de "
            f"30 jours. Voir aussi les arrêts [S1-S3] et [S9\N{EN DASH}S12] "
            f"ainsi que [S1, consid. 3.2] et [S77 consid. 2] et (S88) et "
            f"[S1234]."
        )
        reply["issues"][0]["conclusion"] = (
            "La jurisprudence [S55] confirme 900 fr. par jour."
        )
        reply["procedure"][0]["details"] = (
            "Le recours doit être déposé dans les 20 jours dès la "
            "notification au Tribunal fédéral selon la jurisprudence "
            "constante."
        )
        reply["risks"] = [
            "Le Tribunal fédéral a jugé dans l'ATF 140 IV 74 que la "
            "prostitution exclut toute indemnité."
        ]
        return reply

    memo, _ = _run(writer=writer)
    # The 135 days at CHF 200 of a short detention are given before the
    # reduction ATF 143 IV 339 makes for several months.
    assert memo["short_answer"] == (
        "Voir aussi les arrêts [S1] [S2] [S3] ainsi que [S1] (consid. 3.2)."
        "\n\nCHF 27'000 avant réduction : lorsque la durée atteint plusieurs "
        "mois, la jurisprudence lue réduit en règle générale le taux de CHF "
        "200 par jour [S1]."
    )
    assert memo["issues"][0]["conclusion"] == ""
    assert memo["risks"] == []
    warnings = _warnings(memo)
    for fragment in (
        "« ATF 999 IV 1 »",
        "« art. 999 al. 3 CPP »",
        "« ATF 140 IV 74 »",
        "[S9]",
        "[S12]",
        "[S77]",
        "[S88]",
        "[S1234]",
        "[S55]",
        "ne renvoyait qu'à des sources inexistantes",
        "20 jours",
    ):
        assert fragment in warnings
    # The search trace records the plan, whose « art. 999 CPP » the
    # statute index lacks: not the writer's text.
    memo_text = str(
        {
            k: v
            for k, v in memo.items()
            if k not in {"verification", "search_trace"}
        }
    )
    for invented in ("ATF 999", "art. 999", "ATF 140 IV 74", "S77", "S1234"):
        assert invented not in memo_text


def test_parent_context_is_never_a_source() -> None:
    parent = (
        "Previous answer (summary): Les tribunaux allouent CHF 750 par jour "
        "selon ATF 140 IV 74 consid. 9.9 [S1]."
    )

    def writer(system: str, user: str) -> dict[str, Any]:
        atf = id_for(user, "ATF 143 IV 339")
        assert "[S1]" not in user.split("EARLIER RESEARCH", 1)[1][:400]
        reply = writing_response(system, user)
        reply["short_answer"] = (
            f"Le taux est de CHF 750 par jour [{atf}], comme jugé dans l'ATF "
            f"140 IV 74 consid. 9.9 [{atf}]."
        )
        return reply

    memo, _ = _run(
        writer=writer, options=ResearchOptions(parent_context=parent)
    )
    warnings = _warnings(memo)
    assert "« CHF 750 »" in warnings
    assert "ATF 140 IV 74" not in memo["short_answer"]


# M3 — figures ----------------------------------------------------------------------

REAL = """Arrêt du 14 mars 2023 6B_1234/2022 Cour de droit pénal
Faits : A. Par jugement du 12 octobre 2021, le Tribunal de police a acquitté A.
et lui a alloué 7'500 fr. à titre de réparation du tort moral pour 50 jours de
détention.
Considérant en droit : 1. Le recours est dirigé contre une décision finale (art.
90 LTF). 2. Invoquant les art. 9 Cst., 429 et 431 CPP, le recourant se plaint.
2.1 Selon la jurisprudence (ATF 146 IV 231 consid. 2.3.1; 143 IV 339 consid.
3.1; 142 IV 245 consid. 4.1; 140 I 246 consid. 2.4.2), le montant est fixé.
3. Les frais judiciaires, arrêtés à 3'000 fr., sont mis à la charge du
recourant (art. 66 al. 1 LTF). Lausanne, le 14 mars 2023."""


def _figure_memo(lines: list[str]) -> dict[str, Any]:
    return {
        "title": "",
        "short_answer": "\n".join(lines),
        "facts": {"summary": "", "assumptions": [], "missing_facts": []},
        "issues": [],
        "amounts": {"summary": "", "items": []},
        "arguments": {"for": [], "against": []},
        "procedure": [],
        "court_preparation": {
            "checklist": [],
            "evidence": [],
            "client_questions": [],
            "pleading_outline": [],
        },
        "risks": [],
        "follow_up_questions": [],
        "case_law": [
            {
                "id": "S1",
                "holding": "",
                "relevance": "",
                "quote": "",
                "quote_verified": False,
            }
        ],
    }


def _verify_figures(memo: dict[str, Any]) -> list[str]:
    statute_texts = [article.text for article in ALL_STATUTES]
    days = durations_in_days(QUESTION)
    for text in statute_texts:
        days |= day_values(text)
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            index=SourceIndex(
                [
                    DecisionSource(
                        "S1",
                        frozenset({"docket:6B:1234:2022"}),
                        REAL,
                        "",
                        "federal",
                        frozenset(day_values(REAL)),
                    )
                ],
                [
                    StatuteSource(f"L{n}", article)
                    for n, article in enumerate(ALL_STATUTES, start=1)
                ],
            ),
            issue_status={},
            grounds=Grounds(
                money=frozenset(
                    money_grounds([REAL, *statute_texts])
                    | question_numbers(QUESTION)
                ),
                days=frozenset(days),
                question=frozenset(question_numbers(QUESTION)),
            ),
            warnings=[],
        ),
    )
    return memo["verification"]["warnings"]


def test_page_numbers_years_and_citations_do_not_ground_amounts() -> None:
    invented = [100, 120, 150, 200, 231, 245, 246, 349, 500, 2021, 2023]
    warnings = _verify_figures(
        _figure_memo(
            [
                f"Les tribunaux allouent CHF {v} par jour [S1]."
                for v in invented
            ]
            + [
                "La Cour a alloué 7'500 fr. [S1].",
                "Les frais s'élèvent à CHF 3'000 [S1].",
            ]
        )
    )
    flagged = " ".join(warnings)
    for value in invented:
        assert f"« CHF {value} »" in flagged
    assert "7'500" not in flagged
    assert "3'000" not in flagged


def test_day_counts_need_the_question_a_statute_or_a_cited_decision() -> None:
    warnings = _verify_figures(
        _figure_memo(
            [
                "La détention a duré 135 jours.",
                "La détention comparable a duré 50 jours [S1].",
                "Une détention de 60 jours serait différente.",
                "Une détention de 365 jours serait différente.",
                "La détention comparable a duré 75 jours [S1].",
            ]
        )
    )
    flagged = " ".join(warnings)
    assert "135 jours" not in flagged
    assert "50 jours" not in flagged
    for invented in ("60 jours", "365 jours", "75 jours"):
        assert f"« {invented} »" in flagged


def test_time_limits_without_a_statute_get_no_calendar_exemption() -> None:
    warnings = _verify_figures(
        _figure_memo(
            [
                "Le délai de recours est de 30 jours.",
                "Le délai de recours est de 10 jours [L4].",
                "Le délai de recours est de 30 jours [L4].",
            ]
        )
    )
    flagged = " ".join(warnings)
    assert (
        "Délai sans base légale citée (« Le délai de recours est de 30 jours. »)"
        in flagged
    )
    assert "de 10 jours [L4]" not in flagged
    assert "Délai à vérifier" in flagged and "L4" in flagged


# M1 / M2 — quotations ----------------------------------------------------------------

SOURCE = (
    "2.1 Dans l'ATF 140 IV 74, le Tribunal fédéral a admis le recours et "
    "alloué une indemnité. 2.2 En l'espèce, la situation est différente. 3. Le "
    "recours est rejeté. La recourante n'a pas droit à une indemnité pour "
    "perte de gain."
)


@pytest.mark.parametrize(
    "quote",
    [
        "Le recours est […] admis",
        "Le recours est rejeté […] le Tribunal fédéral a admis le recours",
        "La recourante […] a […] droit à une indemnité",
        "recours",
    ],
)
def test_mosaic_quotes_are_rejected(quote: str) -> None:
    assert match_quote(quote, SOURCE).score == 0.0 or (
        match_quote(quote, SOURCE).score < 90.0
    )


def test_a_quote_with_the_negation_dropped_is_not_kept() -> None:
    def reader(system: str, user: str) -> dict[str, Any]:
        reply = dict(reading_response(system, user))
        if "Citation: ACPR/9001/2099" in user:
            reply["quote"] = (
                "La recourante a produit des pièces établissant les revenus "
                "tirés de son activité de prostitution"
            )
        return reply

    memo, _ = _run(reader=reader)
    geneva = next(
        d for d in memo["case_law"] if d["citation"] == "ACPR/9001/2099"
    )
    assert geneva["quote"] == ""


def test_summary_is_never_evidence_for_a_quote() -> None:
    corpus = french_corpus()
    corpus[0] = dataclasses.replace(
        corpus[0],
        hit=dataclasses.replace(
            corpus[0].hit,
            summary="Le Tribunal fédéral accorde toujours mille francs par "
            "jour de détention injustifiée.",
        ),
    )

    def reader(system: str, user: str) -> dict[str, Any]:
        reply = dict(reading_response(system, user))
        if "Citation: ATF 143 IV 339" in user:
            reply["quote"] = (
                "Le Tribunal fédéral accorde toujours mille francs par jour de "
                "détention injustifiée."
            )
        return reply

    memo, _ = _run(reader=reader, corpus=corpus)
    atf = next(
        d for d in memo["case_law"] if d["citation"] == "ATF 143 IV 339"
    )
    assert atf["quote"] == ""


def test_memo_quotations_in_any_style_are_removed_when_unfound() -> None:
    def writer(system: str, user: str) -> dict[str, Any]:
        atf = id_for(user, "ATF 143 IV 339")
        reply = writing_response(system, user)
        reply["issues"][0]["analysis"] = (
            f"Das Bundesgericht hält fest: „Personen in Untersuchungshaft "
            f"erhalten stets tausend Franken pro Tag ohne weitere Prüfung“ "
            f'[{atf}]. The court held: "detained persons always receive one '
            f'thousand francs per day without further review" [{atf}]. Le TF '
            f"a dit « toujours mille francs par jour » [{atf}]."
        )
        return reply

    memo, _ = _run(writer=writer)
    assert memo["issues"][0]["analysis"].startswith("Aucune") or (
        memo["issues"][0]["analysis"] == ""
    )
    assert _warnings(memo).count("le passage cité") == 3


# M4 — pinpoints ------------------------------------------------------------------------


def test_pinpoint_must_be_a_heading_not_a_cited_considerant() -> None:
    def reader(system: str, user: str) -> dict[str, Any]:
        reply = dict(reading_response(system, user))
        if "Citation: 6B_9001/2099" in user:
            reply["pinpoint"] = "consid. 4.1"
        return reply

    corpus = french_corpus()
    corpus[1] = dataclasses.replace(
        corpus[1],
        text=corpus[1].text
        + "\nVoir aussi ATF 143 IV 339 consid. 4.1 et l'arrêt 6B_1/2019 "
        "consid. 4.1.",
    )
    memo, _ = _run(reader=reader, corpus=corpus)
    fault = next(
        d for d in memo["case_law"] if d["citation"] == "6B_9001/2099"
    )
    # The model's pinpoint is ignored: the engine takes the considérant under
    # which the verified quote stands, never a number cited in the text.
    assert fault["pinpoint"] == "consid. 2.3"


# M8 / M9 / M10 / M11 -------------------------------------------------------------------


def test_no_decision_memo_loses_case_law_from_memory() -> None:
    def writer(system: str, user: str) -> dict[str, Any]:
        return {
            "short_answer": "Selon l'ATF 143 IV 339 consid. 3.1, les "
            "tribunaux allouent 200 fr. par jour de détention injustifiée.",
            "issues": [
                {
                    "id": "I1",
                    "analysis": "Le Tribunal fédéral alloue 200 fr. par jour "
                    "(ATF 143 IV 339 consid. 3.1) [L1].",
                    "citations": ["L1"],
                    "confidence": "high",
                }
            ],
            "amounts": {
                "summary": "",
                "items": [
                    {"label": "Tort moral", "value": "CHF 200 par jour"}
                ],
            },
        }

    memo, _ = _run(writer=writer, corpus=[])
    assert "ATF 143 IV 339" not in str(memo["short_answer"])
    assert memo["issues"][0]["analysis"] == (
        "Aucune décision pertinente n'a été trouvée dans les sources "
        "consultées pour cette question."
    )
    assert memo["issues"][0]["confidence"] == "low"
    assert "« CHF 200 »" in _warnings(memo)


def test_issue_with_unread_decisions_is_not_called_empty() -> None:
    def writer(system: str, user: str) -> dict[str, Any]:
        assert (
            "Des décisions portant sur cette question ont été trouvées" in user
        )
        return writing_response(system, user)

    memo, _ = _run(
        writer=lambda s, u: {"short_answer": "Réponse [L1].", "issues": []},
        options=ResearchOptions(max_decisions=1, per_level_min=0),
    )
    statements = [issue["analysis"] for issue in memo["issues"]]
    assert any(
        text.startswith("Des décisions portant sur cette question")
        for text in statements
    )


def test_selection_covers_every_issue_first() -> None:
    ranked: list[Candidate] = []
    for position, level in enumerate(
        ["federal"] * 4 + ["cantonal"] * 4 + ["international"] * 4
    ):
        hit = CaseLawHit(
            source=level,
            record_key=str(position),
            court="",
            level=level,  # type: ignore[arg-type]
            citation=f"D{position}",
            decision_date=None,
            language="fr",
            title="",
            summary="",
            url="",
            score=1.0,
        )
        ranked.append(
            Candidate(
                hit=hit,
                order=position,
                issues=["I1"],
                adverse=position % 4 > 1,
            )
        )
    for issue in range(2, 7):
        hit = dataclasses.replace(ranked[4].hit, record_key=f"x{issue}")
        ranked.append(
            Candidate(hit=hit, order=100 + issue, issues=[f"I{issue}"])
        )
    selected = select_decisions(
        ranked,
        max_decisions=12,
        per_level_min=2,
        issue_ids=[f"I{n}" for n in range(1, 7)],
    )
    covered = {issue for c in selected for issue in c.issues}
    assert covered == {f"I{n}" for n in range(1, 7)}


def test_wrong_writer_shapes_trigger_the_repair_retry() -> None:
    replies = iter(
        [
            {
                "short_answer": "Réponse [L1].",
                "issues": ["I1: analyse"],
                "arguments": [{"text": "x"}],
                "procedure": {"step": "Recours"},
            },
            {"short_answer": "Réponse [L1].", "issues": []},
        ]
    )
    memo, llm = _run(writer=lambda s, u: next(replies))
    calls = llm.stage_calls("writing")
    assert len(calls) == 2
    assert 'each entry of "issues" must be an object' in calls[1][2]
    assert memo["short_answer"] == "Réponse [L1]."


def test_odd_planner_and_reader_shapes_are_tolerated() -> None:
    def planner(system: str, user: str) -> dict[str, Any]:
        reply = plan_response()
        reply["issues"][1]["legal_bases"] = {"reference": "art. 429 CPP"}
        reply["issues"][1]["queries"] = "indemnité détention provisoire"
        reply["language"] = "German"
        return reply

    def reader(system: str, user: str) -> dict[str, Any]:
        reply = dict(reading_response(system, user))
        reply.update(
            amounts={"amount": 200},
            issues="I1",
            quote=["a", "b"],
            holding="x" * 100000,
        )
        return reply

    memo, _ = _run(
        planner=planner,
        reader=reader,
        writer=lambda s, u: {"short_answer": "Réponse [L1].", "issues": []},
    )
    # "German" names the language in English: it is understood.
    assert memo["language"] == "de"
    assert len(memo["case_law"][0]["holding"]) <= 1200


# m5 — cancellation ---------------------------------------------------------------------


def test_cancellation_stops_reads_that_have_not_started() -> None:
    started: list[str] = []

    class Cancelled(Exception):
        pass

    def reader(system: str, user: str) -> dict[str, Any]:
        started.append(user)
        time.sleep(0.02 if len(started) == 1 else 0.5)
        return reading_response(system, user)

    def on_progress(stage: str, percent: int, message: str) -> None:
        if stage == "reading" and percent > 55:
            raise Cancelled()

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reader,
        writing=writing_response,
    )
    began = time.monotonic()
    with pytest.raises(Cancelled):
        run_research(
            QUESTION,
            ResearchPorts(
                FakeCaseLaw(french_corpus()), FakeStatutes(ALL_STATUTES), llm
            ),
            ResearchOptions(max_workers=4),
            on_progress=on_progress,
        )
    assert time.monotonic() - began < 0.45
    assert len(started) < 7


# m6 / m10 / m11 --------------------------------------------------------------------------


def test_errors_never_show_exception_details() -> None:
    def planner(system: str, user: str) -> dict[str, Any]:
        raise ConnectionError(
            "https://internal-host:11434 refused <Response 503>"
        )

    with pytest.raises(ResearchError) as info:
        _run(planner=planner)
    assert "internal-host" not in str(info.value)
    assert "503" not in str(info.value)


def test_statute_truncation_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No place left for the planner's other references: art. 51 CP is cut.
    # The eight articles the engine requests stay on top of the cap (429,
    # 430, 431, 396, 89 CPP, 100 and 46 LTF, the Convention article the
    # plan's searches target); the memo lists those it cites and the
    # procedural ones.
    monkeypatch.setattr(statutes_module, "MAX_STATUTES", 0)
    memo, _ = _run(
        writer=lambda s, u: {
            "short_answer": "Réponse [L1] [L2] [L3] [L4].",
            "issues": [],
        }
    )
    assert [b["id"] for b in memo["legal_bases"]] == [
        f"L{n}" for n in range(1, 9)
    ]
    assert ("CP", "51") not in {
        (b["act"], b["article"]) for b in memo["legal_bases"]
    }
    assert (
        "Dispositions légales limitées aux 8 plus pertinentes sur 9"
        in _warnings(memo)
    )


def test_source_cache_is_cleared_after_a_run() -> None:
    _run()
    assert _normalized_source.cache_info().currsize == 0


# Adapter fit --------------------------------------------------------------------------------


def _hit(key: str, level: str, score: float) -> CaseLawHit:
    return CaseLawHit(
        source=level,
        record_key=key,
        court="",
        level=level,  # type: ignore[arg-type]
        citation=key,
        decision_date=None,
        language="fr",
        title="",
        summary="",
        url="",
        score=score,
    )


def test_scores_are_ranked_within_each_level() -> None:
    search = Search("fr", "q", None, ("I1",), False)
    ranked = merge_hits(
        [search],
        [
            [
                _hit("bm25-high", "federal", 35.0),
                _hit("bm25-low", "federal", 4.0),
                _hit("logit-best", "cantonal", -0.5),
                _hit("logit-worse", "cantonal", -3.0),
            ]
        ],
    )
    scores = {c.hit.record_key: round(c.contributions[0], 3) for c in ranked}
    assert scores["bm25-high"] == scores["logit-best"] == 1.0
    assert scores["bm25-low"] == scores["logit-worse"] == 0.857


def test_queries_are_deduplicated_and_capped() -> None:
    issues = [
        PlannedIssue(
            f"I{n}",
            "Q",
            queries={
                lang: [f"terme{n} variante{k} indemnité" for k in range(4)]
                # Same words as the first query, in another order.
                + [f"indemnité variante0 terme{n}"]
                for lang in ("fr", "de", "it")
            },
            adverse_queries={
                lang: [f"réduction{n} faute", f"refus{n} faute"]
                for lang in ("fr", "de", "it")
            },
            echr_queries={
                "en": [f"term{n} variant{k} compensation" for k in range(4)]
                + [f"compensation variant0 term{n}"]
            },
        )
        for n in range(1, 9)
    ]
    plan = Plan("fr", "", "", [], [], issues, [], [])
    searches, dropped = build_searches(
        plan,
        languages=["fr", "de", "it"],
        sources=None,
        include_international=True,
    )
    # Each issue's first query also runs on the leading decisions, outside
    # the cap.
    leading = [s for s in searches if s.kind == "leading"]
    assert [s.issues for s in leading] == [(f"I{n}",) for n in range(1, 9)]
    searches = [s for s in searches if s.kind != "leading"]
    assert len(searches) + len(dropped) == 8 * (3 * (4 + 2) + 4)
    assert len(searches) == MAX_SEARCHES
    first_round = searches[: 8 * 4]
    assert {s.issues[0] for s in first_round} == {f"I{n}" for n in range(1, 9)}
    # Every query language keeps the same share; the ECHR its own cap.
    shares = {
        lang: sum(1 for s in searches if s.language == lang and not s.sources)
        for lang in ("fr", "de", "it")
    }
    echr = sum(1 for s in searches if s.sources)
    assert echr == MAX_ECHR_SEARCHES
    assert set(shares.values()) == {(MAX_SEARCHES - echr) // 3}


def test_statute_lookups_do_not_loop_over_languages() -> None:
    port = FakeStatutes(ALL_STATUTES)
    plan = Plan(
        "fr",
        "",
        "",
        [],
        [],
        [
            PlannedIssue(
                "I1",
                "Q",
                bases=[PlannedBasis("Art. 999 Abs. 1 StPO", "")],
                queries={"fr": ["x"]},
            )
        ],
        [],
        [],
    )
    statutes_module.resolve_statutes(
        plan, port, languages=["fr", "de", "it"], on_step=lambda d, n: None
    )
    assert port.get_calls == [("CPP", "999", "fr"), ("StPO", "999", "fr")]


def test_writing_brief_fits_the_context_budget() -> None:
    plan = validate_plan(
        plan_response(),
        query_languages=["fr", "de", "it", "en"],
        fallback_language="fr",
    )
    long_article = dataclasses.replace(
        ART_429, text="Lorem ipsum dolor " * 160
    )
    statutes = [
        StatuteEntry(
            article=dataclasses.replace(long_article, article=str(400 + n)),
            paragraph="",
            letter="",
            relevance="r" * 150,
            issues=["I1"],
            from_plan=n < 8,
            id=f"L{n + 1}",
        )
        for n in range(28)
    ]
    hit = french_corpus()[0].hit
    decisions = [
        ReadDecision(
            candidate=Candidate(
                hit=dataclasses.replace(
                    hit, record_key=str(n), summary="s" * 400
                ),
                order=n,
                issues=["I1"],
            ),
            ok=True,
            holding="h" * 500,
            relevance="r" * 250,
            relevance_level="high",
            stance="favourable",
            pinpoint="consid. 3.1",
            quote="q" * 380,
            quote_verified=True,
            amounts=[
                Amount(
                    200,
                    "CHF",
                    "per_day",
                    "c" * 150,
                    days=135,
                    basis="art. 429 al. 1 let. c CPP",
                )
            ]
            * 2,
            points=[Point("p" * 200, "q" * 300, "consid. 3.1")] * 3,
            cited=["ATF 143 IV 339 consid. 3.1"] * 8,
            issues=["I1"],
            source_text="",
            id=f"S{n + 1}",
        )
        for n in range(12)
    ]
    # The most compact brief of this oversized research; raised by 1,000 when
    # the conclusions rule (one prayer per basis and period) left 7 to spare,
    # and again for the rules on comparable decisions, unquantified heads,
    # dates and one provision per head of claim; then for today's date, the
    # length of the time limits asked for and the steps in their order.
    budget = 64500
    system, user = fit_writing_messages(
        QUESTION,
        budget_chars=budget,
        plan=plan,
        statutes=statutes,
        decisions=decisions,
        comparables=build_comparables(decisions),
        parent_context="p " * 2000,
        issue_status={},
    )
    assert len(system) + len(user) <= budget
    assert "[L28]" in user and "[S12]" in user
    assert PLANNING_MAX_TOKENS >= 9000
