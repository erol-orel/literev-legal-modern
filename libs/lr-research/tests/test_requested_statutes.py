"""The articles the engine requests: kept on top of the statutes' cap, and
the interest rate and Convention article the plan asks about."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from research_fixtures import (
    ALL_ARTICLES,
    ART_5_CEDH,
    ART_51,
    ART_396,
    ART_429,
    ART_430,
    ART_431,
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    french_corpus,
    plan_response,
    reading_response,
    without_families,
)

from lr_contracts.research import StatuteArticle
from lr_research import ResearchOptions, ResearchPorts, run_research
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
        (
            "fr",
            "Quels postes, montants et intérêts réclamer ?",
            ["art. 73 CO"],
        ),
        (
            "fr",
            "Quel tort moral réclamer, avec quels intérêts et limites ?",
            ["art. 73 CO"],
        ),
        ("fr", "Quel intérêt réclamer sur l'indemnité ?", ["art. 73 CO"]),
        (
            "de",
            "Welche Entschädigung samt Zinsen ist geschuldet?",
            ["Art. 73 OR"],
        ),
        # Default interest: its rate and start too (art. 104 CO).
        (
            "it",
            "Quali importi e interessi moratori chiedere?",
            ["art. 73 CO", "art. 104 CO"],
        ),
        (
            "de",
            "Welcher Verzugszins gilt auf der Forderung?",
            ["Art. 73 OR", "Art. 104 OR"],
        ),
        (
            "fr",
            "Quelle indemnité, avec intérêts moratoires dès quand ?",
            ["art. 73 CO", "art. 104 CO"],
        ),
        (
            "en",
            "Which default interest on the compensation?",
            ["art. 73 CO", "art. 104 CO"],
        ),
        ("en", "Which sums, and at what interest rate?", ["art. 73 CO"]),
        # The audit (1-F6): interest listed after a money item (rep14 I2,
        # rep15 I3, lost against E), and heads of claim as the sum (rep27
        # I2: « frais », « pertes de gain »).
        (
            "fr",
            "Quels postes, montants, intérêts et réductions de l'indemnité "
            "faut-il examiner ?",
            ["art. 73 CO"],
        ),
        (
            "fr",
            "Quels postes, montants, intérêts et réductions \N{HORIZONTAL ELLIPSIS} "
            "faut-il examiner ?",
            ["art. 73 CO"],
        ),
        (
            "fr",
            "Quels frais, pertes de gain et intérêts peuvent être demandés ?",
            ["art. 73 CO"],
        ),
        (
            "it",
            "Quali voci, importi, interessi e riduzioni esaminare?",
            ["art. 73 CO"],
        ),
        ("it", "Quali spese e interessi chiedere?", ["art. 73 CO"]),
        (
            "en",
            "Which heads, amounts, interest and reductions?",
            ["art. 73 CO"],
        ),
        ("de", "Welcher Erwerbsausfall samt Zinsen?", ["Art. 73 OR"]),
    ],
)
def test_an_issue_asking_for_interest_requests_the_interest_rate(
    language: str, question: str, expected: list[str]
) -> None:
    # G1: every memo asked for 5 % interest, citing a decision or the
    # claim's article; art. 73 CO was listed in 12 memos of 22.
    plan = _plan(
        language, _issue(1, "Base", "art. 41 CO"), _issue(2, question)
    )
    assert without_families(add_procedural_bases(plan), language) == expected
    added = [b for b in plan.issues[1].bases if b.reference in expected]
    for basis, article in zip(added, ["73", "104"]):
        assert basis.requested and basis.added and not basis.procedural
        reference = parse_reference(basis.reference)
        assert reference is not None
        assert (canonical_act(reference.act), reference.article) == (
            "CO",
            article,
        )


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
        # Damages, a conflict of interest (either apostrophe) and the
        # interests protected are no interest on a sum (review of D).
        "Le bailleur doit-il des dommages-intérêts pour le défaut de la "
        "chose louée ?",
        "Quels dommages-intérêts le travailleur peut-il réclamer ?",
        "Quels dommages et intérêts le travailleur peut-il réclamer ?",
        "Y a-t-il un conflit d\N{RIGHT SINGLE QUOTATION MARK}intérêts de l'avocat dans le montant des "
        "honoraires ?",
        "Y a-t-il un conflit d'intérêts de l'avocat dans le montant des "
        "honoraires ?",
        "Quels intérêts protégés justifient la restriction et quelle "
        "indemnité ?",
        "Is there a conflict of interest on the claim?",
        "Is the public interest at stake, and which damages?",
        # Interests weighed, listed after a money item.
        "Quels montants, intérêts publics et privés sont en jeu ?",
        "Y a-t-il un conflit d'intérêts, et quel montant ?",
        "Quali importi, interessi pubblici e privati sono in gioco?",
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
    assert without_families(add_procedural_bases(plan), "fr") == []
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


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        # A Protocol named after another article does not cancel this one.
        (
            "Switzerland Article 6 § 1 and Article 1 of Protocol No. 1",
            ["art. 6 par. 1 CEDH"],
        ),
        (
            "Article 1 of Protocol No. 1, Article 8 Switzerland",
            ["art. 8 CEDH"],
        ),
        # An article of a Protocol named before it is the Protocol's.
        ("Protocol No. 7 Article 4 ne bis in idem Switzerland", []),
        ("Art. 1 des 1. Zusatzprotokolls Eigentum Schweiz", []),
        ("article 1 du Protocole n° 1 propriété Suisse", []),
        # An article of another act is no Convention article.
        ("Suisse article 8 CEDH art. 13 Cst.", ["art. 8 CEDH"]),
        ("Suisse art. 13 Cst. détention indemnité", []),
        (
            "Art. 5 Abs. 5 EMRK Schweiz Haftentschädigung",
            ["art. 5 par. 5 CEDH"],
        ),
    ],
)
def test_only_the_conventions_own_articles_are_requested(
    query: str, expected: list[str]
) -> None:
    plan = _plan("fr", _issue(1, "Indemnité", echr={"en": [query]}))
    assert add_procedural_bases(plan) == expected


def test_the_convention_limit_counts_articles_not_paragraphs() -> None:
    # Two paragraphs of art. 5 took both places and art. 3 was dropped;
    # they are merged into one article when the statutes are resolved.
    plan = _plan(
        "fr",
        _issue(
            1,
            "Indemnité pour détention injustifiée ?",
            echr={
                "en": [
                    "Switzerland Article 5 § 1 detention",
                    "Switzerland Article 5 § 5 compensation",
                    "Article 3 conditions of detention",
                    "Article 8 private life",
                ]
            },
        ),
    )
    assert add_procedural_bases(plan) == [
        "art. 5 par. 1 CEDH",
        "art. 5 par. 5 CEDH",
        "art. 3 CEDH",
    ]
    result = resolve_statutes(
        plan,
        FakeStatutes([ART_5_CEDH, replace(ART_5_CEDH, article="3")]),
        languages=["fr"],
        on_step=lambda d, n: None,
    )
    assert [(e.article.article, e.paragraph) for e in result.entries] == [
        ("5", ""),
        ("3", ""),
    ]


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


@pytest.mark.parametrize(
    ("sources", "requested"),
    [
        (None, True),
        (("atf", "chambre_penale", "echr"), True),
        (("atf", "chambre_penale"), False),
    ],
)
def test_no_convention_article_is_requested_when_the_echr_is_not_searched(
    sources: tuple[str, ...] | None, requested: bool
) -> None:
    # The planner wrote ECtHR searches naming art. 5 § 5 ECHR, which the
    # engine requested although the run's sources left the Court out.
    def plan(system: str, user: str) -> dict[str, Any]:
        reply = plan_response()
        for issue in reply["issues"]:
            issue["legal_bases"] = [
                basis
                for basis in issue.get("legal_bases", [])
                if "CEDH" not in basis["reference"]
            ]
        return reply

    llm = FakeLLM(
        planning=plan,
        reading=reading_response,
        writing=lambda s, u: {"short_answer": "Réponse.", "issues": []},
    )
    statutes = FakeStatutes(ALL_ARTICLES)
    run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(french_corpus()), statutes=statutes, llm=llm
        ),
        ResearchOptions(sources=sources),
    )
    [(_, _, user)] = llm.stage_calls("planning")
    assert ("for the ECHR" in user) is requested
    assert (
        any(
            act == "CEDH" and article == "5"
            for act, article, _ in statutes.get_calls
        )
        is requested
    )


def test_the_convention_articles_the_most_searches_name_are_requested() -> (
    None
):
    # The first searches name art. 3, then art. 13, and most name art. 8:
    # keeping the first two named left art. 8 out.
    plan = _plan(
        "de",
        _issue(
            1,
            "Widerruf der Niederlassungsbewilligung ?",
            echr={
                "en": [
                    "Switzerland Article 3 expulsion risk",
                    "Article 13 effective remedy expulsion",
                    "Article 8 family life expulsion settled migrant",
                    "Article 8 § 2 proportionality expulsion criminal",
                    "Üner Article 8 criteria Switzerland",
                ]
            },
        ),
    )
    assert add_procedural_bases(plan) == ["Art. 3 EMRK", "Art. 8 EMRK"]
