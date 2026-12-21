"""Tests of the statutes added from the case law read (no network, no LLM)."""

from __future__ import annotations

import dataclasses

from typing import Any

import pytest

from research_fixtures import (
    ALL_ARTICLES,
    ART_429,
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    _hit,
    french_corpus,
    plan_response,
    reading_response,
    writing_response,
)

from lr_contracts.research import StatuteArticle, StatuteParagraph
from lr_legal.structure import split_decision
from lr_research import (
    ResearchOptions,
    ResearchPorts,
    cited_statutes,
    pipeline,
    run_research,
)
from lr_research.cited_statutes import (
    MAX_ADDED,
    CitedStatutes,
    statutes_from_case_law,
)
from lr_research.model import (
    Candidate,
    Plan,
    PlannedIssue,
    Point,
    ReadDecision,
    RegimeChange,
    StatuteEntry,
)

QUOTE = (
    "L'indemnité pour la détention injustifiée est fixée à 200 fr. par jour"
)


def _article(
    sr: str,
    abbr: str,
    article: str,
    *,
    paragraphs: tuple[str, ...] = (),
    valid_until: str = "",
    canton: str = "",
) -> StatuteArticle:
    return StatuteArticle(
        sr=sr,
        act_abbr=abbr,
        act_title=abbr,
        lang="fr",
        article=article,
        heading=f"Article {article}",
        text=f"Texte de l'art. {article} {abbr}.",
        url=f"https://example.test/{abbr}/{article}",
        paragraphs=tuple(StatuteParagraph(p, f"al. {p}") for p in paragraphs),
        valid_until=valid_until,
        canton=canton,
    )


ART_73_CO = _article("220", "CO", "73", paragraphs=("1", "2"))
ART_5_CEDH = _article("0.101", "CEDH", "5", paragraphs=tuple("12345"))
ART_9_CST = _article("101", "Cst.", "9")
ART_66_LTF = _article("173.110", "LTF", "66", paragraphs=("1", "2"))


# Sentences that give the facts and the reasoning the length
# lr_legal.structure.split_decision needs to place them.
FILLER = "Le Tribunal examine les pièces produites par les parties. " * 8


def _text(reasoning: str, *, facts: str = "", operative: str = "") -> str:
    return (
        "Arrêt fictif.\n\nEn fait :\n\nA. "
        f"{facts or 'Le recourant a été détenu.'} {FILLER}\n\n"
        "En droit :\n\n1. Le recours est recevable (art. 66 al. 1 LTF).\n\n"
        f"2. {QUOTE}. {reasoning}\n\n3. {FILLER}\n\n"
        "Par ces motifs, le Tribunal fédéral prononce :\n\n"
        f"1. Le recours est admis. {operative}\n"
    )


def test_the_test_decisions_have_their_parts() -> None:
    parts = split_decision(_text("Rien."))
    assert parts is not None
    assert parts.facts and parts.reasoning and parts.operative


def _read(
    number: int,
    text: str,
    *,
    date: str = "2024-05-01",
    level: str = "federal",
    source: str = "bger",
    relevance: str = "high",
    issues: tuple[str, ...] = ("I1",),
    former_law: bool = False,
    ok: bool = True,
    canton: str = "",
    quote: str = QUOTE,
) -> ReadDecision:
    hit = _hit(
        source,
        f"D{number}",
        court="Cour fictive",
        level=level,
        citation=f"1C_{number}/2024",
        date=date,
        language="fr",
        title=f"Décision {number}",
    )
    if canton:
        hit = dataclasses.replace(hit, canton=canton)
    return ReadDecision(
        candidate=Candidate(hit=hit, order=number, issues=list(issues)),
        ok=ok,
        holding="",
        relevance="",
        relevance_level=relevance,
        stance="neutral",
        pinpoint="",
        quote=quote,
        quote_verified=bool(quote),
        amounts=[],
        issues=list(issues),
        source_text=text,
        points=[],
        former_law=former_law,
    )


def _plan(*, forum: str = "", changes: tuple[RegimeChange, ...] = ()) -> Plan:
    return Plan(
        language="fr",
        title="Indemnité",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[PlannedIssue(id="I1", question="Indemnité ?")],
        procedure=[],
        evidence=[],
        regime_changes=list(changes),
        forum_canton=forum,
    )


