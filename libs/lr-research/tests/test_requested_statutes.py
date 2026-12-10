"""The articles the engine requests: kept on top of the statutes' cap, and
the interest rate and Convention article the plan asks about."""

from __future__ import annotations

from dataclasses import replace

import pytest

from research_fixtures import (
    ART_5_CEDH,
    ART_51,
    ART_396,
    ART_429,
    ART_430,
    ART_431,
    FakeStatutes,
)

from lr_contracts.research import StatuteArticle
from lr_research import statutes as statutes_stage
from lr_research.model import Plan, PlannedBasis, PlannedIssue
from lr_research.procedure import add_procedural_bases
from lr_research.references import canonical_act, parse_reference
from lr_research.statutes import resolve_statutes


def _plan(language: str, *issues: PlannedIssue, facts: str = "") -> Plan:
    return Plan(
        language=language,
        title="",
        facts=facts,
        assumptions=[],
        missing_facts=[],
        issues=list(issues),
        procedure=[],
        evidence=[],
    )


def _issue(
    number: int,
    question: str,
    *references: str,
    echr: dict[str, list[str]] | None = None,
) -> PlannedIssue:
    return PlannedIssue(
        f"I{number}",
        question,
        bases=[PlannedBasis(reference, "") for reference in references],
        echr_queries=echr or {},
    )


def _cpp(number: int) -> StatuteArticle:
    return replace(ART_396, article=str(number), heading="", text="")


def _resolve(plan: Plan, articles: list[StatuteArticle]) -> list[str]:
    result = resolve_statutes(
        plan,
        FakeStatutes(articles),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    return [
        f"{e.article.article} {e.article.act_abbr}" for e in result.entries
    ]


# The cap -----------------------------------------------------------------------


def test_articles_the_planner_listed_and_the_engine_requests_take_no_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # G1 research 64 (candidate B): the planner listed the costs articles
    # (art. 393, 426 and 442 CPP) in the issue on the procedure; requested
    # with the compensation, they moved ahead of the planner's turns, and
    # the cap cut art. 430 and 431 CPP, last in the first issue: the memo
    # cited them and verification removed the sentences. Growing the cap
    # only by the articles the engine added left them cut.
    monkeypatch.setattr(statutes_stage, "MAX_STATUTES", 3)
    plan = _plan(
        "fr",
        _issue(
            1,
            "Quelle indemnité selon l'issue ?",
            "art. 429 CPP",
            "art. 212 CPP",
            "art. 221 CPP",
            "art. 51 CP",
            "art. 430 CPP",
            "art. 431 CPP",
        ),
        _issue(
            2,
            "Quels recours et délais ?",
            "art. 396 CPP",
            "art. 393 CPP",
            "art. 426 CPP",
            "art. 442 CPP",
            "art. 322 CPP",
        ),
        facts="4,5 mois de détention provisoire à Genève.",
    )
    add_procedural_bases(plan)
    kept = _resolve(
        plan,
        [
            ART_429,
            ART_430,
            ART_431,
            ART_51,
            ART_396,
            *(_cpp(n) for n in (212, 221, 393, 426, 442, 322)),
        ],
    )
    # The seven requested articles, and the planner's first three others
    # (each issue taking turns; art. 322 CPP comes fourth).
    assert kept == [
        "429 CPP",
        "212 CPP",
        "221 CPP",
        "51 CP",
        "430 CPP",
        "431 CPP",
        "396 CPP",
        "393 CPP",
        "426 CPP",
        "442 CPP",
    ]


def test_a_requested_article_not_in_the_index_makes_no_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(statutes_stage, "MAX_STATUTES", 1)
    plan = _plan(
        "fr",
        _issue(1, "Indemnité", "art. 51 CP", "art. 212 CPP"),
        _issue(2, "Délais", "art. 999 CPP"),
    )
    plan.issues[1].bases[0] = replace(
        plan.issues[1].bases[0], added=True, procedural=True, requested=True
    )
    assert _resolve(plan, [ART_51, _cpp(212)]) == ["51 CP"]


# The interest rate ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "question", "expected"),
    [
        ("fr", "Quels postes, montants et intérêts réclamer ?", "art. 73 CO"),
        (
            "fr",
            "Quel tort moral réclamer, avec quels intérêts et limites ?",
            "art. 73 CO",
        ),
        (
            "de",
            "Welche Entschädigung samt Zinsen ist geschuldet?",
            "Art. 73 OR",
        ),
        ("it", "Quali importi e interessi moratori chiedere?", "art. 73 CO"),
        ("en", "Which sums, and at what interest rate?", "art. 73 CO"),
    ],
)
def test_an_issue_asking_for_interest_requests_the_interest_rate(
    language: str, question: str, expected: str
) -> None:
    # G1: every memo asked for 5 % interest, citing a decision or the
    # claim's article; art. 73 CO was listed in 12 memos of 22.
    plan = _plan(
        language, _issue(1, "Base", "art. 41 CO"), _issue(2, question)
    )
    assert add_procedural_bases(plan) == [expected]
    basis = plan.issues[1].bases[-1]
    assert basis.requested and basis.added and not basis.procedural
    reference = parse_reference(basis.reference)
    assert reference is not None
    assert (canonical_act(reference.act), reference.article) == ("CO", "73")


