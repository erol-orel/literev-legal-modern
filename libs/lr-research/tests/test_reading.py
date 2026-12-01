"""Tests of the reading stage: excerpts, checks and failures."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from research_fixtures import (
    GE_TEXT,
    FakeCaseLaw,
    FakeLLM,
    french_corpus,
    plan_response,
    writing_response,
)

from lr_research.case_law import Search, merge_hits
from lr_research.model import Plan, PlannedIssue
from lr_research.reading import build_excerpts, pinpoint_found, read_one
from lr_research.text import query_terms


def _plan() -> Plan:
    return Plan(
        language="fr",
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue("I1", "Tort moral"),
            PlannedIssue("I2", "Perte de gain"),
        ],
        procedure=[],
        evidence=[],
    )


def _geneva_candidate(passages: tuple[str, ...] = ()) -> Any:
    stored = next(
        d for d in french_corpus() if d.hit.citation == "ACPR/123/2021"
    )
    hit = stored.hit
    if passages:
        hit = replace(hit, passages=passages)
    [candidate] = merge_hits(
        [Search("fr", "perte de gain prostitution", None, ("I2",), False)],
        [[hit]],
    )
    return candidate


def _reader(reply: dict[str, Any]) -> FakeLLM:
    return FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=lambda s, u: reply,
        writing=writing_response,
    )


GOOD = {
    "relevance_level": "high",
    "stance": "adverse",
    "issues": ["I2", "I9"],
    "holding": "Perte de gain rejetée faute de preuve.",
    "relevance": "Preuve des revenus (I2).",
    "pinpoint": "consid. 4",
    "quote": "« Elle n\u2019a toutefois produit aucune pièce établissant les "
    "revenus tirés de son activité de prostitution »",
    "amounts": [
        {
            "amount": "14'000",
            "currency": "fr.",
            "unit": "total",
            "context": "tort moral",
        },
        {"amount": 50, "currency": "CHF", "unit": "%", "context": "réduction"},
    ],
}


def test_read_one_verifies_quote_and_amounts() -> None:
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(GOOD),
    )
    assert decision.ok
    assert decision.quote_verified is True
    # The source's own characters replace the model's typography.
    assert decision.quote == (
        "Elle n'a toutefois produit aucune pièce établissant les revenus "
        "tirés de son activité de prostitution"
    )
    assert decision.issues == ["I2"]
    assert [(a.amount, a.currency, a.unit) for a in decision.amounts] == [
        (14000.0, "CHF", "total")
    ]
    assert decision.amounts[0].category == "moral"
    assert any("50" in w for w in decision.warnings)
    assert decision.pinpoint == "consid. 4"
    assert decision.source_text == GE_TEXT


def test_near_miss_quote_is_dropped() -> None:
    reply = {
        **GOOD,
        "quote": "Elle n'a jamais produit le moindre document établissant les "
        "gains tirés de son activité de prostitution",
        "amounts": [],
    }
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(reply),
    )
    # Only verbatim quotes survive: a model's paraphrase may invert the
    # holding ("a droit" for "n'a pas droit").
    assert decision.quote == "" and decision.quote_verified is False
    assert any("introuvable" in w for w in decision.warnings)


def test_invented_quote_and_pinpoint_are_dropped() -> None:
    reply = {
        **GOOD,
        "quote": "La Chambre accorde toujours mille francs par jour.",
        "pinpoint": "consid. 7.2",
        "amounts": [],
    }
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(reply),
    )
    assert decision.quote == "" and decision.quote_verified is False
    assert decision.pinpoint == ""
    assert len(decision.warnings) == 2


def test_quote_is_checked_against_passages_when_text_is_unavailable() -> None:
    passage = (
        "Elle n'a toutefois produit aucune pièce établissant les revenus "
        "tirés de son activité de prostitution, ni déclaration fiscale."
    )
    llm = _reader({**GOOD, "amounts": []})
    decision = read_one(
        _geneva_candidate((passage,)),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(
            french_corpus(), unavailable_texts=["ACPR_123_2021"]
        ),
        llm=llm,
    )
    assert decision.ok and decision.quote_verified
    [(_, _, user)] = llm.calls
    assert passage in user
    # The pinpoint number is not in the passage: it cannot be vouched for.
    assert decision.pinpoint == ""


def test_failing_llm_gives_an_unread_record() -> None:
    def broken(system: str, user: str) -> dict[str, Any]:
        raise RuntimeError("rate limited")

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=broken,
        writing=writing_response,
    )
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=llm,
    )
    assert decision.ok is False
    assert decision.relevance_level == "low"
    assert decision.issues == ["I2"]
    assert decision.warnings == [
        "Lecture automatique de ACPR/123/2021 impossible : seuls ses "
        "métadonnées et son résumé sont repris."
    ]


def test_reply_without_holding_is_repaired_once() -> None:
    replies: Iterator[dict[str, Any]] = iter(
        [{"quote": "x"}, {**GOOD, "amounts": []}]
    )
    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=lambda s, u: next(replies),
        writing=writing_response,
    )
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=llm,
    )
    assert decision.ok
    assert len(llm.calls) == 2
    assert '"holding" string' in llm.calls[1][2]


def test_unreadable_decision_without_any_text() -> None:
    llm = _reader(GOOD)
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(
            french_corpus(), unavailable_texts=["ACPR_123_2021"]
        ),
        llm=llm,
    )
    assert decision.ok is False
    assert llm.calls == []


def test_build_excerpts_uses_passages_windows_and_the_ending() -> None:
    filler = "Texte sans rapport avec la question posée. " * 150
    full_text = (
        filler
        + "La réparation du tort moral pour la détention est fixée à 200 fr. "
        "par jour. "
        + filler
        + "PAR CES MOTIFS : alloue 14'000 fr. à la recourante."
    )
    candidate = _geneva_candidate(("court extrait",))
    candidate.queries = ["tort moral détention"]
    excerpts = build_excerpts(
        candidate, full_text, query_terms(candidate.queries)
    )
    labels = [label for label, _ in excerpts]

    assert labels[0] == "1" and excerpts[0][1] == "court extrait"
    assert any("200 fr. par jour" in text for _, text in excerpts)
    assert labels[-1] == "End of the decision (operative part)"
    assert excerpts[-1][1].endswith("alloue 14'000 fr. à la recourante.")
    assert sum(len(text) for _, text in excerpts) <= 12500


def test_one_word_slip_is_replaced_by_the_source_wording() -> None:
    reply = {
        **GOOD,
        "quote": "Elle n'a toutefois produit aucun document établissant les "
        "revenus tirés de son activité de prostitution",
        "amounts": [],
    }
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(reply),
    )
    assert decision.quote_verified is True
    assert "aucune pièce établissant" in decision.quote


def test_short_decision_is_read_in_full() -> None:
    candidate = _geneva_candidate()
    excerpts = build_excerpts(candidate, GE_TEXT, ["prostitution"])
    assert excerpts == [("Full text", GE_TEXT.strip())]


def test_pinpoint_found() -> None:
    text = "3.1 Selon la jurisprudence ... 13.2 autre ... § 45"
    assert pinpoint_found("consid. 3.1", text)
    assert not pinpoint_found("consid. 3.2", text)
    assert pinpoint_found("§ 45", text)
    assert pinpoint_found("dispositif", text)
