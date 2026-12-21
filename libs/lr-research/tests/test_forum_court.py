"""The forum canton's court for the claim (``procedure.forum_court_queries``,
``statutes._forum_court_articles``).

Research 217 (an abusive dismissal in Geneva) wrote « autorité compétente à
déterminer »: the planner listed no Geneva act, and the searches kept only
the acts it listed. The forum's articles on its competent court are now
searched for the area of the claim, whatever the canton.
"""

from __future__ import annotations

from research_fixtures import FakeStatutes

from lr_contracts.research import StatuteArticle
from lr_research.model import Plan, PlannedBasis, PlannedIssue
from lr_research.procedure import add_procedural_bases, forum_court_queries
from lr_research.statutes import resolve_statutes


def _geneva(article: str, heading: str, text: str) -> StatuteArticle:
    return StatuteArticle(
        sr="E 2 05",
        act_abbr="LOJ",
        act_title="Loi sur l'organisation judiciaire",
        lang="fr",
        article=article,
        heading=heading,
        text=text,
        url="",
        canton="GE",
    )


APPEALS = _geneva(
    "124",
    "Compétence",
    "La chambre des prud'hommes connaît des appels et des recours dirigés "
    "contre les jugements du Tribunal des prud'hommes.",
)
FIRST_INSTANCE = _geneva(
    "110",
    "Dotation, composition et compétence",
    "La compétence du Tribunal des prud'hommes est régie par la loi sur le "
    "Tribunal des prud'hommes ; il connaît des litiges découlant du contrat "
    "de travail.",
)
# Another court's competence (tenancy): it shares only « contrat » and the
# court words with the employment query.
TENANCY = _geneva(
    "89",
    "Compétence",
    "Le Tribunal des baux et loyers connaît : a. des litiges relatifs au "
    "contrat de bail à loyer et au contrat de bail à ferme non agricole.",
)
# Geneva law on the area, not on a court's competence.
COSTS = _geneva(
    "22",
    "Gratuité",
    "Il n'est pas prélevé de frais dans les litiges découlant du contrat "
    "de travail devant le Tribunal des prud'hommes.",
)
FEDERAL = StatuteArticle(
    sr="272",
    act_abbr="CPC",
    act_title="Code de procédure civile",
    lang="fr",
    article="5",
    heading="Instance cantonale unique",
    text="Le droit cantonal institue la juridiction compétente pour les "
    "litiges découlant du contrat de travail des prud'hommes.",
    url="",
)


def _plan(forum: str) -> Plan:
    plan = Plan(
        language="fr",
        title="",
        facts="Une employée a été licenciée après un arrêt maladie.",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue(
                "I1",
                "Le congé est-il abusif ?",
                bases=[
                    PlannedBasis("art. 336 CO", ""),
                    PlannedBasis("art. 336a CO", ""),
                ],
            ),
            PlannedIssue("I2", "Quelle procédure et quels délais ?", bases=[]),
        ],
        procedure=[],
        evidence=[],
        forum_canton=forum,
    )
    add_procedural_bases(plan)
    return plan


def _court_entries(plan: Plan) -> list[str]:
    result = resolve_statutes(
        plan,
        FakeStatutes([APPEALS, FIRST_INSTANCE, TENANCY, COSTS, FEDERAL]),
        languages=["fr"],
        on_step=lambda done, total: None,
    )
    return [
        f"{entry.article.act_abbr} {entry.article.article} {entry.issues}"
        for entry in result.entries
        if entry.article.canton
    ]


def test_the_forum_s_court_for_the_claim_is_found() -> None:
    entries = _court_entries(_plan("GE"))
    # The court and its appeals, on the procedure issue; not the canton's
    # other law on the area (no court's competence).
    assert "LOJ 110 ['I2']" in entries
    assert "LOJ 124 ['I2']" in entries
    assert not any(entry.startswith("LOJ 22 ") for entry in entries)
    # Another court's competence is not the claim's court.
    assert not any(entry.startswith("LOJ 89 ") for entry in entries)


def test_without_a_forum_no_canton_s_law_is_searched() -> None:
    assert _court_entries(_plan("")) == []


def test_the_area_s_words_make_the_query_else_the_procedure_issue() -> None:
    # The area's court first, then the branch's (civil procedure).
    employment, civil = forum_court_queries(_plan("GE"), "de")
    assert "Arbeitsgericht" in employment
    assert "Zivilgericht" in civil
    # No federal act shows the branch of law: the question itself.
    plan = _plan("GE")
    plan.facts = ""
    plan.issues[0].bases = []
    plan.issues[1].bases = []
    [query] = forum_court_queries(plan, "fr")
    assert query.endswith("Quelle procédure et quels délais ?")