@pytest.mark.parametrize(
    "question",
    [
        "Quelle pesée des intérêts et quel montant de l'amende ?",
        "Les intérêts publics et privés justifient-ils la mesure, et à quel "
        "montant ?",
        "Ist der Mietzins missbräuchlich und welcher Betrag ist geschuldet?",
        "Überwiegen die privaten Interessen, und welche Entschädigung?",
        "Is the public interest served, and which damages?",
        "Quels intérêts sont en jeu ?",
    ],
)
def test_interests_weighed_or_rent_request_no_interest_rate(
    question: str,
) -> None:
    plan = _plan("fr", _issue(1, question))
    assert add_procedural_bases(plan) == []


def test_the_planners_own_interest_rate_is_marked_requested() -> None:
    plan = _plan(
        "fr",
        _issue(1, "Quels montants et intérêts ?", "art. 42 CO", "art. 73 CO"),
    )
    assert add_procedural_bases(plan) == []
    own = {b.reference: b for b in plan.issues[0].bases}
    assert own["art. 73 CO"].requested and not own["art. 73 CO"].added
    assert not own["art. 42 CO"].requested


# The Convention article ------------------------------------------------------------


_ECHR = {
    "en": ["Switzerland Article 5 § 5 compensation unlawful detention"],
    "fr": [
        "Suisse article 6 paragraphe 2 acquittement refus indemnisation",
        "Suisse article 5 § 5 réparation détention",
        "Suisse article 8 vie privée",
    ],
}


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("fr", ["art. 5 par. 5 CEDH", "art. 6 par. 2 CEDH"]),
        ("de", ["Art. 5 Ziff. 5 EMRK", "Art. 6 Ziff. 2 EMRK"]),
        ("it", ["art. 5 par. 5 CEDU", "art. 6 par. 2 CEDU"]),
    ],
)
def test_the_convention_articles_the_searches_target_are_requested(
    language: str, expected: list[str]
) -> None:
    # Research 40 and 66 searched the Court's case law on art. 5 § 5 ECHR
    # and listed no Convention article; research 62 only its paragraph 1.
    plan = _plan(language, _issue(1, "Indemnité", echr=_ECHR))
    assert add_procedural_bases(plan) == expected
    for basis, (article, paragraph) in zip(
        plan.issues[0].bases, [("5", "5"), ("6", "2")]
    ):
        assert basis.requested and not basis.procedural
        reference = parse_reference(basis.reference)
        assert reference is not None
        assert canonical_act(reference.act) == "CEDH"
        assert (reference.article, reference.paragraph) == (
            article,
            paragraph,
        )


def test_a_protocol_article_is_no_convention_article() -> None:
    plan = _plan(
        "fr",
        _issue(
            1,
            "Propriété",
            echr={"en": ["Switzerland Article 1 of Protocol No. 1 property"]},
        ),
    )
    assert add_procedural_bases(plan) == []


def test_the_planners_convention_article_is_kept_and_its_paragraphs_merged() -> (
    None
):
    plan = _plan(
        "fr",
        _issue(
            1,
            "Indemnité",
            "art. 5 par. 1 CEDH",
            echr={"en": ["Switzerland Article 5 § 5 compensation"]},
        ),
    )
    assert add_procedural_bases(plan) == ["art. 5 par. 5 CEDH"]
    result = resolve_statutes(
        plan,
        FakeStatutes([ART_5_CEDH]),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    [entry] = result.entries
    # Two paragraphs of one article: the memo cites the article.
    assert (entry.article.article, entry.paragraph) == ("5", "")

    plan = _plan(
        "fr",
        _issue(
            1,
            "Indemnité",
            "art. 5 CEDH",
            echr={"en": ["Switzerland Article 5 § 5 compensation"]},
        ),
    )
    assert add_procedural_bases(plan) == []
    assert plan.issues[0].bases[0].requested