def _entry() -> StatuteEntry:
    return StatuteEntry(
        article=ART_429,
        paragraph="1",
        letter="c",
        relevance="",
        issues=["I1"],
        from_plan=True,
        id="L1",
    )


CITING = (
    "Cette indemnité découle de l'art. 429 al. 1 let. c CPP et de "
    "l'art. 5 par. 5 CEDH ; elle porte intérêt à 5 % (art. 73 al. 1 CO). "
    "L'art. 73 CO est encore rappelé, comme l'art. 5 par. 5 CEDH."
)


def _run(
    reads: list[ReadDecision],
    *,
    plan: Plan | None = None,
    articles: tuple[StatuteArticle, ...] = (ART_73_CO, ART_5_CEDH),
    port: FakeStatutes | None = None,
) -> tuple[CitedStatutes, FakeStatutes]:
    statutes = port or FakeStatutes([*articles, ART_429, ART_9_CST])
    found = statutes_from_case_law(
        plan or _plan(),
        reads,
        [_entry()],
        statutes,
        languages=["fr"],
        today="2026-12-21",
    )
    return found, statutes


def _labels(found: CitedStatutes) -> dict[str, str]:
    return {a["article"]: a["outcome"] for a in found.articles}


def test_articles_two_decisions_rely_on_are_added() -> None:
    found, _ = _run([_read(1, _text(CITING)), _read(2, _text(CITING))])
    assert found.outcome == "ran"
    assert found.decisions == 2
    added = {entry.article.article: entry for entry in found.added}
    assert set(added) == {"73", "5"}
    # The paragraph the decisions cite is kept: art. 5 par. 5 CEDH.
    assert added["5"].paragraph == "5"
    assert added["73"].paragraph == "1"
    assert [e.id for e in found.added] == ["L2", "L3"]
    assert all(not e.from_plan and e.issues == ["I1"] for e in found.added)
    record = found.record()
    assert record["decisions"] == 2
    assert {a["outcome"] for a in record["articles"]} == {"added"}
    assert all(a["cited_by"] == 2 for a in record["articles"])


def test_mentions_are_not_decisions() -> None:
    """(a) One decision citing an article many times counts once."""
    many = CITING + " " + " ".join(["Voir l'art. 73 CO."] * 10)
    found, statutes = _run([_read(1, _text(many)), _read(2, _text("Rien."))])
    assert found.outcome == "none" and not found.added
    assert statutes.get_calls == []


def test_planned_articles_and_federal_court_procedure_are_not_added() -> None:
    """(d) The LTF, cited by every Federal Court judgment, never counts,
    and an article the plan has is not added again."""
    text = _text("Art. 429 al. 1 let. c CPP ; art. 66 al. 1 LTF.")
    found, _ = _run(
        [_read(1, text), _read(2, text)],
        articles=(ART_66_LTF,),
    )
    assert found.outcome == "none"


def test_only_the_reasoning_near_a_kept_passage_counts() -> None:
    """(d) Citations in the facts or the operative part do not count, nor
    those far from every passage the reader kept."""
    in_facts = _text("Rien.", facts="Il invoque l'art. 73 CO.")
    in_operative = _text("Rien.", operative="Intérêt (art. 73 CO).")
    found, _ = _run([_read(1, in_facts), _read(2, in_operative)])
    assert found.outcome == "none"

    far = _text(
        "x" * (cited_statutes.KEPT_PASSAGE_CHARS + 500) + " art. 9 Cst."
    )
    found, _ = _run([_read(1, far), _read(2, far)], articles=(ART_9_CST,))
    assert found.outcome == "none"

    # One decision citing it near its quote is enough for the anchor.
    near = _read(1, _text(CITING))
    found, _ = _run([near, _read(2, far.replace("9 Cst.", "73 CO"))])
    assert "73" in {e.article.article for e in found.added}


def test_only_relevant_court_decisions_count() -> None:
    """(b) Decisions not read as a source, practice and decisions applying
    the former law do not count."""
    text = _text(CITING)
    for other in (
        _read(2, text, relevance="low"),
        _read(2, text, issues=()),
        _read(2, text, ok=False),
        _read(2, text, former_law=True),
        _read(2, text, level="administrative", source="admin"),
    ):
        found, _ = _run([_read(1, text), other])
        assert found.outcome == "none", other


