"""End-to-end tests of ``run_research`` with fake ports."""

from __future__ import annotations

import pickle
import re

from typing import Any

import pytest

from research_fixtures import (
    QUESTION,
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

MEMO_KEYS = {
    "language",
    "title",
    "short_answer",
    "facts",
    "issues",
    "legal_bases",
    "case_law",
    "amounts",
    "arguments",
    "procedure",
    "court_preparation",
    "risks",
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
    assert set(memo["facts"]) == {"summary", "assumptions", "missing_facts"}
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
            "relevance",
        }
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
            "pinpoint",
            "quote",
            "quote_verified",
            "amounts",
        }
        for amount in decision["amounts"]:
            assert set(amount) == {"amount", "currency", "unit", "context"}
            assert amount["unit"] in {"per_day", "total", "percent"}
    assert set(memo["amounts"]) == {"summary", "items"}
    assert set(memo["arguments"]) == {"for", "against"}
    assert set(memo["court_preparation"]) == {
        "checklist",
        "evidence",
        "client_questions",
        "pleading_outline",
    }
    assert set(memo["verification"]) == {
        "citations_total",
        "citations_verified",
        "quotes_total",
        "quotes_verified",
        "unsupported_statements",
        "warnings",
    }
    assert {
        "queries",
        "sources_searched",
        "decisions_considered",
        "statutes_considered",
    } <= set(memo["search_trace"])
    assert memo["disclaimer"].startswith("Note de recherche générée")


