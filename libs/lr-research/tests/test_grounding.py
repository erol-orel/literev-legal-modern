"""Grounding the memo's sentences that cite no source
(lr_research.grounding)."""

from __future__ import annotations

import re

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

from lr_research import ResearchOptions, ResearchPorts, grounding, run_research
from lr_research.grounding import (
    Grounding,
    apply_grounding,
    parse_grounding,
    sentences_to_ground,
)
from lr_research.llm import SchemaError

GLUE = "Ces montants ne sont pas interchangeables entre fondements."
BOLD_GLUE = "Ces montants ne sont **pas** interchangeables entre fondements."
RULE = (
    "Après condamnation, l'art. 431 al. 2 CPP vise la détention excédant la "
    "durée autorisée."
)
SOURCED = "Le taux est de 200 fr. par jour [S1]."
INCOME = (
    "La perte de gain liée à la prostitution sera très difficile à faire "
    "admettre sans pièces justificatives."
)


def _memo(summary: str, analysis: str) -> dict[str, Any]:
    return {
        "language": "fr",
        "short_answer": "",
        "issues": [{"analysis": analysis, "conclusion": ""}],
        "amounts": {"summary": summary},
        "risks": [],
        "assessment": {},
        "legal_bases": [{"id": "L1", "label": "Art. 431 CPP", "text": "…"}],
        "case_law": [
            {"id": "S1", "citation": "ATF 143 IV 339", "holding": "…"},
        ],
        "verification": {"unsupported_statements": [GLUE, RULE, "Item : x"]},
    }


def test_the_sentences_to_ground_are_those_of_the_texts() -> None:
    memo = _memo(f"{SOURCED} {GLUE}", RULE)
    # « Item : x » is a whole amount item, not a sentence of a text.
    assert sentences_to_ground(memo) == [GLUE, RULE]


def test_the_reply_keeps_known_numbers_and_ids_only() -> None:
    sentences = [GLUE, RULE, INCOME]
    cite, drop = parse_grounding(
        {
            "sentences": [
                {"n": 1, "action": "drop"},
                {"n": "2", "action": "cite", "ids": ["[L1]", "S9", "x"]},
                {"n": 3, "action": "cite", "ids": ["S7"]},
                {"n": 4, "action": "drop"},
                {"n": 1, "action": "cite", "ids": ["S1"]},
            ]
        },
        sentences,
        {"L1", "S1"},
    )
    # S9 and S7 are no source of the memo: sentence 3 stays as it is.
    assert cite == {RULE: ["L1"]}
    assert drop == {GLUE}
    with pytest.raises(SchemaError):
        parse_grounding({"answer": []}, sentences, {"L1"})


def test_a_cited_sentence_gets_its_markers_a_dropped_one_goes() -> None:
    written: dict[str, Any] = {
        "short_answer": f"{SOURCED} {INCOME}",
        "issues": [{"analysis": f"{RULE} {SOURCED}", "conclusion": GLUE}],
        "amounts": {"summary": f"{BOLD_GLUE} {SOURCED}"},
        "risks": [GLUE, f"{SOURCED} {GLUE}"],
        "assessment": {"confidence": {"reason": f"{INCOME} {SOURCED}"}},
    }
    decided = Grounding(
        "ran",
        [GLUE, RULE, INCOME],
        cite={RULE: ["L1"], INCOME: ["S1", "S2"]},
        drop={GLUE},
    )
    edited = apply_grounding(written, decided)
    assert edited["short_answer"] == (
        f"{SOURCED} La perte de gain liée à la prostitution sera très "
        "difficile à faire admettre sans pièces justificatives [S1] [S2]."
    )
    assert edited["issues"][0]["analysis"] == (
        "Après condamnation, l'art. 431 al. 2 CPP vise la détention "
        f"excédant la durée autorisée [L1]. {SOURCED}"
    )
    # A text the pass would leave empty keeps its sentence.
    assert edited["issues"][0]["conclusion"] == GLUE
    assert edited["amounts"]["summary"] == SOURCED
    assert edited["risks"] == [GLUE, SOURCED]
    assert edited["assessment"]["confidence"]["reason"].endswith(
        f"[S1] [S2]. {SOURCED}"
    )
    # The written memo itself is not changed.
    assert written["amounts"]["summary"] == f"{BOLD_GLUE} {SOURCED}"


def _numbered(user: str, sentence: str) -> int:
    match = re.search(rf"^(\d+)\. {re.escape(sentence)}$", user, re.M)
    assert match, user
    return int(match.group(1))


def _run(responder: Any) -> tuple[dict[str, Any], FakeLLM]:
    llm = FakeLLM(
        planning=lambda system, user: plan_response(),
        reading=reading_response,
        writing=writing_response,
        grounding=responder,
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
    return memo, llm


def _id_of(user: str, citation: str) -> str:
    match = re.search(rf"^\[(S\d+)\] {re.escape(citation)}:", user, re.M)
    assert match, user
    return match.group(1)


def test_the_pipeline_cites_what_the_model_grounds_and_verifies_again() -> (
    None
):
    def cite_income(system: str, user: str) -> dict[str, Any]:
        number = _numbered(user, INCOME)
        source = _id_of(user, "ATF 143 IV 339")
        return {
            "sentences": [{"n": number, "action": "cite", "ids": [source]}]
        }

    memo, llm = _run(cite_income)
    [(_, _, user)] = llm.stage_calls("grounding")
    assert "SOURCES" in user and "[L1]" in user
    assert INCOME not in memo["verification"]["unsupported_statements"]
    assert "sans pièces justificatives [S" in memo["short_answer"]
    trace = memo["search_trace"]
    assert trace["grounding"]["outcome"] == "ran"
    assert trace["grounding"]["cited"] == 1
    assert trace["llm_calls"]["grounding"]["retries"] == 0


def test_the_pipeline_drops_what_the_model_drops() -> None:
    def drop_income(system: str, user: str) -> dict[str, Any]:
        return {
            "sentences": [{"n": _numbered(user, INCOME), "action": "drop"}]
        }

    memo, _ = _run(drop_income)
    assert "prostitution sera très difficile" not in memo["short_answer"]
    assert memo["search_trace"]["grounding"]["dropped"] == 1


def test_a_failed_grounding_leaves_the_memo_as_verified() -> None:
    def broken(system: str, user: str) -> dict[str, Any]:
        raise ConnectionError("model unavailable")

    memo, _ = _run(broken)
    kept, _ = _run(lambda system, user: {"sentences": []})
    assert memo["short_answer"] == kept["short_answer"]
    assert INCOME in memo["verification"]["unsupported_statements"]
    assert memo["search_trace"]["grounding"]["outcome"] == (
        "failed:ConnectionError"
    )
    assert kept["search_trace"]["grounding"] == {
        "outcome": "ran",
        "sentences": kept["search_trace"]["grounding"]["sentences"],
        "cited": 0,
        "dropped": 0,
        "kept": kept["search_trace"]["grounding"]["sentences"],
    }


def test_the_pass_can_be_turned_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(grounding, "GROUNDING_MAX_SENTENCES", 0)
    memo, llm = _run(lambda system, user: {"sentences": []})
    assert llm.stage_calls("grounding") == []
    assert memo["search_trace"]["grounding"]["outcome"] == "off"
