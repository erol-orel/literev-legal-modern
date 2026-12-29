"""End-to-end tests of ``run_research`` with fake ports."""

from __future__ import annotations

import copy
import pickle
import re

from typing import Any

import pytest

from research_fixtures import (
    QUESTION,
    READINGS,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    StoredDecision,
    plan_response,
    reading_response,
    writing_response,
)

from lr_research import (
    STAGES,
    ResearchError,
    ResearchOptions,
    ResearchPorts,
    run_research,
)
from lr_research.case_law import SearchUnavailable

MEMO_KEYS = {
    "language",
    "title",
    "short_answer",
    "assessment",
    "facts",
    "issues",
    "legal_bases",
    "case_law",
    "amounts",
    "arguments",
    "procedure",
    "court_preparation",
    "draft",
    "next_steps",
    "to_complete",
    "conclusions",
    "risks",
    "gaps",
    "follow_up_questions",
    "verification",
    "search_trace",
    "disclaimer",
}


def _run(
    llm: FakeLLM,
    corpus: list[StoredDecision],
    statutes: FakeStatutes,
    options: ResearchOptions = ResearchOptions(),
    case_law: FakeCaseLaw | None = None,
) -> tuple[dict[str, Any], list[tuple[str, int, str]]]:
    events: list[tuple[str, int, str]] = []
    memo = run_research(
        QUESTION,
        ResearchPorts(
            case_law=case_law or FakeCaseLaw(corpus),
            statutes=statutes,
            llm=llm,
        ),
        options,
        on_progress=lambda stage, percent, message: events.append(
            (stage, percent, message)
        ),
    )
    return memo, events


