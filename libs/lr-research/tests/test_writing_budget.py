"""The writing brief is sized from the model's context window.

The case is the size of the benchmark question's brief: 28 statutes (the
``MAX_STATUTES`` cap, here of about 2,000 characters each) and 14 read
decisions with fields at the sizes the reading schema allows. With the
32,768-token default it is trimmed to a less detailed level; with a
128,000-token model it keeps every detail (level 0).
"""

from __future__ import annotations

import dataclasses

from datetime import date

from research_fixtures import ART_429, QUESTION, french_corpus, plan_response

from lr_research.model import (
    Amount,
    Candidate,
    Point,
    ReadDecision,
    StatuteEntry,
)
from lr_research.pipeline import writing_budget
from lr_research.planning import validate_plan
from lr_research.prompts import (
    DETAIL_LEVELS,
    fit_writing_messages,
    planning_messages,
    writing_messages,
)
from lr_research.quantum import build_comparables
from lr_research.writing import WRITE_MAX_TOKENS

QUOTE = (
    "Le montant de l'indemnité doit être fixé en fonction de la gravité de "
    "l'atteinte portée à la personnalité ; une indemnité de 200 fr. par jour "
    "constitue en principe un montant approprié, dans la mesure où il "
    "n'existe pas de circonstances particulières qui pourraient fonder le "
    "versement d'un montant inférieur ou supérieur."
)


def _statutes(count: int = 28) -> list[StatuteEntry]:
    # Fedlex articles cited in criminal-procedure research run from a few
    # hundred to a few thousand characters.
    text = (
        "1 Si le prévenu est acquitté totalement ou en partie, il a droit à. "
        * 30
    )
    return [
        StatuteEntry(
            article=dataclasses.replace(
                ART_429, article=str(400 + n), text=text
            ),
            paragraph="",
            letter="",
            relevance="Base de l'indemnisation du prévenu acquitté. " * 2,
            issues=["I1"],
            from_plan=n < 20,
            id=f"L{n + 1}",
        )
        for n in range(count)
    ]


def _decisions(count: int = 14) -> list[ReadDecision]:
    hit = french_corpus()[0].hit
    return [
        ReadDecision(
            candidate=Candidate(
                hit=dataclasses.replace(
                    hit, record_key=str(n), summary="s" * 300
                ),
                order=n,
                issues=["I1", "I2"],
            ),
            ok=True,
            holding=QUOTE[:330],
            relevance="Fixe la méthode de calcul du tort moral pour I2. " * 2,
            relevance_level="high" if n < 6 else "medium",
            stance="favourable",
            pinpoint="consid. 3.1",
            quote=QUOTE,
            quote_verified=True,
            amounts=[
                Amount(
                    200,
                    "CHF",
                    "per_day",
                    "tort moral pour 70 jours de détention injustifiée",
                    days=70,
                    basis="art. 429 al. 1 let. c CPP",
                ),
                Amount(14000, "CHF", "total", "tort moral total", days=70),
            ],
            points=[Point("Réduction pour faute.", QUOTE[:300], "consid. 4")]
            * 3,
            cited=[
                "ATF 143 IV 339 consid. 3.1",
                "ATF 146 IV 231 consid. 2.3.2",
            ],
            issues=["I1", "I2"],
            source_text="",
            id=f"S{n + 1}",
        )
        for n in range(count)
    ]


def _brief(
    context_tokens: int, statutes: int = 28, decisions: int = 14
) -> tuple[str, str]:
    plan = validate_plan(
        plan_response(),
        query_languages=["fr", "de", "it"],
        fallback_language="fr",
    )
    read = _decisions(decisions)
    sources = {
        "plan": plan,
        "statutes": _statutes(statutes),
        "decisions": read,
        "comparables": build_comparables(read),
        "parent_context": "",
        "issue_status": {},
    }
    _, budget = writing_budget(context_tokens)
    full = writing_messages(QUESTION, detail=DETAIL_LEVELS[0], **sources)
    fitted = fit_writing_messages(QUESTION, budget_chars=budget, **sources)
    return full, fitted


def test_writing_budget_splits_the_context() -> None:
    # A third of a small context, below WRITE_MAX_TOKENS.
    assert writing_budget(32768) == (10922, 64038)
    output, brief = writing_budget(128000)
    assert output == WRITE_MAX_TOKENS
    assert brief == (128000 - WRITE_MAX_TOKENS - 500) * 3
    assert writing_budget(4000)[0] == 2000


def test_large_context_keeps_the_full_brief() -> None:
    full, fitted = _brief(128000)
    assert fitted == full


def test_requested_articles_keep_the_full_brief() -> None:
    # The articles the engine requests come on top of the cap: 28 plus
    # the G1 question's 16 (the forum's procedure, the claim's own
    # articles, the interest rate and two Convention articles); and the
    # decisions read reach 18 (12, 4 chained and 2 authorities).
    full, fitted = _brief(128000, statutes=28 + 16, decisions=12 + 4 + 2)
    assert fitted == full
    assert "[L44]" in full[1] and "[S18]" in full[1]


def test_default_context_trims_the_brief() -> None:
    full, fitted = _brief(32768)
    assert sum(map(len, full)) > writing_budget(32768)[1]
    assert sum(map(len, fitted)) <= writing_budget(32768)[1]
    assert fitted != full


def test_the_planner_and_the_writer_know_the_day() -> None:
    # Without it, a time limit that ran out weeks ago was presented as open.
    today = f"TODAY: {date.today().isoformat()}"
    assert (
        today
        in planning_messages(
            QUESTION,
            languages=["fr"],
            include_international=False,
            parent_context="",
        )[1]
    )
    assert today in _brief(128000)[0][1]
