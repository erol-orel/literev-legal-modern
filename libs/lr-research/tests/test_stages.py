"""Tests of the JSON repair, planning validation, statutes and quantum."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from research_fixtures import (
    ART_5_CEDH,
    ART_51,
    ART_89,
    ART_100_LTF,
    ART_396,
    ART_429,
    ART_430,
    ART_431,
    FakeLLM,
    FakeStatutes,
    french_corpus,
)

from lr_contracts.research import StatuteArticle
from lr_research import statutes as statutes_stage
from lr_research.case_law import Search, merge_hits
from lr_research.llm import SchemaError, call_json
from lr_research.model import (
    Amount,
    Plan,
    PlannedBasis,
    PlannedIssue,
    ReadDecision,
)
from lr_research.planning import (
    MAX_BASES_PER_ISSUE,
    MAX_ISSUES,
    MAX_QUERIES_PER_LANGUAGE,
    clean_query,
    plan_research,
    validate_plan,
)
from lr_research.procedure import add_procedural_bases
from lr_research.quantum import build_comparables, rate_groups
from lr_research.statutes import (
    MAX_STATUTES,
    check_subdivision,
    resolve_statutes,
)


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


def _read(candidate: Any, identifier: str, *amounts: Amount) -> ReadDecision:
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


def test_comparables_never_mix_legal_bases() -> None:
    [candidate] = merge_hits(
        [Search("fr", "q", None, ("I1",), False)], [[french_corpus()[0].hit]]
    )
    decisions = [
        _read(
            candidate,
            "S1",
            Amount(
                200,
                "CHF",
                "per_day",
                "tort moral",
                basis="art. 429 al. 1 let. c CPP",
            ),
            Amount(5000, "CHF", "total", "perte de gain"),
        ),
        _read(
            candidate,
            "S2",
            Amount(
                14000,
                "CHF",
                "total",
                "Genugtuung",
                days=70,
                basis="Art. 429 Abs. 1 lit. c StPO",
            ),
        ),
        _read(
            candidate,
            "S3",
            Amount(
                35, "CHF", "per_day", "Überhaft", basis="art. 431 al. 2 CPP"
            ),
        ),
    ]
    rows = build_comparables(decisions)
    assert [
        (r["source_id"], r["amount"], r["days"], r["daily_rate"]) for r in rows
    ] == [
        ("S1", 200, None, 200),
        ("S1", 5000, None, None),
        ("S2", 14000, 70, 200),
        ("S3", 35, None, 35),
    ]
    assert rows[0]["court"] == "Tribunal fédéral" and rows[0]["year"] == 2017

    groups = rate_groups(rows)
    # Art. 429 al. 1 let. c CPP and Art. 429 Abs. 1 lit. c StPO are one
    # basis; the 35 fr. for excess detention (art. 431) stays apart.
    assert [(g.basis, g.rates, g.source_ids) for g in groups] == [
        ("art. 429 al. 1 let. c CPP", (200.0, 200.0), ("S1", "S2")),
        ("art. 431 al. 2 CPP", (35.0,), ("S3",)),
    ]


def _issue(number: int, **extra: Any) -> dict[str, Any]:
    return {
        "question": f"Question {number}",
        "queries": {"fr": ["q"]},
        **extra,
    }


def test_validate_plan_caps_and_warns() -> None:
    plan = validate_plan(
        {
            "language": "fr",
            "scenarios": [f"Scénario {n}" for n in range(8)],
            "issues": [
                _issue(
                    1,
                    legal_bases=[f"art. {n} CO" for n in range(1, 15)],
                    queries={"fr": [f"requête {n}" for n in range(6)]},
                ),
                *[_issue(n) for n in range(2, 11)],
            ],
        },
        query_languages=["fr"],
        fallback_language="fr",
    )
    assert len(plan.issues) == MAX_ISSUES == 4
    assert len(plan.issues[0].bases) == MAX_BASES_PER_ISSUE
    assert len(plan.issues[0].queries["fr"]) == MAX_QUERIES_PER_LANGUAGE
    assert plan.warnings == [
        "Les 10 questions juridiques proposées sont regroupées en 4 : les "
        "dernières sont traitées dans la quatrième.",
        "Dispositions proposées limitées à 12 par question ; non retenues "
        ": art. 13 CO, art. 14 CO.",
        "Une partie des requêtes de recherche proposées n'a pas été exécutée "
        "(nombre limité par langue).",
        "Analyse limitée aux 3 premiers scénarios proposés.",
    ]
    assert [s.id for s in plan.scenarios] == ["A", "B", "C"]


def test_validate_plan_reads_scenarios_terminology_and_echr() -> None:
    raw = {
        "language": "fr",
        "terminology": ["détention préventive → détention provisoire"],
        "scenarios": [
            {"id": "A", "condition": "Acquittement"},
            {"id": "A", "condition": "Condamnation"},
            {"condition": ""},
        ],
        "regime_changes": [
            {"act": "CPP", "since": "2011"},
            {"act": "", "since": "2020-01-01"},
        ],
        "issues": [
            _issue(
                1,
                queries={"fr": ["q"], "en": ["Article 5 § 5 compensation"]},
                echr_queries={
                    "en": ["Switzerland Article 5 § 5"],
                    "fr": ["Suisse article 5 § 5 réparation"],
                },
            )
        ],
    }
    plan = validate_plan(raw, query_languages=["fr"], fallback_language="fr")
    assert plan.terminology == ["détention préventive → détention provisoire"]
    assert [(s.id, s.condition) for s in plan.scenarios] == [
        ("A", "Acquittement"),
        ("B", "Condamnation"),
    ]
    assert [(c.act, c.since) for c in plan.regime_changes] == [
        ("CPP", "2011-01-01")
    ]
    [issue] = plan.issues
    assert issue.echr_queries == {
        "en": ["Switzerland Article 5 § 5", "Article 5 § 5 compensation"],
        "fr": ["Suisse article 5 § 5 réparation"],
    }
    assert "en" not in issue.queries

    national = validate_plan(
        raw,
        query_languages=["fr"],
        fallback_language="fr",
        international=False,
    )
    assert not any(national.issues[0].echr_queries.values())


def test_statutes_are_capped_with_a_warning(monkeypatch: Any) -> None:
    assert MAX_STATUTES == 28
    monkeypatch.setattr(statutes_stage, "MAX_STATUTES", 2)
    plan = _plan(
        PlannedIssue(
            "I1",
            "Tort moral",
            bases=[
                PlannedBasis("art. 429 al. 1 let. c CPP", ""),
                PlannedBasis("art. 430 al. 1 let. a CPP", ""),
                PlannedBasis("art. 5 par. 5 CEDH", ""),
            ],
        )
    )
    result = resolve_statutes(
        plan,
        FakeStatutes([ART_429, ART_430, ART_5_CEDH]),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    assert [e.id for e in result.entries] == ["L1", "L2"]
    assert result.considered == 3
    assert any("2" in w and "3" in w for w in result.warnings)


def test_the_statute_cap_keeps_the_first_provisions_of_every_issue(
    monkeypatch: Any,
) -> None:
    # Cut in plan order, the last issue (remedies and deadlines) lost all
    # its provisions; the issues now take turns.
    monkeypatch.setattr(statutes_stage, "MAX_STATUTES", 4)
    plan = _plan(
        PlannedIssue(
            "I1",
            "Indemnité",
            bases=[
                PlannedBasis("art. 429 CPP", ""),
                PlannedBasis("art. 430 CPP", ""),
                PlannedBasis("art. 431 CPP", ""),
            ],
        ),
        PlannedIssue(
            "I2", "Imputation", bases=[PlannedBasis("art. 51 CP", "")]
        ),
        PlannedIssue(
            "I3",
            "Délais",
            bases=[
                PlannedBasis("art. 396 CPP", ""),
                PlannedBasis("art. 100 LTF", ""),
            ],
        ),
    )
    result = resolve_statutes(
        plan,
        FakeStatutes(
            [ART_429, ART_430, ART_431, ART_51, ART_396, ART_100_LTF]
        ),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    assert [
        (e.article.act_abbr, e.article.article) for e in result.entries
    ] == [
        ("CPP", "429"),
        ("CPP", "430"),
        ("CP", "51"),
        ("CPP", "396"),
    ]
    assert [e.id for e in result.entries] == ["L1", "L2", "L3", "L4"]


def test_the_statute_cap_keeps_the_added_procedural_articles(
    monkeypatch: Any,
) -> None:
    # G1 (research 33): art. 396 and 399 CPP, added after the procedure
    # issue's own references, lost every turn and the memo gave no time
    # limit for the appeal.
    monkeypatch.setattr(statutes_stage, "MAX_STATUTES", 4)
    plan = _plan(
        PlannedIssue(
            "I1",
            "Indemnité",
            bases=[
                PlannedBasis("art. 429 CPP", ""),
                PlannedBasis("art. 430 CPP", ""),
                PlannedBasis("art. 431 CPP", ""),
            ],
        ),
        PlannedIssue(
            "I2",
            "Délais",
            bases=[
                PlannedBasis("art. 51 CP", ""),
                PlannedBasis("art. 100 LTF", ""),
                PlannedBasis("art. 396 CPP", "", added=True, procedural=True),
            ],
        ),
    )
    result = resolve_statutes(
        plan,
        FakeStatutes(
            [ART_429, ART_430, ART_431, ART_51, ART_396, ART_100_LTF]
        ),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    # The added article comes on top of the planner's four.
    assert [
        (e.article.act_abbr, e.article.article) for e in result.entries
    ] == [
        ("CPP", "429"),
        ("CPP", "430"),
        ("CP", "51"),
        ("LTF", "100"),
        ("CPP", "396"),
    ]


def test_the_articles_the_engine_adds_take_no_planner_place(
    monkeypatch: Any,
) -> None:
    # G1, a run of the candidate: the costs articles added with the
    # compensation (art. 426 and 442 CPP) were kept first and cut the
    # planner's art. 430 and 431 CPP, the excessive detention.
    monkeypatch.setattr(statutes_stage, "MAX_STATUTES", 4)
    plan = _plan(
        PlannedIssue(
            "I1",
            "Indemnité",
            bases=[
                PlannedBasis("art. 429 CPP", ""),
                PlannedBasis("art. 430 CPP", ""),
                PlannedBasis("art. 431 CPP", ""),
            ],
        ),
        PlannedIssue(
            "I2",
            "Délais",
            bases=[
                PlannedBasis("art. 51 CP", ""),
                PlannedBasis("art. 426 CPP", "", added=True, procedural=True),
                PlannedBasis("art. 442 CPP", "", added=True, procedural=True),
                # Not in the index: no place to make.
                PlannedBasis("art. 393 CPP", "", added=True, procedural=True),
            ],
        ),
    )
    result = resolve_statutes(
        plan,
        FakeStatutes(
            [
                ART_429,
                ART_430,
                ART_431,
                ART_51,
                replace(ART_396, article="426"),
                replace(ART_396, article="442"),
            ]
        ),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    assert [
        (e.article.act_abbr, e.article.article) for e in result.entries
    ] == [
        ("CPP", "429"),
        ("CPP", "430"),
        ("CPP", "431"),
        ("CP", "51"),
        ("CPP", "426"),
        ("CPP", "442"),
    ]
    assert not any("limitées" in w for w in result.warnings)


def test_a_g1_plan_keeps_the_remedies_and_court_holidays() -> None:
    # Research 32 and 33: four issues of twelve references each; the
    # added procedural articles came last and the cap of 28 cut them, so
    # the memo gave no appeal time limit and said nothing on court holidays.
    def cpp(number: int) -> StatuteArticle:
        return replace(ART_396, article=str(number), heading="", text="")

    def issue(index: int, question: str, first: list[str]) -> PlannedIssue:
        numbers = range(100 + 12 * index, 100 + 12 * index + 12)
        references = first + [f"art. {n} CPP" for n in numbers]
        return PlannedIssue(
            f"I{index + 1}",
            question,
            bases=[PlannedBasis(r, "") for r in references[:12]],
        )

    plan = _plan(
        issue(0, "Indemnité", ["art. 429 CPP", "art. 430 CPP"]),
        issue(1, "Tort moral", ["art. 431 CPP"]),
        issue(2, "Imputation", ["art. 51 CP"]),
        issue(3, "Procédure et délais", ["art. 100 LTF"]),
    )
    plan.facts = "4,5 mois de détention provisoire à Genève."
    add_procedural_bases(plan)
    articles = [
        ART_429,
        ART_430,
        ART_431,
        ART_51,
        ART_89,
        ART_100_LTF,
        replace(ART_100_LTF, article="46", text=""),
        *(cpp(n) for n in (220, 318, 396, 399, *range(100, 148))),
    ]
    result = resolve_statutes(
        plan,
        FakeStatutes(articles),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    kept = {(e.article.act_abbr, e.article.article) for e in result.entries}
    # The cap, plus the ten articles the engine requests and found: 318,
    # 396, 399, 89, 220 CPP and 46 LTF it added, 429, 430, 431 CPP and
    # 100 LTF the planner listed (393, 426 and 442 CPP are not in this
    # index).
    assert len(result.entries) == statutes_stage.MAX_STATUTES + 10
    assert {
        ("CPP", "396"),
        ("CPP", "399"),
        ("CPP", "89"),
        ("CPP", "220"),
        ("CPP", "318"),
        ("LTF", "46"),
        ("LTF", "100"),
    } <= kept
    # The forum's procedural articles are marked, to stay listed uncited,
    # whoever listed them (research 47: the planner's own art. 399 CPP was
    # dropped); the planner's other articles are not.
    procedural = {
        (e.article.act_abbr, e.article.article)
        for e in result.entries
        if e.procedural
    }
    assert {
        ("CPP", "399"),
        ("CPP", "89"),
        ("LTF", "46"),
        ("LTF", "100"),
    } <= procedural
    # Rules of substance are listed when cited, like the planner's own.
    assert ("CP", "51") not in procedural
    assert ("CPP", "429") not in procedural


def test_the_statute_cap_keeps_each_acts_first_provision(
    monkeypatch: Any,
) -> None:
    # G1: the procedure issue listed the code's articles, then the appeal
    # to the Federal Supreme Court, which the cap cut.
    monkeypatch.setattr(statutes_stage, "MAX_STATUTES", 4)
    plan = _plan(
        PlannedIssue(
            "I1",
            "Indemnité",
            bases=[
                PlannedBasis("art. 429 CPP", ""),
                PlannedBasis("art. 430 CPP", ""),
            ],
        ),
        PlannedIssue(
            "I2",
            "Délais",
            bases=[
                PlannedBasis("art. 396 CPP", ""),
                PlannedBasis("art. 431 CPP", ""),
                PlannedBasis("art. 100 LTF", ""),
            ],
        ),
    )
    result = resolve_statutes(
        plan,
        FakeStatutes([ART_429, ART_430, ART_431, ART_396, ART_100_LTF]),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    assert [
        (e.article.act_abbr, e.article.article) for e in result.entries
    ] == [
        ("CPP", "429"),
        ("CPP", "430"),
        ("CPP", "396"),
        ("LTF", "100"),
    ]
    assert result.considered == 5


def test_written_memo_optional_parts_are_normalized() -> None:
    from lr_research.writing import validate_written

    written = validate_written(
        {
            "short_answer": "Réponse [L1].",
            "issues": [],
            "amounts": {
                "items": [
                    {
                        "label": "A",
                        "value": "CHF 1",
                        "days": 135,
                        "basis": "x",
                    },
                    {"label": "B", "value": "CHF 2", "days": True},
                    {"label": "C", "value": "CHF 3", "days": -4},
                    "CHF 4 par jour",
                ]
            },
            "assessment": {
                "scenarios": [
                    {
                        "id": "a",
                        "condition": "Acquittement",
                        "citations": "L1",
                    },
                    {"id": "B", "condition": "", "outcome": ""},
                    "not an object",
                ],
                "chances": {"rating": "Excellent"},
                "next_action": "Déposer la requête",
            },
            "draft": {
                "title": "Requête",
                "outline": [
                    "1. Conclusions",
                    "II) Faits",
                    "4.5 mois de détention",
                    "Art. 429 CPP",
                    "3. ",
                ],
            },
            "court_preparation": {"pleading_outline": ["1. Recevabilité"]},
            "procedure": [{"step": "2) Déposer la requête"}],
            "gaps": "Droit cantonal",
        }
    )
    assert [(i["label"], i["days"]) for i in written["amounts"]["items"]] == [
        ("A", 135),
        ("B", None),
        ("C", None),
        ("CHF 4 par jour", None),
    ]
    assessment = written["assessment"]
    assert assessment["scenarios"] == [
        {
            "id": "A",
            "condition": "Acquittement",
            "outcome": "",
            "rating": "",
            "amount_range": "",
            "citations": [],
        }
    ]
    assert assessment["chances"] == {"rating": "uncertain", "reason": ""}
    assert assessment["next_action"] == {
        "action": "Déposer la requête",
        "deadline": "",
        "citations": [],
    }
    # The page and the Word export number these lists: the model's own
    # numbers go, the text that merely starts with a figure stays.
    assert written["draft"] == {
        "title": "Requête",
        "outline": [
            "Conclusions",
            "Faits",
            "4.5 mois de détention",
            "Art. 429 CPP",
            "3.",
        ],
    }
    assert written["court_preparation"]["pleading_outline"] == ["Recevabilité"]
    assert written["procedure"][0]["step"] == "Déposer la requête"
    assert written["gaps"] == ["Droit cantonal"]

    bare = validate_written({"short_answer": "Réponse.", "issues": []})
    assert bare["assessment"]["scenarios"] == []
    assert bare["draft"] == {"title": "", "outline": []}
    assert bare["gaps"] == []
    with pytest.raises(
        SchemaError, match='"assessment" must be a JSON object'
    ):
        validate_written(
            {"short_answer": "R.", "issues": [], "assessment": ["x"]}
        )


def test_search_found_articles_come_from_the_planned_acts() -> None:
    """Real-data regression: the statute search added road traffic,
    unemployment insurance and juvenile law articles to a detention claim."""
    unrelated = StatuteArticle(
        sr="999.1",
        act_abbr="LFICT",
        act_title="Loi fictive écrite pour ce test",
        lang="fr",
        article="7",
        heading="Disposition fictive",
        text="Indemnité, réparation du tort moral et détention (texte fictif).",
        url="https://example.test/lfict#art_7",
    )
    plan = _plan(
        PlannedIssue(
            "I1",
            "Tort moral",
            bases=[PlannedBasis("art. 429 al. 1 let. c CPP", "Base.")],
            queries={"fr": ["indemnité réparation tort moral détention"]},
        )
    )
    result = resolve_statutes(
        plan,
        FakeStatutes([unrelated, ART_429, ART_430]),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    acts = [(e.article.act_abbr, e.article.article) for e in result.entries]
    assert acts == [("CPP", "429"), ("CPP", "430")]


def test_the_forum_is_read_in_the_question_when_the_reply_names_none() -> None:
    raw = {
        "language": "fr",
        "forum_canton": "",
        # The last issue names no canton: the lawyer's question does.
        "issues": [_issue(1), _issue(2)],
    }

    def forum(matter: str, code: str = "") -> str:
        return validate_plan(
            {**raw, "forum_canton": code},
            query_languages=["fr"],
            fallback_language="fr",
            matter=matter,
        ).forum_canton

    assert forum("Mon client, chauffeur à Lausanne, a été flashé.") == "VD"
    assert forum("Suo padre, deceduto a Bellinzona") == "TI"
    assert forum("Mon client a été flashé.") == ""
    assert forum("Taxé à Genève et en Valais") == ""
    # The model's own choice comes first.
    assert forum("Mon client, chauffeur à Lausanne", "GE") == "GE"


def test_planning_passes_the_question_to_the_forum() -> None:
    llm = FakeLLM(
        planning=lambda s, u: {
            "language": "fr",
            "forum_canton": "",
            "issues": [_issue(1)],
        },
        reading=lambda s, u: {},
        writing=lambda s, u: {},
    )
    plan = plan_research(
        "Ma cliente a été licenciée à Lausanne.",
        llm,
        languages=["fr"],
        include_international=False,
        parent_context="",
        fallback_language="fr",
    )
    assert plan.forum_canton == "VD"