def _by_citation(memo: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {d["citation"]: d for d in memo["case_law"]}


def _all_text(memo: dict[str, Any]) -> str:
    parts = [memo["short_answer"]]
    for issue in memo["issues"]:
        parts += [issue["analysis"], issue["conclusion"]]
    for side in ("for", "against"):
        parts += [a["text"] for a in memo["arguments"][side]]
    return "\n".join(parts)


def test_full_pipeline_matches_memo_schema(llm, corpus, statutes) -> None:
    memo, _ = _run(llm, corpus, statutes)

    assert set(memo) == MEMO_KEYS
    assert memo["language"] == "fr"
    assert memo["title"].startswith("Indemnisation")
    assert set(memo["facts"]) == {
        "established",
        "summary",
        "assumptions",
        "missing_facts",
    }
    for issue in memo["issues"]:
        assert set(issue) == {
            "id",
            "question",
            "analysis",
            "conclusion",
            "confidence",
            "citations",
        }
        assert issue["confidence"] in {"high", "medium", "low"}
    for basis in memo["legal_bases"]:
        assert set(basis) == {
            "id",
            "label",
            "sr",
            "act",
            "article",
            "paragraph",
            "letter",
            "heading",
            "text",
            "url",
            "canton",
            "relevance",
        }
        assert basis["canton"] == ""
    for decision in memo["case_law"]:
        assert set(decision) == {
            "id",
            "source",
            "record_key",
            "court",
            "level",
            "canton",
            "citation",
            "decision_date",
            "language",
            "url",
            "holding",
            "relevance",
            "facts",
            "relevance_level",
            "stance",
            "issues",
            "leading",
            "former_law",
            "former_law_note",
            "pinpoint",
            "quote",
            "quote_verified",
            "points",
            "cited",
            "outcome",
            "amounts",
            "cited_in_body",
        }
        assert decision["relevance_level"] in {"high", "medium", "low"}
        assert decision["stance"] in {
            "favourable",
            "adverse",
            "mixed",
            "neutral",
        }
        assert isinstance(decision["leading"], bool)
        assert isinstance(decision["former_law"], bool)
        assert isinstance(decision["cited_in_body"], bool)
        for point in decision["points"]:
            assert set(point) == {
                "rule",
                "quote",
                "pinpoint",
                "quote_verified",
            }
            assert point["quote_verified"] is True
        for amount in decision["amounts"]:
            assert set(amount) == {
                "amount",
                "currency",
                "unit",
                "kind",
                "context",
                "days",
                "months",
                "basis",
            }
            assert amount["unit"] in {
                "per_day",
                "per_month",
                "total",
                "percent",
            }
            assert amount["kind"] in {"awarded", "claimed", "costs", "other"}
    assert set(memo["amounts"]) == {
        "summary",
        "calculation",
        "items",
        "comparables",
    }
    calculation = memo["amounts"]["calculation"]
    assert {
        "text",
        "components",
        "low",
        "high",
        "currency",
        "interest",
        "citations",
        "determined",
        "reason",
    } <= set(calculation)
    for item in memo["amounts"]["items"]:
        assert set(item) == {"label", "value", "citations", "days", "basis"}
    for row in memo["amounts"]["comparables"]:
        assert set(row) == {
            "source_id",
            "court",
            "canton",
            "kind",
            "year",
            "amount",
            "currency",
            "unit",
            "days",
            "months",
            "daily_rate",
            "basis",
            "context",
        }
    assessment = memo["assessment"]
    assert set(assessment) == {
        "scenarios",
        "chances",
        "confidence",
        "next_action",
    }
    assert assessment["confidence"]["level"] in {"high", "medium", "low"}
    for step in memo["next_steps"]:
        assert set(step) == {
            "action",
            "deadline",
            "deadline_short",
            "trigger",
            "authority",
            "forfeiture",
            "citations",
        }
    for step in memo["procedure"]:
        assert {
            "step",
            "details",
            "deadline",
            "deadline_short",
            "citations",
        } <= set(step)
    assert memo["to_complete"] == []
    assert all(isinstance(entry, str) for entry in memo["conclusions"])
    for scenario in assessment["scenarios"]:
        assert set(scenario) == {
            "id",
            "condition",
            "outcome",
            "amount_range",
            "rating",
            "citations",
        }
    assert assessment["chances"]["rating"] in {"good", "uncertain", "poor"}
    assert set(assessment["next_action"]) == {
        "action",
        "deadline",
        "citations",
    }
    assert set(memo["draft"]) == {"title", "outline"}
    assert all(isinstance(gap, str) for gap in memo["gaps"])
    assert set(memo["arguments"]) == {"for", "against"}
    assert set(memo["court_preparation"]) == {"evidence", "pleading_outline"}
    assert set(memo["verification"]) == {
        "citations_total",
        "citations_verified",
        "quotes_total",
        "quotes_verified",
        "reader_total",
        "reader_verified",
        "removed",
        "unverified",
        "unsupported_statements",
        "warnings",
    }
    assert {
        "queries",
        "sources_searched",
        "decisions_considered",
        "statutes_considered",
    } <= set(memo["search_trace"])
    assert memo["disclaimer"].startswith("Mémo de recherche généré")


def test_legal_bases_are_resolved_merged_and_numbered(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    labels = [b["label"] for b in memo["legal_bases"]]
    ids = [b["id"] for b in memo["legal_bases"]]

    # Numbered in order; the articles the memo does not cite are gone.
    numbers = [int(i[1:]) for i in ids]
    assert numbers == sorted(set(numbers))
    # let. c and let. b of art. 429 al. 1 collapse into one paragraph cite.
    assert labels[0] == "Art. 429 al. 1 CPP"
    assert "Art. 51 CP" in labels
    assert "Art. 430 al. 1 let. a CPP" in labels
    # Planned but cited nowhere in the memo: not listed.
    assert "Art. 431 al. 2 CPP" not in labels
    assert "Art. 5 par. 5 CEDH" not in labels
    art_429 = memo["legal_bases"][0]
    assert art_429["sr"] == "312.0"
    assert art_429["heading"] == "Prétentions"
    assert art_429["url"].endswith("#art_429")
    assert "Base de la réparation du tort moral." in art_429["relevance"]
    warnings = memo["verification"]["warnings"]
    assert any("art. 999 CPP" in w for w in warnings)
    assert memo["search_trace"]["statutes_considered"] >= len(labels)


def test_case_law_records_come_from_retrieved_data(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    decisions = _by_citation(memo)

    assert [d["id"] for d in memo["case_law"]] == [
        f"S{n}" for n in range(1, len(memo["case_law"]) + 1)
    ]
    # The tenancy decision was judged irrelevant and is not in the memo.
    assert "4A_9003/2099" not in decisions
    assert len(decisions) == 6
    atf = decisions["ATF 143 IV 339"]
    assert atf["level"] == "federal"
    assert atf["canton"] == "CH"
    assert atf["source"] == "atf"
    assert atf["decision_date"] == "2017-06-08"
    assert atf["pinpoint"] == "consid. 3.1"
    assert atf["quote_verified"] is True
    assert "200 fr. par jour" in atf["quote"]
    assert "\n" not in atf["quote"]
    assert atf["amounts"] == [
        {
            "amount": 200,
            "currency": "CHF",
            "unit": "per_day",
            "kind": "awarded",
            "context": "tort moral pour une détention injustifiée de courte "
            "durée",
            "days": None,
            "months": None,
            "basis": "art. 429 al. 1 let. c CPP",
        }
    ]
    assert [p["pinpoint"] for p in atf["points"]] == [
        "consid. 3.1",
        "consid. 3.1",
        "consid. 3.2",
    ]
    assert atf["cited"] == ["6B_909/2015", "ATF 113 Ib 155 consid. 3b"]
    assert decisions["A.B. v. Switzerland, no. 99999/99"]["pinpoint"] == "§ 45"
    assert decisions["CREP 2099/9001"]["canton"] == "VD"
    assert decisions["ACPR/9001/2099"]["level"] == "cantonal"
    assert decisions["A.B. v. Switzerland, no. 99999/99"]["canton"] == ""
    # Highest relevance first, leading decisions first within a level.
    assert memo["case_law"][0]["citation"] == "ATF 143 IV 339"
    assert memo["case_law"][-1]["citation"].startswith("A.B. v. Switzerland")


def test_case_law_records_carry_the_reading_assessment(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    decisions = _by_citation(memo)

    atf = decisions["ATF 143 IV 339"]
    assert atf["stance"] == "favourable"
    assert atf["relevance_level"] == "high"
    assert atf["issues"] == ["I1"]
    assert atf["leading"] is True
    assert atf["former_law"] is False
    adverse = decisions["6B_9001/2099"]
    assert adverse["stance"] == "adverse"
    assert adverse["issues"] == ["I3"]
    assert adverse["leading"] is False
    assert decisions["ACPR/9001/2099"]["stance"] == "mixed"
    assert decisions["ACPR/9001/2099"]["issues"] == ["I1", "I2"]


def _snapshots(
    llm: FakeLLM, corpus: list[StoredDecision], statutes: FakeStatutes
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    snapshots: list[dict[str, Any]] = []
    memo = run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(corpus), statutes=statutes, llm=llm
        ),
        on_snapshot=snapshots.append,
    )
    return memo, snapshots


def test_snapshots_grow_with_the_run_and_hold_only_checked_material(
    llm, corpus, statutes
) -> None:
    memo, snapshots = _snapshots(llm, corpus, statutes)

    first = snapshots[0]
    assert first["language"] == "fr"
    assert [issue["id"] for issue in first["issues"]] == ["I1", "I2", "I3"]
    assert first["missing_facts"]
    # The planner's prose is not checked against any source: only the issues
    # and the facts missing are shown, as the research plan.
    assert not {"title", "facts", "scenarios"} & set(first)
    assert "statutes" not in first and "decisions" not in first
    with_statutes = next(s for s in snapshots if "statutes" in s)
    assert "decisions" not in with_statutes
    assert set(with_statutes["statutes"][0]) == {
        "id",
        "label",
        "act",
        "article",
        "heading",
        "url",
        "from_plan",
    }
    assert any(entry["from_plan"] for entry in with_statutes["statutes"])
    selected = next(s for s in snapshots if "decisions" in s)
    assert selected["decisions_found"] >= len(selected["decisions"])
    assert {d["status"] for d in selected["decisions"]} == {"pending"}
    # Every decision found, as the memo's trace will list it, right after
    # the decisions selected.
    with_found = snapshots[snapshots.index(selected) + 1]
    assert with_found["found"]
    assert set(with_found["found"][0]) == set(memo["search_trace"]["found"][0])
    assert [d["citation"] for d in with_found["found"]] == [
        d["citation"] for d in memo["search_trace"]["found"]
    ][: len(with_found["found"])]

    # Readings arrive one by one and are never taken back.
    read_counts = [
        sum(d["status"] == "read" for d in s.get("decisions", []))
        for s in snapshots
    ]
    assert read_counts == sorted(read_counts)
    assert read_counts[-1] == len(memo["case_law"])

    last = {d["citation"]: d for d in snapshots[-1]["decisions"]}
    # The decision the reader found irrelevant left the preview.
    assert "4A_9003/2099" not in last
    for record in memo["case_law"]:
        shown = last[record["citation"]]
        assert shown["status"] == "read"
        # The preview does not know yet what the memo's text cites.
        assert {**shown, "id": record["id"], "status": None} == {
            **{k: v for k, v in record.items() if k != "cited_in_body"},
            "status": None,
        }
    # The reader's unverified quote is never shown.
    assert last["CREP 2099/9001"]["quote"] == ""
    assert last["CREP 2099/9001"]["quote_verified"] is False


def test_the_preview_checks_what_the_reader_wrote_like_the_memo(
    corpus, statutes
) -> None:
    readings = copy.deepcopy(READINGS)
    docket = readings["6B_9002/2099"]
    docket["holding"] = (
        "Genugtuung de Fr. 200.-- par jour. "
        "Selon l'ATF 199 IV 999, l'indemnité est due d'office. "
        "Le tribunal a dit « une phrase entièrement inventée par le modèle "
        "de langue » sans réserve. "
        "Le montant total alloué était de CHF 77'777."
    )
    docket["relevance"] = "Voir [S9] et [lien](http://evil.example) (I1)."
    atf = readings["ATF 143 IV 339"]
    atf["points"][0]["rule"] = (
        "Le taux journalier n'est qu'un ordre de grandeur. "
        "L'ATF 199 IV 999 l'a confirmé pour toute détention."
    )

    def reader(system: str, user: str) -> dict[str, Any]:
        for citation, reply in readings.items():
            if f"Citation: {citation}" in user:
                return reply
        raise AssertionError("unexpected decision")

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reader,
        writing=writing_response,
    )
    memo, snapshots = _snapshots(llm, corpus, statutes)

    for snapshot in snapshots:
        shown = str(snapshot)
        assert "199 IV 999" not in shown
        assert "entièrement inventée" not in shown
        assert "[S9]" not in shown
        assert "evil.example" not in shown
    last = {d["citation"]: d for d in snapshots[-1]["decisions"]}
    # An ungrounded figure is counted in the memo, never marked in the
    # prose; an issue id in brackets is removed.
    assert last["6B_9002/2099"]["holding"] == (
        "Genugtuung de Fr. 200.-- par jour. Le montant total alloué était "
        "de CHF 77'777."
    )
    assert last["6B_9002/2099"]["relevance"] == "Voir et lien."
    final = _by_citation(memo)
    for citation in ("6B_9002/2099", "ATF 143 IV 339"):
        for field in ("holding", "relevance", "points"):
            assert last[citation][field] == final[citation][field]


def test_snapshots_are_independent_copies(llm, corpus, statutes) -> None:
    _, snapshots = _snapshots(llm, corpus, statutes)
    snapshots[0]["issues"].clear()
    assert snapshots[1]["issues"]


def test_a_failed_read_is_marked_in_the_preview(corpus, statutes) -> None:
    def reader(system: str, user: str) -> dict[str, Any]:
        if "Citation: ACPR/9001/2099" in user:
            raise TimeoutError("LLM timeout")
        return reading_response(system, user)

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reader,
        writing=writing_response,
    )
    _, snapshots = _snapshots(llm, corpus, statutes)
    last = {d["citation"]: d for d in snapshots[-1]["decisions"]}
    assert last["ACPR/9001/2099"]["status"] == "failed"
    assert "holding" not in last["ACPR/9001/2099"]


def test_snapshot_callback_errors_propagate_unchanged(
    llm, corpus, statutes
) -> None:
    class Cancelled(Exception):
        pass

    def on_snapshot(snapshot: dict[str, Any]) -> None:
        if any(d["status"] == "read" for d in snapshot.get("decisions", [])):
            raise Cancelled()

    with pytest.raises(Cancelled):
        run_research(
            QUESTION,
            ResearchPorts(
                case_law=FakeCaseLaw(corpus), statutes=statutes, llm=llm
            ),
            on_snapshot=on_snapshot,
        )
    assert llm.stage_calls("writing") == []


def test_quotes_amounts_and_pinpoints_are_checked(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    decisions = _by_citation(memo)
    warnings = memo["verification"]["warnings"]

    vaud = decisions["CREP 2099/9001"]
    assert vaud["quote"] == ""
    assert vaud["quote_verified"] is False
    assert vaud["pinpoint"] == ""
    assert any("CREP 2099/9001" in w and "Extrait" in w for w in warnings)
    # A pinpoint the model offers is never used: it comes from the quote.
    assert "consid. 9.9" not in str(memo)

    geneva = decisions["ACPR/9001/2099"]
    assert [a["amount"] for a in geneva["amounts"]] == [14000]
    assert any("CHF 900" in w for w in warnings)

    verification = memo["verification"]
    assert verification["quotes_total"] == 5
    assert verification["quotes_verified"] == 5


def test_invented_citations_are_removed_and_reported(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    text = _all_text(memo)
    verification = memo["verification"]

    assert "[S99]" not in text and "S42" not in str(memo["issues"])
    assert any("[S99]" in w for w in verification["warnings"])
    assert any("[S42]" in w for w in verification["warnings"])
    assert (
        verification["citations_total"] - verification["citations_verified"]
        == 2
    )
    known = {b["id"] for b in memo["legal_bases"]} | {
        d["id"] for d in memo["case_law"]
    }
    for marker in re.findall(r"\[([LS]\d+)\]", text):
        assert marker in known
    for issue in memo["issues"]:
        assert set(issue["citations"]) <= known
    # Inline markers are reflected in the citations list.
    against = memo["arguments"]["against"][0]
    assert against["citations"] == [_by_citation(memo)["6B_9001/2099"]["id"]]


def test_unsupported_statements_numbers_and_deadlines_are_flagged(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    verification = memo["verification"]
    unsupported = verification["unsupported_statements"]
    warnings = verification["warnings"]

    # Its only citation ([S99]) did not exist: the sentence is gone.
    assert "souvent réduit" not in memo["short_answer"]
    assert any(
        "ne renvoyait qu'à des sources inexistantes" in w
        and "souvent réduit" in w
        for w in warnings
    )
    assert any("pièces justificatives" in s for s in unsupported)
    assert (
        "L'État contestera toute perte de gain non déclarée fiscalement."
        in (unsupported)
    )
    assert not any("200 fr. par jour" in s for s in unsupported)
    # Invented figure flagged; explicit computation and sourced figures not.
    assert any("CHF 750" in w for w in warnings)
    # ... and counted, not marked in the prose.
    assert memo["amounts"]["items"][1]["value"] == "CHF 750 par jour"
    assert verification["unverified"] >= 1
    assert verification["removed"] >= 1
    assert not any("27'000" in w and "ne figure" in w for w in warnings)
    assert not any("135 jours" in w for w in warnings)
    assert not any("« 10 jours" in w for w in warnings)
    # An estimated range (135 days x 100 to 200 fr.) is grounded.
    assert not any("13'500" in w for w in warnings)
    # A time limit without a statute is flagged; one with art. 396 is not.
    assert any("Requête au Tribunal fédéral" in w for w in warnings)
    assert not any("Recours contre la décision" in w for w in warnings)
    # A time limit in the client's facts needs no statute.
    assert not any("délai fixé à la détention" in w for w in warnings)
    # The marker after a time limit must be the statute that sets it.
    art_429 = memo["legal_bases"][0]["id"]
    assert any(
        "Délai à vérifier" in w and f"({art_429})" in w and "30 jours" in w
        for w in warnings
    )
    # A quotation the sources do not contain is flagged.
    assert any("mille francs par jour" in w for w in warnings)
    assert not any("un montant de 200 fr." in w for w in warnings)
    # The draft filing is not a list of legal assertions.
    assert not any("135 jours" in s for s in unsupported)


def test_cited_in_relays_are_checked_against_the_relaying_text(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    first, second, _ = memo["issues"]
    atf = _by_citation(memo)["ATF 143 IV 339"]["id"]

    # ATF 113 Ib 155 is cited in ATF 143 IV 339 consid. 3.1: kept.
    assert f"L'ATF 113 Ib 155 consid. 3b, cité in [{atf}]" in first["analysis"]
    # ATF 141 IV 236 is not cited by the Geneva decision: removed.
    assert "141 IV 236" not in second["analysis"]
    assert any("141 IV 236" in w for w in memo["verification"]["warnings"])


def test_assessment_draft_and_gaps_are_filled_and_checked(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    assessment = memo["assessment"]

    # The empty scenario is dropped; the rating is normalized.
    assert [s["id"] for s in assessment["scenarios"]] == ["A", "B"]
    assert (
        assessment["scenarios"][0]["amount_range"]
        == "CHF 13'500 \N{EN DASH} 27'000"
    )
    assert assessment["chances"]["rating"] == "uncertain"
    # A time limit its statute does not state is marked in the memo itself.
    assert assessment["next_action"]["deadline"].endswith("[L1] (à vérifier)")
    # The engine states the claim (art. 429 al. 2 CPP) first and the
    # Federal Court's court holidays (art. 46 LTF) last; the writer's step
    # on the Federal Court gets art. 100 LTF quoted.
    claim, first_step, second_step, holidays = memo["procedure"]
    assert claim["step"] == "Faire valoir les prétentions en indemnisation"
    assert holidays["step"] == "Féries judiciaires"
    assert not first_step["deadline"].endswith("(à vérifier)")
    assert second_step["deadline"] == "30 jours (à vérifier)"
    assert second_step["details"].startswith(
        "Recours en matière pénale. Art. 100 al. 1 LTF : « "
    )
    assert memo["draft"]["title"].startswith("Requête en indemnisation")
    assert len(memo["draft"]["outline"]) == 3
    # The writer's gaps come first, then what the engine knows it missed.
    assert memo["gaps"][0] == "Tarif cantonal des avocats non vérifié."
    # The writer stated a gap on cantonal law: the engine adds none.
    assert not any(g.startswith("Le droit cantonal") for g in memo["gaps"])
    comparables = memo["amounts"]["comparables"]
    geneva = _by_citation(memo)["ACPR/9001/2099"]["id"]
    assert {
        "source_id": geneva,
        "court": "Chambre pénale de recours (GE)",
        "canton": "",
        "kind": "awarded",
        "year": 2099,
        "amount": 14000,
        "currency": "CHF",
        "unit": "total",
        "days": 70,
        "months": None,
        "daily_rate": 200,
        "basis": "art. 429 al. 1 let. c CPP",
        "context": "tort moral pour 70 jours de détention",
    } in comparables


def test_writing_brief_carries_comparables_adverse_and_leading(
    llm, corpus, statutes
) -> None:
    _run(llm, corpus, statutes)
    [(_, system, brief)] = llm.stage_calls("writing")

    assert "COMPARABLES" in brief
    comparables = brief.split("COMPARABLES", 1)[1]
    assert re.search(
        r"\[S\d\] Chambre pénale de recours \(GE\) 2099 — CHF 14'000 total "
        r"— 70 days — implied CHF 200 per day",
        comparables,
    )
    # One award stated twice (per day and in total) counts once.
    assert re.search(
        r"Daily rates on basis art\. 429 al\. 1 let\. c CPP: 4 amount\(s\) "
        r"from .*CHF 100 to 200",
        comparables,
    )
    assert "LEADING DECISION" in brief.split("ATF 143 IV 339", 1)[1][:200]
    assert "(adverse:" in brief
    assert (
        "Verbatim quote (consid. 3.1), checked against the decision" in brief
    )
    assert "Point of practice (consid. 3.2)" in brief
    assert "Cited authorities (name them only as cited in" in brief
    assert "SCENARIOS (open facts: analyse each one)" in brief
    assert "CHANGES OF THE GOVERNING LAW\n- CPP since 2011-01-01" in brief
    assert "Le Tribunal cantonal a toujours accordé" not in brief
    assert "do not mention any other decision" in system
    assert "cité in [S1]" in system
    assert "court holidays" in system
    assert "never write that the sources leave it open" in system


def test_search_trace_reports_queries_and_coverage(
    llm, corpus, statutes
) -> None:
    case_law = FakeCaseLaw(corpus)
    memo, _ = _run(llm, corpus, statutes, case_law=case_law)
    trace = memo["search_trace"]

    assert {
        "language": "fr",
        "query": "429 CPP perte de gain prostitution revenus",
        "kind": "rule",
        "issues": ["I2"],
    } in trace["queries"]
    assert {
        "language": "en",
        "query": "Switzerland Article 5 § 5 compensation detention",
        "kind": "echr",
        "issues": ["I1"],
    } in (trace["queries"])
    assert {
        "language": "fr",
        "query": "Suisse article 5 § 5 réparation détention",
        "kind": "echr",
        "issues": ["I1"],
    } in (trace["queries"])
    assert trace["dropped"] == []
    assert trace["forum_canton"] == ""
    assert trace["regime_changes"] == [{"act": "CPP", "since": "2011-01-01"}]
    assert trace["decisions_considered"] == 7
    assert trace["levels"]["federal"] == {"found": 4, "read": 4, "retained": 3}
    assert trace["levels"]["international"]["retained"] == 1
    assert "echr" in trace["sources_searched"]
    assert trace["sources_without_results"] == []
    # Swiss queries run in their own language; ECHR queries, in English
    # and French, only on the ECHR; citation lookups everywhere.
    for query, languages, sources in case_law.calls:
        if sources == ("echr",):
            assert languages in {("en",), ("fr",)}
        elif sources == ("atf",):
            # Each issue's first query, on the leading decisions.
            assert languages == ("fr",)
        elif languages == ():
            assert sources is None
            assert query in {"ATF 113 Ib 155", "6B_909/2015"}
        else:
            assert sources is None
            assert languages in {("fr",), ("de",), ("it",)}


def test_sources_without_results_are_traced_not_listed_as_gaps(
    llm, corpus, statutes
) -> None:
    llm.writing = lambda s, u: {"short_answer": "Réponse [S1].", "issues": []}
    options = ResearchOptions(
        sources=("atf", "chambre_penale", "ge_tp", "echr")
    )
    memo, _ = _run(llm, corpus, statutes, options)
    trace = memo["search_trace"]

    assert trace["sources_searched"] == [
        "atf",
        "chambre_penale",
        "ge_tp",
        "echr",
    ]
    assert trace["sources_without_results"] == ["ge_tp"]
    # Most sources answer nothing on most questions: a lawyer does not
    # read a list of them, and never a source key.
    assert not any("ge_tp" in gap for gap in memo["gaps"])
    assert {d["source"] for d in memo["case_law"]} <= {
        "atf",
        "chambre_penale",
        "echr",
    }


def test_progress_follows_the_stages_with_monotonic_percents(
    llm, corpus, statutes
) -> None:
    _, events = _run(llm, corpus, statutes)
    stages = [stage for stage, _, _ in events]
    percents = [percent for _, percent, _ in events]
    order = [name for name, _, _ in STAGES]

    assert stages[0] == "planning" and percents[0] == 0
    assert stages[-1] == "verifying" and percents[-1] == 100
    assert percents == sorted(percents)
    assert [order.index(s) for s in stages] == sorted(
        order.index(s) for s in stages
    )
    assert set(stages) == set(order)
    for stage, percent, _ in events:
        start, end = next((s, e) for name, s, e in STAGES if name == stage)
        assert start <= percent <= end
    messages = [message for _, _, message in events]
    assert messages[0] == "Analyse de la question…"
    assert "Recherche de jurisprudence (fr, de, it, en)…" in messages
    assert any(m.startswith("Lecture des décisions (7/7)") for m in messages)


def test_follow_up_context_reaches_planning_and_writing(
    llm, corpus, statutes
) -> None:
    context = "Question précédente : indemnisation. Résumé : 200 fr. par jour."
    _run(llm, corpus, statutes, ResearchOptions(parent_context=context))

    [(_, _, planning_user)] = llm.stage_calls("planning")
    [(_, _, writing_user)] = llm.stage_calls("writing")
    assert "FOLLOW-UP" in planning_user and context in planning_user
    assert context in writing_user


def test_planning_prompt_asks_for_languages_and_adverse_queries(
    llm, corpus, statutes
) -> None:
    _run(llm, corpus, statutes, ResearchOptions(languages=("fr", "de")))
    [(_, system, user)] = llm.stage_calls("planning")

    assert "in each of these languages: fr, de," in system
    assert '"adverse_queries"' in system
    assert "For the European Court of Human Rights, write" in system
    assert "QUERY LANGUAGES\nfr, de (and en, fr for the ECHR)" in user
    assert '"echr_queries"' in system and "Switzerland" in system
    assert QUESTION in user


def test_options_restrict_languages_and_international(
    llm, corpus, statutes
) -> None:
    case_law = FakeCaseLaw(corpus)
    _run(
        llm,
        corpus,
        statutes,
        ResearchOptions(languages=("fr",), include_international=False),
        case_law=case_law,
    )
    # No ECHR search; only the leading decisions' series is scoped.
    assert {
        (languages, sources)
        for _, languages, sources in case_law.calls
        if sources
    } == {(("fr",), ("atf",))}
    assert {
        languages for query, languages, _ in case_law.calls if languages
    } == {("fr",)}
    [(_, system, _)] = llm.stage_calls("planning")
    assert "echr_queries" not in system


def test_empty_case_law_gives_explicit_no_decision_statements(
    statutes,
) -> None:
    def writer(system: str, user: str) -> dict[str, Any]:
        assert (
            user.count(
                "Decisions: none — begin the analysis with exactly: "
                '"Aucune décision pertinente'
            )
            == 3
        )
        return {
            "title": "Indemnisation",
            "short_answer": "Le droit à une réparation découle de la loi [L1].",
            "issues": [
                {
                    "id": "I1",
                    "analysis": "Le tribunal accorde 200 fr. par jour selon "
                    "une jurisprudence constante.",
                    "conclusion": "",
                    "confidence": "high",
                    "citations": [],
                }
            ],
        }

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writer,
    )
    memo, _ = _run(llm, [], statutes)

    assert memo["case_law"] == []
    assert memo["short_answer"].startswith(
        "Aucune décision pertinente n'a été trouvée dans les sources "
        "consultées ; ce qui suit repose uniquement"
    )
    statement = (
        "Aucune décision pertinente n'a été trouvée dans les sources "
        "consultées pour cette question."
    )
    for issue in memo["issues"]:
        assert issue["analysis"].startswith(statement)
        assert issue["confidence"] == "low"
    # Case law from memory is deleted, with a warning.
    assert memo["issues"][0]["analysis"] == statement
    assert any(
        "Phrase supprimée faute de décision" in w and "200 fr." in w
        for w in memo["verification"]["warnings"]
    )
    # Issues the writer skipped are listed, without analysis, with a warning.
    assert memo["issues"][1]["question"].startswith(
        "Indemnisation de la perte"
    )
    assert any("I2" in w for w in memo["verification"]["warnings"])
    assert statement not in memo["verification"]["unsupported_statements"]
    assert memo["search_trace"]["levels"]["federal"]["found"] == 0
    # The engine states what it could not cover.
    # By the issue's question, never its id.
    assert [
        g for g in memo["gaps"] if g.startswith("Aucune décision pert")
    ] == [
        "Aucune décision pertinente trouvée sur cette question : "
        f"{issue['question'].rstrip(' ?.')}."
        for issue in memo["issues"]
    ]


def test_no_statute_and_no_decision_says_the_question_cannot_be_answered() -> (
    None
):
    def writer(system: str, user: str) -> dict[str, Any]:
        return {"short_answer": "Réponse.", "issues": []}

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writer,
    )
    memo, _ = _run(llm, [], FakeStatutes([]))
    assert memo["legal_bases"] == []
    assert memo["short_answer"].startswith(
        "Aucune décision ni disposition légale pertinente"
    )


def test_a_failing_read_is_recorded_and_the_run_continues(
    corpus, statutes
) -> None:
    def reader(system: str, user: str) -> dict[str, Any]:
        if "Citation: ACPR/9001/2099" in user:
            raise TimeoutError("LLM timeout")
        return reading_response(system, user)

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reader,
        writing=writing_response,
    )
    memo, _ = _run(llm, corpus, statutes)
    geneva = _by_citation(memo)["ACPR/9001/2099"]

    assert geneva["quote"] == "" and geneva["amounts"] == []
    assert geneva["relevance"] == (
        "Décision non analysée automatiquement ; à lire directement."
    )
    assert any(
        "Lecture automatique de ACPR/9001/2099 impossible" in w
        for w in memo["verification"]["warnings"]
    )
    assert len(memo["case_law"]) == 6
    # No assessment is reported for a decision nobody read; the issues are
    # those whose searches found it.
    assert "stance" not in geneva
    assert "relevance_level" not in geneva
    assert "former_law" not in geneva
    assert geneva["issues"] and geneva["leading"] is False


def test_an_issue_whose_decisions_were_not_read_is_no_retained_one(
    corpus, statutes
) -> None:
    # Audit: a decision the reader could not read is numbered (its record
    # is shown) but backs no issue: the issues say none could be read.
    def reader(system: str, user: str) -> dict[str, Any]:
        raise TimeoutError("LLM timeout")

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reader,
        writing=writing_response,
    )
    memo, _ = _run(llm, corpus, statutes)
    assert memo["case_law"]
    assert all(
        "aucune n'a pu être analysée" in issue["analysis"]
        for issue in memo["issues"]
    )


def test_invalid_reading_json_is_repaired_once(corpus, statutes) -> None:
    attempts: dict[str, int] = {}

    def reader(system: str, user: str) -> dict[str, Any]:
        key = "ATF" if "Citation: ATF 143 IV 339" in user else "other"
        attempts[key] = attempts.get(key, 0) + 1
        if key == "ATF" and attempts[key] == 1:
            raise ValueError("Expecting ',' delimiter: line 3 column 5")
        if key == "ATF":
            assert "Your previous reply could not be used" in user
        return reading_response(system, user)

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reader,
        writing=writing_response,
    )
    memo, _ = _run(llm, corpus, statutes)
    assert attempts["ATF"] == 2
    assert _by_citation(memo)["ATF 143 IV 339"]["quote_verified"] is True


def test_a_failed_search_is_a_warning(llm, corpus, statutes) -> None:
    failing = "429 CPP perte de gain prostitution revenus"
    memo, _ = _run(
        llm,
        corpus,
        statutes,
        case_law=FakeCaseLaw(corpus, failing_queries=[failing]),
    )
    warnings = memo["verification"]["warnings"]
    # Counted, never quoted: the queries carry the client's facts.
    # The query ran on every court and on the leading decisions.
    assert any("2 des " in w and "ont échoué" in w for w in warnings)
    assert not any("prostitution" in w for w in warnings)


def test_case_law_outage_raises_research_error(llm, corpus, statutes) -> None:
    with pytest.raises(ResearchError) as info:
        _run(
            llm, corpus, statutes, case_law=FakeCaseLaw(corpus, fail_all=True)
        )
    assert info.value.stage == "case_law"
    assert str(info.value) == (
        "La recherche de jurisprudence est indisponible : aucune requête "
        "n'a abouti."
    )


def test_case_law_outage_keeps_port_errors_out_of_messages(
    llm, corpus, statutes
) -> None:
    """Port errors can quote the query; they are chained, never copied."""
    with pytest.raises(ResearchError) as info:
        _run(
            llm, corpus, statutes, case_law=FakeCaseLaw(corpus, fail_all=True)
        )
    cause = info.value.__cause__
    assert isinstance(cause, SearchUnavailable)
    assert str(cause) == "Every case-law search failed."
    assert str(cause.__cause__) == "elasticsearch unavailable"


def test_statute_outage_is_a_warning(llm, corpus) -> None:
    def writer(system: str, user: str) -> dict[str, Any]:
        return {"short_answer": "Réponse [S1].", "issues": []}

    llm.writing = writer
    memo, _ = _run(llm, corpus, FakeStatutes([], fail=True))
    assert memo["legal_bases"] == []
    assert any(
        "La base légale n'a pas pu être entièrement consultée" in w
        for w in memo["verification"]["warnings"]
    )


def test_planning_failure_raises_research_error(corpus, statutes) -> None:
    def planner(system: str, user: str) -> dict[str, Any]:
        raise ConnectionError("API key rejected")

    llm = FakeLLM(
        planning=planner, reading=reading_response, writing=writing_response
    )
    with pytest.raises(ResearchError) as info:
        _run(llm, corpus, statutes)
    assert info.value.stage == "planning"
    # Technical details are logged, never shown to the lawyer.
    assert "API key" not in str(info.value)
    assert str(info.value).startswith(
        "Le modèle de langage n'a pas répondu à l'étape « analyse de la "
        "question »"
    )


def test_unrepairable_writing_raises_research_error(corpus, statutes) -> None:
    def writer(system: str, user: str) -> dict[str, Any]:
        return {"title": "Sans réponse"}

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writer,
    )
    with pytest.raises(ResearchError) as info:
        _run(llm, corpus, statutes)
    assert info.value.stage == "writing"
    assert len(llm.stage_calls("writing")) == 2
    assert '"short_answer" is missing' in llm.stage_calls("writing")[1][2]
    assert str(info.value).startswith(
        "Le modèle de langage a rendu une réponse inexploitable"
    )


