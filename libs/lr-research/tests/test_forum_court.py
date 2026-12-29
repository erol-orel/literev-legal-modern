"""The forum canton's court for the claim (``procedure.forum_court_queries``,
``statutes._forum_court_articles``).

Research 217 (an abusive dismissal in Geneva) wrote « autorité compétente à
déterminer »: the planner listed no Geneva act, and the searches kept only
the acts it listed. The forum's articles on its competent court are now
searched for the area of the claim, whatever the canton.
"""

from __future__ import annotations

import pytest

from research_fixtures import FakeStatutes

from lr_contracts.research import StatuteArticle
from lr_research.model import Plan, PlannedBasis, PlannedIssue
from lr_research.procedure import (
    add_procedural_bases,
    forum_act_queries,
    forum_court_queries,
)
from lr_research.references import (
    find_references,
    format_label,
    same_cantonal_act,
)
from lr_research.statutes import _ADMINISTRATIVE_ACT_RE, resolve_statutes
from lr_research.text import fold
from lr_research.writing import _next_steps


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


def _zurich(
    article: str, heading: str, act: str = "Verwaltungsrechtspflegegesetz"
) -> StatuteArticle:
    return StatuteArticle(
        sr="ZH 175.2" if act.startswith("Verw") else "ZH 720.1",
        act_abbr="VRG" if act.startswith("Verw") else "BeiG",
        act_title=act,
        lang="de",
        article=article,
        heading=heading,
        text=f"{heading}: Rekurs, Beschwerde, Rekursinstanz, aufschiebende "
        "Wirkung, innert 30 Tagen.",
        url="",
        canton="ZH",
    )


def _permit_plan(forum: str, basis: str) -> Plan:
    plan = Plan(
        language="de",
        title="",
        facts="Das Migrationsamt kündigt den Widerruf der Bewilligung an.",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue(
                "I1",
                "Ist der Widerruf zulässig?",
                bases=[PlannedBasis(basis, "")],
            )
        ],
        procedure=[],
        evidence=[],
        forum_canton=forum,
    )
    add_procedural_bases(plan)
    return plan


def _act_entries(plan: Plan) -> list[str]:
    result = resolve_statutes(
        plan,
        FakeStatutes(
            [
                _zurich("54", "Aufschiebende Wirkung", "Gesetz über Vergaben"),
                _zurich("22", "Ort und Frist"),
                _zurich("19b", "Rekursinstanz"),
            ]
        ),
        languages=["de"],
        on_step=lambda done, total: None,
    )
    return [e.article.article for e in result.entries if e.article.canton]


def test_the_canton_s_administrative_procedure_act_is_read() -> None:
    # The time limit and the appeal authority come from the canton's general
    # act, never from a special one (public procurement).
    assert sorted(_act_entries(_permit_plan("ZH", "Art. 63 AIG"))) == [
        "19b",
        "22",
    ]


def test_an_authority_that_hears_no_claim_is_no_court() -> None:
    # Vaud: the Conseil d'Etat, « autorité compétente » to extend a lease
    # framework contract, came before the Tribunal des baux.
    council = _geneva(
        "1",
        "Autorité compétente",
        "Le Conseil d'Etat est l'autorité compétente pour déclarer la force "
        "obligatoire d'un contrat-cadre de travail des prud'hommes.",
    )
    result = resolve_statutes(
        _plan("GE"),
        FakeStatutes([council, FIRST_INSTANCE]),
        languages=["fr"],
        on_step=lambda done, total: None,
    )
    found = [e.article.article for e in result.entries if e.article.canton]
    assert found == ["110"]


def test_a_civil_claim_gets_no_administrative_act() -> None:
    plan = _permit_plan("ZH", "Art. 41 OR")
    assert forum_act_queries(plan, "de") == []
    assert len(forum_act_queries(_permit_plan("ZH", "Art. 63 AIG"), "de")) == 3


@pytest.mark.parametrize(
    "title",
    [
        "Verwaltungsrechtspflegegesetz (VRG)",
        "Gesetz über die Verfassungs- und Verwaltungsrechtspflege",
        "Loi sur la procédure administrative (LPA), du 18 mars 2025",
        "Code de procédure et de juridiction administrative",
        "Loi sur la procédure et la juridiction administratives",
        "Legge sulla procedura amministrativa",
    ],
)
def test_the_act_is_known_by_its_title_in_every_canton(title: str) -> None:
    assert _ADMINISTRATIVE_ACT_RE.search(fold(title))


def test_a_step_a_later_act_opens_comes_after_what_is_open_now() -> None:
    # Research 228: the revocation was only announced, and the memo first
    # advised to appeal against it.
    steps = _next_steps(
        [
            {
                "action": "Rekurs erheben",
                "deadline": "30 Tage",
                "forfeiture": True,
                "open_now": False,
            },
            {"action": "Akten einsehen"},
            {
                "action": "Stellungnahme einreichen",
                "deadline": "angesetzte Frist",
                "open_now": True,
            },
        ]
    )
    assert [step["action"] for step in steps] == [
        "Stellungnahme einreichen",
        "Akten einsehen",
        "Rekurs erheben",
    ]
    assert all("open_now" not in step for step in steps)


def test_the_zurich_paragraph_is_read_and_written_with_its_sign() -> None:
    # « § 22 VRG/ZH » was « nicht erkannt », and the sentences citing the
    # retrieved article under it were deleted.
    [found] = find_references("Der Rekurs folgt § 22 Abs. 1 VRG/ZH.")
    [reference] = found.references
    assert (reference.act, reference.article, reference.paragraph) == (
        "VRG/ZH",
        "22",
        "1",
    )
    assert format_label(_zurich("22", "Frist"), "1") == "§ 22 Abs. 1 VRG/ZH"
    # Without a canton, « § » stays a paragraph's sign.
    assert find_references("Nach § 47 des Urteils") == []
    [treaty] = find_references("art. 5 § 1 CEDH")
    assert treaty.references[0].paragraph == "1"


@pytest.mark.parametrize(
    ("written", "abbreviation", "canton", "same"),
    [
        ("VRG/ZH", "VRG", "ZH", True),
        ("VRG", "VRG", "ZH", True),
        ("VRG/LU", "VRG", "ZH", False),
        ("LJB/VD", "LJB", "VD", True),
        ("LPA/GE", "LPA", "GE", True),
        ("LPA-VD", "LPA-VD", "VD", True),
    ],
)
def test_an_act_is_matched_with_its_canton(
    written: str, abbreviation: str, canton: str, same: bool
) -> None:
    assert same_cantonal_act(written, abbreviation, canton) is same


def test_a_short_deadline_holds_no_source_marker() -> None:
    [step] = _next_steps(
        [{"action": "Opporsi", "deadline_short": "Dieci giorni [L1]"}]
    )
    assert step["deadline_short"] == "Dieci giorni"