def test_legal_bases_are_resolved_merged_and_numbered(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    labels = [b["label"] for b in memo["legal_bases"]]
    ids = [b["id"] for b in memo["legal_bases"]]

    assert ids == [f"L{n}" for n in range(1, len(ids) + 1)]
    # let. c and let. b of art. 429 al. 1 collapse into one paragraph cite.
    assert labels[0] == "Art. 429 al. 1 CPP"
    assert "Art. 431 al. 2 CPP" in labels
    assert "Art. 5 par. 5 CEDH" in labels
    assert "Art. 51 CP" in labels
    assert "Art. 430 al. 1 let. a CPP" in labels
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
    assert "4A_555/2020" not in decisions
    assert len(decisions) == 6
    atf = decisions["ATF 143 IV 339"]
    assert atf["level"] == "federal"
    assert atf["canton"] == "CH"
    assert atf["source"] == "atf"
    assert atf["decision_date"] == "2017-07-24"
    assert atf["pinpoint"] == "consid. 3.1"
    assert atf["quote_verified"] is True
    assert "200 fr. par jour" in atf["quote"]
    assert "\n" not in atf["quote"]
    assert atf["amounts"] == [
        {
            "amount": 200,
            "currency": "CHF",
            "unit": "per_day",
            "context": "tort moral pour détention injustifiée de courte durée",
        }
    ]
    assert decisions["CREP 2020/456"]["canton"] == "VD"
    assert decisions["ACPR/123/2021"]["level"] == "cantonal"
    assert decisions["A.B. v. Switzerland, no. 00000/19"]["canton"] == ""
    # Highest relevance first, leading decisions first within a level.
    assert memo["case_law"][0]["citation"] == "ATF 143 IV 339"
    assert memo["case_law"][-1]["citation"].startswith("A.B. v. Switzerland")


def test_quotes_amounts_and_pinpoints_are_checked(
    llm, corpus, statutes
) -> None:
    memo, _ = _run(llm, corpus, statutes)
    decisions = _by_citation(memo)
    warnings = memo["verification"]["warnings"]

    vaud = decisions["CREP 2020/456"]
    assert vaud["quote"] == ""
    assert vaud["quote_verified"] is False
    assert vaud["pinpoint"] == ""
    assert any("CREP 2020/456" in w and "Extrait" in w for w in warnings)
    assert any("consid. 9.9" in w for w in warnings)

    geneva = decisions["ACPR/123/2021"]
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
    assert against["citations"] == [_by_citation(memo)["6B_1001/2020"]["id"]]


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
    assert not any("27'000" in w for w in warnings)
    assert not any("135 jours" in w for w in warnings)
    assert not any("« 10 jours" in w for w in warnings)
    # A time limit without a statute is flagged; one with art. 396 is not.
    assert any("Requête au Tribunal fédéral" in w for w in warnings)
    assert not any("Recours contre la décision" in w for w in warnings)
    # A quotation the sources do not contain is flagged.
    assert any("mille francs par jour" in w for w in warnings)
    assert not any("En règle générale, un montant" in w for w in warnings)


def test_writing_brief_carries_quantum_adverse_and_leading(
    llm, corpus, statutes
) -> None:
    _run(llm, corpus, statutes)
    [(_, system, brief)] = llm.stage_calls("writing")

    assert "QUANTUM" in brief
    quantum = brief.split("QUANTUM", 1)[1]
    assert re.search(
        r"moral damages, CHF per day: 3 amount\(s\) from .*lowest 100, "
        r"highest 200, median 200",
        quantum,
    )
    assert "moral damages, CHF total: 1 amount(s)" in quantum
    assert "LEADING DECISION" in brief.split("ATF 143 IV 339", 1)[1][:200]
    assert "(adverse:" in brief
    assert "Verbatim quote (checked against the decision)" in brief
    assert "Le Tribunal cantonal a toujours accordé" not in brief
    assert "Never name a decision or an article that is not listed" in system
    assert "court holidays" in system


def test_search_trace_reports_queries_and_coverage(
    llm, corpus, statutes
) -> None:
    case_law = FakeCaseLaw(corpus)
    memo, _ = _run(llm, corpus, statutes, case_law=case_law)
    trace = memo["search_trace"]

    assert {
        "language": "fr",
        "query": "perte de gain prostitution revenus non déclarés",
    } in trace["queries"]
    assert {
        "language": "en",
        "query": "compensation Article 5 § 5 detention",
    } in (trace["queries"])
    assert trace["decisions_considered"] == 7
    assert trace["levels"]["federal"] == {"found": 4, "read": 4, "retained": 3}
    assert trace["levels"]["international"]["retained"] == 1
    assert "echr" in trace["sources_searched"]
    assert trace["sources_without_results"] == []
    # Swiss queries run in their own language, English only on the ECHR.
    for query, languages, sources in case_law.calls:
        if languages == ("en",):
            assert sources == ("echr",)
        else:
            assert sources is None
            assert languages in {("fr",), ("de",), ("it",)}


def test_sources_without_results_are_reported(llm, corpus, statutes) -> None:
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

    assert "in each of these languages: fr, de." in system
    assert '"adverse_queries"' in system
    assert "European Court of Human Rights, in the Court's own" in system
    assert "QUERY LANGUAGES\nfr, de, en" in user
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
    assert {languages for _, languages, _ in case_law.calls} == {("fr",)}
    [(_, system, _)] = llm.stage_calls("planning")
    assert "European Court of Human Rights, in the Court's own" not in system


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
        if "Citation: ACPR/123/2021" in user:
            raise TimeoutError("LLM timeout")
        return reading_response(system, user)

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reader,
        writing=writing_response,
    )
    memo, _ = _run(llm, corpus, statutes)
    geneva = _by_citation(memo)["ACPR/123/2021"]

    assert geneva["quote"] == "" and geneva["amounts"] == []
    assert geneva["relevance"] == (
        "Décision non analysée automatiquement ; à lire directement."
    )
    assert any(
        "Lecture automatique de ACPR/123/2021 impossible" in w
        for w in memo["verification"]["warnings"]
    )
    assert len(memo["case_law"]) == 6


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
    failing = "perte de gain prostitution revenus non déclarés"
    memo, _ = _run(
        llm,
        corpus,
        statutes,
        case_law=FakeCaseLaw(corpus, failing_queries=[failing]),
    )
    assert any(failing in w for w in memo["verification"]["warnings"])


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
    assert "Never name a decision or an article" in writing_system
    assert memo["language"] == "de"
    assert memo["disclaimer"].startswith(
        "Automatisch erstelltes Recherchememo"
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
