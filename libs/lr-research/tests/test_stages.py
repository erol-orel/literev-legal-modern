"""Tests of the JSON repair, planning validation, statutes and quantum."""

from __future__ import annotations

from typing import Any

import pytest

from research_fixtures import (
    ART_5_CEDH,
    ART_429,
    ART_430,
    FakeStatutes,
    french_corpus,
)

from lr_research.case_law import Search, merge_hits
from lr_research.llm import SchemaError, call_json
from lr_research.model import (
    Amount,
    Plan,
    PlannedBasis,
    PlannedIssue,
    ReadDecision,
)
from lr_research.planning import clean_query, validate_plan
from lr_research.quantum import aggregate_amounts, categorize
from lr_research.statutes import check_subdivision, resolve_statutes


class ScriptedLLM:
    """Returns (or raises) the scripted replies in order."""

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.users: list[str] = []

    def complete_json(self, *, system: str, user: str, **_: Any) -> Any:
        self.users.append(user)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def complete_text(self, *, system: str, user: str, **_: Any) -> str:
        raise AssertionError


def _require_answer(raw: dict[str, Any]) -> str:
    if "answer" not in raw:
        raise SchemaError('"answer" is missing')
    return str(raw["answer"])


def test_call_json_returns_a_valid_first_reply() -> None:
    llm = ScriptedLLM({"answer": 1})
    assert (
        call_json(llm, system="s", user="u", validate=_require_answer) == "1"
    )
    assert llm.users == ["u"]


def test_call_json_repairs_a_parse_error_once() -> None:
    llm = ScriptedLLM(ValueError("Unterminated string"), {"answer": 2})
    assert (
        call_json(llm, system="s", user="u", validate=_require_answer) == "2"
    )
    assert llm.users[1].startswith("u\n\n---\nYour previous reply could not")
    assert "Unterminated string" in llm.users[1]


def test_call_json_repairs_a_schema_error_once_then_fails() -> None:
    llm = ScriptedLLM({"other": 1}, ["not", "an", "object"])
    with pytest.raises(ValueError, match="not a JSON object"):
        call_json(llm, system="s", user="u", validate=_require_answer)
    assert '"answer" is missing' in llm.users[1]


def test_call_json_does_not_retry_infrastructure_errors() -> None:
    llm = ScriptedLLM(ConnectionError("down"), {"answer": 3})
    with pytest.raises(ConnectionError):
        call_json(llm, system="s", user="u", validate=_require_answer)
    assert len(llm.users) == 1


def test_validate_plan_normalizes_the_reply() -> None:
    plan = validate_plan(
        {
            "language": "DE",
            "facts": {"summary": "Sachverhalt"},
            "issues": [
                "Anspruch auf Genugtuung",
                {"question": ""},
                {
                    "question": "Höhe",
                    "legal_bases": [
                        "Art. 429 StPO",
                        {"reference": "Art. 429 StPO"},
                    ],
                    "queries": [
                        {"language": "de", "query": '"Genugtuung" AND Haft'},
                        {"language": "xx", "query": "ignored"},
                    ],
                    "adverse_queries": {"de": ["Reduktion", "Reduktion"]},
                },
            ],
        },
        query_languages=["fr", "de"],
        fallback_language="fr",
    )
    assert plan.language == "de"
    assert plan.facts == "Sachverhalt"
    assert [issue.id for issue in plan.issues] == ["I1", "I2"]
    first, second = plan.issues
    assert first.queries["de"] == ["Anspruch auf Genugtuung"]
    assert second.bases == [PlannedBasis("Art. 429 StPO", "")]
    assert second.queries == {"fr": [], "de": ["Genugtuung Haft"]}
    assert second.adverse_queries["de"] == ["Reduktion"]


def test_validate_plan_rejects_plans_without_queries() -> None:
    with pytest.raises(SchemaError, match="no issue has any search query"):
        validate_plan(
            {"issues": [{"question": "Q"}]},
            query_languages=["fr"],
            fallback_language="fr",
        )