def test_decisions_before_a_regime_change_of_the_act_do_not_count() -> None:
    """(b) A decision before the act's regime change, or undated, does not
    count for that act; it does for the others."""
    plan = _plan(changes=(RegimeChange("CO", "2025-01-01"),))
    text = _text(CITING)
    found, _ = _run(
        [_read(1, text), _read(2, text, date="2020-01-01")], plan=plan
    )
    assert {e.article.article for e in found.added} == {"5"}
    found, _ = _run([_read(1, text), _read(2, text, date="")], plan=plan)
    assert {e.article.article for e in found.added} == {"5"}


def test_another_cantons_law_does_not_count() -> None:
    """(b) A cantonal act counts only as the forum's, cited by the forum's
    courts."""
    local = _article("170.1", "LVPC", "6", canton="VD")
    text = _text("Selon l'art. 6 LVPC, l'État répond du dommage.")
    vaud = [
        _read(n, text, level="cantonal", source="vd_tc", canton="VD")
        for n in (1, 2)
    ]
    found, _ = _run(vaud, plan=_plan(forum="GE"), articles=(local,))
    assert found.outcome == "none"
    found, _ = _run(vaud, plan=_plan(forum="VD"), articles=(local,))
    assert [(e.article.act_abbr, e.article.canton) for e in found.added] == [
        ("LVPC", "VD")
    ]


def test_articles_not_in_force_or_missing_are_recorded() -> None:
    """(c) An article the port lacks or whose version expired is skipped."""
    expired = _article("0.101", "CEDH", "5", valid_until="2020-01-01")
    found, _ = _run(
        [_read(1, _text(CITING)), _read(2, _text(CITING))],
        articles=(expired,),
    )
    assert not found.added
    assert sorted(_labels(found).values()) == ["not_found", "not_in_force"]


def test_the_share_threshold_and_the_cap() -> None:
    """Two decisions among many are an aside; at most MAX_ADDED articles."""
    text = _text(CITING)
    rest = [_read(n, _text("Rien.")) for n in range(3, 15)]
    found, _ = _run([_read(1, text), _read(2, text), *rest])
    assert found.decisions == 14
    assert found.outcome == "none"

    numbers = [str(n) for n in range(40, 40 + MAX_ADDED + 2)]
    many = " ".join(f"art. {n} CO ;" for n in numbers)
    articles = tuple(_article("220", "CO", n) for n in numbers)
    found, _ = _run(
        [_read(1, _text(many)), _read(2, _text(many))], articles=articles
    )
    assert len(found.added) == MAX_ADDED
    assert list(_labels(found).values()).count("cap") == 2


def test_a_failing_port_is_recorded() -> None:
    port = FakeStatutes([ART_73_CO], fail=True)
    found, _ = _run(
        [_read(1, _text(CITING)), _read(2, _text(CITING))], port=port
    )
    assert not found.added
    assert set(_labels(found).values()) == {"unavailable"}


def test_points_quotes_anchor_too() -> None:
    read = _read(1, _text(CITING), quote="")
    read.points = [Point("Règle", QUOTE, "consid. 2")]
    found, _ = _run([read, _read(2, _text(CITING))])
    assert {e.article.article for e in found.added} == {"73", "5"}


def _research(statutes: FakeStatutes) -> dict[str, Any]:
    return run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(french_corpus()),
            statutes=statutes,
            llm=FakeLLM(
                planning=lambda system, user: plan_response(),
                reading=reading_response,
                writing=writing_response,
            ),
        ),
        ResearchOptions(),
    )


def test_the_pipeline_records_the_step() -> None:
    memo = _research(FakeStatutes(ALL_ARTICLES))
    step = memo["search_trace"]["statutes_from_case_law"]
    assert step["outcome"] in ("ran", "none")
    assert step["decisions"] >= 1
    assert all(
        set(article) == {"article", "cited_by", "near_kept", "outcome"}
        for article in step["articles"]
    )


def test_a_failing_step_never_fails_the_research(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: Any, **kwargs: Any) -> CitedStatutes:
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline, "statutes_from_case_law", broken)
    before = _research(FakeStatutes(ALL_ARTICLES))
    step = before["search_trace"]["statutes_from_case_law"]
    assert step == {
        "outcome": "failed:RuntimeError",
        "decisions": 0,
        "articles": [],
    }
    assert before["legal_bases"]
