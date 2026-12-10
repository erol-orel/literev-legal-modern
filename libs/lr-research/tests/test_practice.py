"""Decisions of administrative authorities and private tribunals.

The practice levels (``administrative``, ``arbitration``) are not case law:
they rank below the court decisions, take a capped share of the reading set,
are named as practice in every prompt, and the memo never calls them case
law.
"""

from __future__ import annotations

from typing import Any

from research_fixtures import ATF_TEXT

from lr_contracts.research import CaseLawHit
from lr_research import choosing
from lr_research.case_law import (
    PRACTICE_FACTOR,
    CaseLawResult,
    final_score,
    select_decisions,
)
from lr_research.choosing import choose_decisions
from lr_research.memo import search_trace
from lr_research.model import Candidate, Plan, PlannedIssue, practice_cap
from lr_research.prompts import choosing_messages, level_label
from lr_research.verifying import (
    DecisionSource,
    Grounds,
    SourceIndex,
    VerificationInput,
    relabel_practice,
    verify_memo,
)


def _candidate(
    key: str,
    level: str,
    order: int,
    *,
    issues: tuple[str, ...] = ("I1",),
    score: float | None = None,
) -> Candidate:
    hit = CaseLawHit(
        source="ch_br" if level == "administrative" else "bundesgericht",
        record_key=key,
        court="Conseil fédéral" if level == "administrative" else "",
        level=level,  # type: ignore[arg-type]
        citation=key,
        decision_date="2020-01-01",
        language="fr",
        title=f"Titre {key}",
        summary="",
        url="",
        score=1.0,
    )
    return Candidate(
        hit=hit,
        order=order,
        score=10.0 - order if score is None else score,
        issues=list(issues),
    )


def _plan() -> Plan:
    return Plan(
        language="fr",
        title="t",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[PlannedIssue(id="I1", question="Recours ?")],
        procedure=[],
        evidence=[],
    )


def test_practice_ranks_below_a_court_decision_of_the_same_rank() -> None:
    court = _candidate("court", "federal", 0, score=1.0)
    practice = _candidate("practice", "administrative", 1, score=1.0)

    assert final_score(practice) == final_score(court) * PRACTICE_FACTOR


def test_practice_takes_at_most_its_share_of_the_reading_set() -> None:
    ranked = [_candidate(f"a{n}", "administrative", n) for n in range(6)]
    ranked += [_candidate(f"f{n}", "federal", 6 + n) for n in range(6)]

    selected = select_decisions(
        ranked, max_decisions=8, per_level_min=2, issue_ids=["I1"]
    )
    keys = [c.hit.record_key for c in selected]

    assert practice_cap(8) == 2
    assert sum(key.startswith("a") for key in keys) == 2
    assert len(keys) == 8


def test_an_issue_gets_a_court_decision_before_practice() -> None:
    ranked = [
        _candidate("a0", "administrative", 0, issues=("I1", "I2")),
        _candidate("f0", "federal", 1),
        _candidate("f1", "federal", 2, issues=("I2",)),
    ]

    selected = select_decisions(
        ranked, max_decisions=2, per_level_min=0, issue_ids=["I1", "I2"]
    )

    assert [c.hit.record_key for c in selected] == ["f0", "f1"]


def test_practice_is_read_when_no_court_decision_was_found() -> None:
    ranked = [_candidate("a0", "administrative", 0)]

    selected = select_decisions(
        ranked, max_decisions=4, per_level_min=2, issue_ids=["I1"]
    )

    assert [c.hit.record_key for c in selected] == ["a0"]


class _LLM:
    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, *, system: str, user: str, **_: Any) -> Any:
        self.calls.append((system, user))
        return self.reply

    def complete_text(self, **_: Any) -> str:
        raise AssertionError


def test_the_model_picks_keep_the_practice_cap(monkeypatch: Any) -> None:
    monkeypatch.setattr(choosing, "CHOOSING_PASSES", 1)
    ranked = [_candidate(f"a{n}", "administrative", n) for n in range(4)]
    ranked += [_candidate(f"f{n}", "federal", 4 + n) for n in range(6)]
    llm = _LLM({"pick": ["c0", "c1", "c2", "c4"]})

    chosen = choose_decisions(
        llm, "Q", _plan(), ranked, ranked[4:8], max_decisions=4
    )

    assert [c.hit.record_key for c in chosen] == ["a0", "f0", "f1", "f2"]
    system, user = llm.calls[0]
    assert "at most 1 of them" in system
    assert (
        "(ADMINISTRATIVE PRACTICE (not a court), 2020-01-01; issues I1)"
        in user
    )