def test_clean_query_keeps_the_code_of_obligations() -> None:
    assert (
        clean_query("Art. 41 OR Schadenersatz") == "Art. 41 OR Schadenersatz"
    )
    assert clean_query('"tort moral" ET (détention)') == "tort moral détention"


def _plan(*issues: PlannedIssue) -> Plan:
    return Plan("fr", "", "", [], [], list(issues), [], [])


def test_check_subdivision_against_structured_paragraphs() -> None:
    assert check_subdivision(ART_429, "1", "c") == ("1", "c", False)
    assert check_subdivision(ART_429, "1", "z") == ("1", "", True)
    assert check_subdivision(ART_429, "4", "a") == ("", "", True)
    assert check_subdivision(ART_5_CEDH, "5", "") == ("5", "", False)
    assert check_subdivision(ART_430, "", "a") == ("", "a", False)


def test_resolve_statutes_dedupes_checks_and_searches() -> None:
    port = FakeStatutes([ART_429, ART_430, ART_5_CEDH])
    plan = _plan(
        PlannedIssue(
            "I1",
            "Tort moral",
            bases=[
                PlannedBasis("Art. 429 Abs. 1 lit. c StPO", "Grundlage."),
                PlannedBasis("art. 429 al. 4 CPP", "Alinéa inexistant."),
                PlannedBasis("Art. 5 Ziff. 5 EMRK", "EMRK."),
                PlannedBasis("bonne foi", ""),
            ],
            queries={"fr": ["réduire refuser indemnité"]},
        )
    )
    steps: list[tuple[int, int]] = []
    result = resolve_statutes(
        plan,
        port,
        languages=["fr", "de"],
        on_step=lambda d, n: steps.append((d, n)),
    )
    labels = [
        (e.id, e.paragraph, e.letter, e.from_plan) for e in result.entries
    ]

    # The two references to art. 429 merge at article level; the search adds
    # art. 430, numbered after the planner's provisions.
    assert labels == [
        ("L1", "", "", True),
        ("L2", "5", "", True),
        ("L3", "", "", False),
    ]
    assert result.entries[2].article is ART_430
    assert result.entries[2].relevance.startswith("Disposition trouvée")
    assert result.considered == 3
    assert steps[-1] == (5, 5)
    assert any("al. 4" in w and "Art. 429 CPP" in w for w in result.warnings)
    assert any("bonne foi" in w for w in result.warnings)
    # German abbreviations resolve through the alias table, memo language first.
    assert ("CPP", "429", "fr") in port.get_calls


def test_categorize_heads_of_loss() -> None:
    assert categorize("tort moral pour 70 jours") == "moral"
    assert categorize("Genugtuung für Untersuchungshaft") == "moral"
    assert categorize("perte de gain") == "material"
    assert categorize("Erwerbsausfall") == "material"
    assert categorize("frais de défense") == "costs"
    assert categorize("") == "other"


def test_aggregate_amounts_groups_and_orders() -> None:

    [candidate] = merge_hits(
        [Search("fr", "q", None, ("I1",), False)], [[french_corpus()[0].hit]]
    )

    def decision(identifier: str, *amounts: Amount) -> ReadDecision:
        return ReadDecision(
            candidate=candidate,
            ok=True,
            holding="",
            relevance="",
            relevance_level="high",
            stance="neutral",
            pinpoint="",
            quote="",
            quote_verified=False,
            amounts=list(amounts),
            issues=["I1"],
            source_text="",
            id=identifier,
        )

    per_day = Amount(200, "CHF", "per_day", "tort moral", "moral")
    groups = aggregate_amounts(
        [
            decision(
                "S1",
                per_day,
                Amount(5000, "CHF", "total", "perte de gain", "material"),
            ),
            decision(
                "S2", Amount(100, "CHF", "per_day", "tort moral", "moral")
            ),
            decision("S3", per_day),
        ]
    )
    assert [(g.category, g.unit) for g in groups] == [
        ("moral", "per_day"),
        ("material", "total"),
    ]
    assert groups[0].values == (200, 100, 200)
    assert groups[0].decision_ids == ("S1", "S2", "S3")
    assert groups[0].contexts[1] == "[S2] tort moral"
