"""Geneva statutes (rsGE) in the engine: the forum canton reads a bare
abbreviation as the Geneva act, the statutes stage asks the port for it by
its rsGE number, and the checks never take it for a federal act."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from research_fixtures import ART_429, FakeStatutes

from lr_contracts.research import CaseLawHit, StatuteArticle, StatuteParagraph
from lr_research.case_law import Search, merge_hits
from lr_research.memo import legal_basis_record
from lr_research.model import Plan, PlannedBasis, PlannedIssue, StatuteEntry
from lr_research.prompts import DETAIL_LEVELS, _statute_block
from lr_research.reading import _Evidence
from lr_research.references import (
    act_variants,
    find_references,
    format_label,
    parse_references,
    same_reference_act,
)
from lr_research.statutes import resolve_statutes
from lr_research.verifying import (
    DecisionSource,
    SourceIndex,
    StatuteSource,
    _statute_support,
)

# Art. 62 LPA (rsGE E 5 10), as the Geneva store returns it.
ART_62_LPA = StatuteArticle(
    sr="E 5 10",
    act_abbr="LPA",
    act_title="Loi sur la procédure administrative",
    lang="fr",
    article="62",
    heading="Délai de recours",
    text=(
        "1 Le délai de recours est de : a. 30 jours s'il s'agit d'une "
        "décision finale ou d'une décision en matière de compétence; b. 10 "
        "jours s'il s'agit d'une autre décision; c. 6 jours en matière de "
        "votations et d'élections; d. 30 jours s'il s'agit d'une loi "
        "constitutionnelle, d'une loi ou d'un règlement du Conseil d'Etat.\n"
        "2 Si la décision indique, par erreur, un délai supérieur au délai "
        "légal, le recours peut être formé jusqu'à l'expiration du délai "
        "indiqué."
    ),
    url="https://silgeneve.ch/legis/data/rsg_e5_10.htm",
    version_date="2025-06-01",
    paragraphs=(
        StatuteParagraph(
            "1",
            "Le délai de recours est de :",
            (
                (
                    "a",
                    "30 jours s'il s'agit d'une décision finale ou d'une "
                    "décision en matière de compétence;",
                ),
                ("b", "10 jours s'il s'agit d'une autre décision;"),
                ("c", "6 jours en matière de votations et d'élections;"),
                (
                    "d",
                    "30 jours s'il s'agit d'une loi constitutionnelle, "
                    "d'une loi ou d'un règlement du Conseil d'Etat.",
                ),
            ),
        ),
        StatuteParagraph(
            "2",
            "Si la décision indique, par erreur, un délai supérieur au délai "
            "légal, le recours peut être formé jusqu'à l'expiration du délai "
            "indiqué.",
        ),
    ),
    canton="GE",
)

# Art. 4 LREC (rsGE A 2 40), whose abbreviation no federal act has.
ART_4_LREC = StatuteArticle(
    sr="A 2 40",
    act_abbr="LREC",
    act_title="Loi sur la responsabilité de l'Etat et des communes",
    lang="fr",
    article="4",
    heading="Responsabilité",
    text=(
        "1 Les communes sont tenues de réparer le dommage résultant pour "
        "des tiers d'actes illicites commis soit intentionnellement, soit "
        "par négligence ou imprudence par leurs fonctionnaires ou agents "
        "dans l'accomplissement de leur travail."
    ),
    url="https://silgeneve.ch/legis/data/rsg_a2_40.htm",
    version_date="2018-05-01",
    canton="GE",
)


def _plan(*bases: str, forum: str) -> Plan:
    issue = PlannedIssue(
        "I1",
        "Délai de recours",
        bases=[PlannedBasis(basis, "") for basis in bases],
        queries={"fr": ["délai de recours décision finale"]},
    )
    return Plan("fr", "", "", [], [], [issue], [], [], forum_canton=forum)


def _resolve(port: FakeStatutes, *bases: str, forum: str) -> Any:
    return resolve_statutes(
        _plan(*bases, forum=forum),
        port,
        languages=["fr"],
        on_step=lambda done, total: None,
    )


def test_a_bare_abbreviation_is_the_geneva_act_in_a_geneva_research() -> None:
    [reference] = parse_references("art. 4 al. 1 LREC", "GE")
    assert (reference.act, reference.sr, reference.canton) == (
        "LREC",
        "A 2 40",
        "GE",
    )
    assert act_variants(reference) == ["A 2 40"]
    # Elsewhere it is an act outside the catalogue, as written.
    [elsewhere] = parse_references("art. 4 al. 1 LREC")
    assert (elsewhere.act, elsewhere.sr, elsewhere.canton) == ("LREC", "", "")


def test_a_curated_federal_act_stays_federal_in_geneva() -> None:
    [reference] = parse_references("art. 429 CPP", "GE")
    assert (reference.sr, reference.canton) == ("312.0", "")


def test_the_statutes_stage_asks_for_the_geneva_act_by_its_number() -> None:
    port = FakeStatutes([ART_429, ART_62_LPA, ART_4_LREC])

    result = _resolve(port, "art. 62 al. 1 let. a LPA", forum="GE")

    [entry] = [e for e in result.entries if e.from_plan]
    assert entry.article.canton == "GE"
    assert (entry.paragraph, entry.letter) == ("1", "a")
    assert ("E 5 10", "62", "fr") in port.get_calls
    assert set(port.search_cantons) == {"GE"}


def test_without_a_geneva_forum_the_geneva_act_is_not_asked_for() -> None:
    port = FakeStatutes([ART_429, ART_62_LPA, ART_4_LREC])

    result = _resolve(port, "art. 4 LREC", forum="VD")

    assert not [e for e in result.entries if e.from_plan]
    assert all(act != "A 2 40" for act, _, _ in port.get_calls)
    assert all(not entry.article.canton for entry in result.entries)


def test_geneva_labels_records_and_prompts_name_the_canton() -> None:
    entry = StatuteEntry(
        article=ART_62_LPA,
        paragraph="1",
        letter="a",
        relevance="Délai de recours",
        issues=["I1"],
        from_plan=True,
        id="L1",
    )
    assert format_label(ART_62_LPA, "1", "a") == "Art. 62 al. 1 let. a LPA/GE"
    record = legal_basis_record(entry)
    assert record["canton"] == "GE"
    assert record["sr"] == "E 5 10"
    assert record["url"].startswith("https://silgeneve.ch/")
    head = _statute_block(entry, 0, DETAIL_LEVELS[0])[0]
    assert "(rsGE E 5 10)" in head
    federal = replace(entry, article=ART_429, id="L2")
    assert legal_basis_record(federal)["canton"] == ""
    assert "(RS 312.0)" in _statute_block(federal, 0, DETAIL_LEVELS[0])[0]


def _supported(text: str, index: SourceIndex) -> bool:
    [found] = find_references(text, canton=index.canton)
    matched, unsupported = _statute_support(found, index, None)
    return bool(matched) and not unsupported


@pytest.mark.parametrize(
    ("text", "forum", "kept"),
    [
        ("art. 62 al. 1 LPA/GE", "", True),
        ("art. 62 al. 1 LPA-GE", "", True),
        ("art. 62 al. 1 LPA", "GE", True),
        # Written where the canton is not known, the abbreviation still
        # names only the act retrieved under it.
        ("art. 62 al. 1 LPA", "", True),
        # Another canton's act of the same name is not the Geneva act.
        ("art. 62 al. 1 LPA/VD", "", False),
        ("art. 62 al. 9 LPA/GE", "", False),
    ],
)
def test_the_memo_cites_a_retrieved_geneva_article(
    text: str, forum: str, kept: bool
) -> None:
    index = SourceIndex([], [StatuteSource("L1", ART_62_LPA)], forum)
    assert _supported(text, index) is kept


def test_a_geneva_citation_never_matches_a_federal_article() -> None:
    federal_62 = replace(ART_429, article="62")
    index = SourceIndex([], [StatuteSource("L1", federal_62)], "GE")
    assert not _supported("art. 62 al. 1 LPA/GE", index)
    # And the federal article is not backed by a Geneva citation.
    index = SourceIndex([], [StatuteSource("L1", ART_62_LPA)], "GE")
    assert not _supported("art. 62 CPP", index)


def _hit(level: str, canton: str, source: str) -> CaseLawHit:
    return CaseLawHit(
        source=source,
        record_key="K1",
        court="Chambre administrative",
        level=level,  # type: ignore[arg-type]
        citation="ATA/1/2024",
        decision_date="2024-01-01",
        language="fr",
        title="Arrêt",
        summary="",
        url="",
        score=1.0,
        canton=canton,
    )


GENEVA_TEXT = (
    "3. Selon l'art. 62 al. 1 let. a LPA, le délai de recours contre une "
    "décision finale est de trente jours."
)


def test_a_geneva_decision_backs_the_geneva_basis() -> None:
    [candidate] = merge_hits(
        [Search("fr", "délai de recours", None, ("I1",), False)],
        [[_hit("cantonal", "GE", "ge_ta")]],
    )
    evidence = _Evidence(GENEVA_TEXT, candidate)
    assert evidence.basis("art. 62 LPA") == "art. 62 LPA"
    assert evidence.basis("art. 62 LPA/GE") == "art. 62 LPA/GE"


def test_a_geneva_decision_supports_the_memo_citation() -> None:
    source = DecisionSource(
        id="S1",
        keys=frozenset({"cant:ATA/1/2024"}),
        text=GENEVA_TEXT,
        haystack="ata 1 2024",
        level="cantonal",
        canton="GE",
    )
    index = SourceIndex([source], [], "GE")
    [found] = find_references("art. 62 LPA", canton="GE")
    _, unsupported = _statute_support(found, index, "S1")
    assert unsupported is False
    # A federal act of another number is not the Geneva act it cites.
    [cpp] = find_references("art. 62 CPP", canton="GE")
    _, unsupported = _statute_support(cpp, index, "S1")
    assert unsupported is True
    [lpa] = parse_references("art. 62 LPA", "GE")
    [written] = parse_references("art. 62 LPA/GE")
    assert same_reference_act(lpa, written)
