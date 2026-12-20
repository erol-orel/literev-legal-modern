"""The law of a forum canton other than Geneva (``lr_fedlex.lexwork``).

The planner writes a cantonal act with its canton (« art. 2 GSOG/BE »), or
without it when the act is the forum's (« art. 2 GSOG »): lr_fedlex leaves
such an abbreviation unresolved, and the lookup then reads it in the forum
canton first. The forum's court is searched in its law like Geneva's.
"""

from __future__ import annotations

from research_fixtures import FakeStatutes

from lr_contracts.research import StatuteArticle
from lr_research.model import Plan, PlannedBasis, PlannedIssue
from lr_research.procedure import add_procedural_bases
from lr_research.references import act_variants, parse_reference
from lr_research.statutes import resolve_statutes


def _bern(article: str, heading: str, text: str) -> StatuteArticle:
    return StatuteArticle(
        sr="BE 161.1",
        act_abbr="LOJM",
        act_title="Loi sur l'organisation des autorités judiciaires",
        lang="fr",
        article=article,
        heading=heading,
        text=text,
        url="",
        canton="BE",
    )


COURTS = _bern(
    "2",
    "Autorités judiciaires",
    "Les autorités judiciaires du canton se subdivisent en tribunaux "
    "suprêmes et autorités compétentes pour les litiges découlant du "
    "contrat de travail.",
)
LABOUR_COURT = _bern(
    "50",
    "Compétence",
    "Le tribunal du travail est compétent pour les litiges découlant du "
    "contrat de travail.",
)


def _plan(forum: str, *references: str) -> Plan:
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
                    PlannedBasis(reference, "") for reference in references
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


def _cantonal(plan: Plan) -> list[str]:
    result = resolve_statutes(
        plan,
        FakeStatutes([COURTS, LABOUR_COURT]),
        languages=["fr"],
        on_step=lambda done, total: None,
    )
    return [
        f"{entry.article.sr} {entry.article.article} {entry.issues}"
        for entry in result.entries
        if entry.article.canton
    ]


def test_an_unresolved_act_is_read_in_the_forum_canton_first() -> None:
    reference = parse_reference("art. 2 GSOG")
    assert reference is not None and reference.sr == ""
    assert act_variants(reference) == ["GSOG"]
    assert act_variants(reference, "be") == ["GSOG/BE", "GSOG"]
    # An act written with its canton is not read in another one.
    marked = parse_reference("art. 2 GSOG/BE")
    assert marked is not None
    assert act_variants(marked, "FR") == ["GSOG/BE"]
    # A federal act of the catalogue stays federal.
    federal = parse_reference("art. 336 CO")
    assert federal is not None and federal.sr
    assert act_variants(federal, "BE") == ["CO"]


def test_the_forum_s_act_is_found_with_or_without_its_canton() -> None:
    assert "BE 161.1 2 ['I1']" in _cantonal(_plan("BE", "art. 2 LOJM"))
    assert "BE 161.1 2 ['I1']" in _cantonal(_plan("", "art. 2 LOJM/BE"))
    # Without the forum, a bare abbreviation is federal: nothing Bernese.
    assert not any(
        entry.startswith("BE 161.1 2 ")
        for entry in _cantonal(_plan("", "art. 2 LOJM"))
    )


def test_the_forum_s_court_is_searched_in_its_law() -> None:
    entries = _cantonal(_plan("BE", "art. 336 CO"))
    assert "BE 161.1 50 ['I2']" in entries
    assert _cantonal(_plan("", "art. 336 CO")) == []