def test_planning_without_issues_is_repaired_then_fails(
    corpus, statutes
) -> None:
    llm = FakeLLM(
        planning=lambda s, u: {"language": "fr", "issues": []},
        reading=reading_response,
        writing=writing_response,
    )
    with pytest.raises(ResearchError) as info:
        _run(llm, corpus, statutes)
    assert info.value.stage == "planning"
    assert len(llm.stage_calls("planning")) == 2
    [_, (_, _, retry_user)] = llm.stage_calls("planning")
    assert '"issues" must list at least one legal issue' in retry_user


def test_empty_question_is_rejected(llm, corpus, statutes) -> None:
    with pytest.raises(ResearchError) as info:
        run_research(
            "   ",
            ResearchPorts(
                case_law=FakeCaseLaw(corpus), statutes=statutes, llm=llm
            ),
        )
    assert info.value.stage == "planning"
    assert llm.calls == []


def test_progress_callback_errors_propagate_unchanged(
    llm, corpus, statutes
) -> None:
    class Cancelled(Exception):
        pass

    def on_progress(stage: str, percent: int, message: str) -> None:
        if stage == "reading" and percent > 55:
            raise Cancelled()

    with pytest.raises(Cancelled):
        run_research(
            QUESTION,
            ResearchPorts(
                case_law=FakeCaseLaw(corpus), statutes=statutes, llm=llm
            ),
            on_progress=on_progress,
        )
    assert llm.stage_calls("writing") == []