def test_prompts_spell_out_the_practice_levels() -> None:
    assert level_label("federal") == "federal"
    assert level_label("administrative").startswith("ADMINISTRATIVE PRACTICE")
    assert level_label("arbitration").startswith("ARBITRATION")
    _, user = choosing_messages(
        "Q", _plan(), [_candidate("a0", "arbitration", 0)], 1
    )
    assert "(ARBITRATION (private tribunal, not a state court)," in user


def test_search_trace_lists_a_practice_level_only_when_found() -> None:
    court = _candidate("f0", "federal", 0)
    result = CaseLawResult(
        selected=[court],
        ranked=[court],
        searches=[],
        sources_searched=[],
        sources_without_results=[],
    )
    assert set(search_trace(_plan(), result, [], 0)["levels"]) == {
        "federal",
        "cantonal",
        "international",
    }

    practice = _candidate("a0", "administrative", 1)
    result.ranked.append(practice)
    levels = search_trace(_plan(), result, [], 0)["levels"]
    assert levels["administrative"] == {"found": 1, "read": 0, "retained": 0}
    assert "arbitration" not in levels


COUNCIL = DecisionSource(
    id="S1",
    keys=frozenset(),
    text="Le Conseil fédéral admet le recours.",
    haystack="conseil federal",
    level="administrative",
)
SPORT = DecisionSource(
    id="S2",
    keys=frozenset(),
    text="Le Tribunal du sport suisse prononce une suspension.",
    haystack="tss 2025 e 68",
    level="arbitration",
)
ATF = DecisionSource(
    id="S3",
    keys=frozenset({"atf:143:IV:339"}),
    text=ATF_TEXT,
    haystack="atf 143 iv 339",
    level="federal",
)


def _relabel(text: str) -> str:
    from lr_research.verifying import _Log

    return relabel_practice(
        text, SourceIndex([COUNCIL, SPORT, ATF], []), _Log("fr")
    )


def test_practice_is_never_called_case_law() -> None:
    assert _relabel(
        "Selon la jurisprudence du Conseil fédéral, le délai commence [S1]. "
        "Die Rechtsprechung des Bundesrates ist konstant [S1]. Case law "
        "of the Federal Council agrees [S1]."
    ) == (
        "Selon la pratique administrative du Conseil fédéral, le délai "
        "commence [S1]. Die Verwaltungspraxis des Bundesrates ist konstant [S1]. "
        "Administrative practice of the Federal Council agrees [S1]."
    )
    assert _relabel("Cette jurisprudence sportive est récente [S2].") == (
        "Cette pratique arbitrale sportive est récente [S2]."
    )


def test_case_law_words_stay_where_a_court_is_concerned() -> None:
    kept = (
        "La jurisprudence suit cette règle [S1] [S3]. Le Conseil fédéral "
        "applique la jurisprudence du Tribunal fédéral [S1]. La JAAC "
        "(Jurisprudence des autorités administratives de la Confédération) "
        "publie la décision [S1]. La jurisprudence est constante."
    )
    assert _relabel(kept) == kept


def test_the_memo_check_relabels_and_warns() -> None:
    memo: dict[str, Any] = {
        "title": "Titre",
        "short_answer": "Selon la jurisprudence du Conseil fédéral, le "
        "recours est recevable [S1].",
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
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            index=SourceIndex([COUNCIL], []),
            issue_status={},
            grounds=Grounds(
                money=frozenset(), days=frozenset(), question=frozenset()
            ),
            warnings=[],
        ),
    )

    assert memo["short_answer"] == (
        "Selon la pratique administrative du Conseil fédéral, le recours est "
        "recevable [S1]."
    )
    assert any(
        "qualifiait de jurisprudence" in warning
        for warning in memo["verification"]["warnings"]
    )