def test_german_question_gets_a_german_memo(corpus, statutes) -> None:
    def planner(system: str, user: str) -> dict[str, Any]:
        reply = plan_response()
        reply["language"] = "de"
        return reply

    llm = FakeLLM(
        planning=planner, reading=reading_response, writing=writing_response
    )
    events: list[tuple[str, int, str]] = []
    memo = run_research(
        "Entschädigung für 4,5 Monate Untersuchungshaft einer Prostituierten",
        ResearchPorts(
            case_law=FakeCaseLaw(corpus), statutes=statutes, llm=llm
        ),
        on_progress=lambda *event: events.append(event),
    )

    assert events[0][2] == "Analyse der Fragestellung…"
    assert any(m.startswith("Rechtsprechungssuche") for _, _, m in events)
    assert all(
        "in German" in system for _, system, _ in llm.stage_calls("reading")
    )
    [(_, writing_system, writing_user)] = llm.stage_calls("writing")
    assert "MEMO LANGUAGE: German (de)" in writing_user
    assert "do not mention any other decision" in writing_system
    assert memo["language"] == "de"
    assert memo["disclaimer"].startswith(
        "Automatisch erstelltes Recherche-Memo"
    )
    assert any(
        w.startswith("Verweis [S99] entfernt")
        for w in memo["verification"]["warnings"]
    )
    # Only French statutes exist in the fake index: the lookup falls back.
    assert memo["legal_bases"][0]["label"] == "Art. 429 al. 1 CPP"


def test_research_error_survives_pickling() -> None:
    error = ResearchError("writing", "Réponse inexploitable")
    restored = pickle.loads(pickle.dumps(error))
    assert restored.stage == "writing"
    assert str(restored) == "Réponse inexploitable"
