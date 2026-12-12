"""The shared citation table against every use the engine makes of it:
parsing planner references, finding citations in prose, and verification,
which must keep a correct citation and remove one of another act."""

from __future__ import annotations

from typing import Any

import pytest

from citation_cases import CASES, CitationCase

from lr_contracts.research import StatuteArticle
from lr_fedlex import extract_references, geneva_catalogue
from lr_fedlex import parse_reference as fedlex_parse_reference
from lr_fedlex.catalogue import find_act
from lr_research.references import find_references, parse_references
from lr_research.verifying import (
    Grounds,
    SourceIndex,
    StatuteSource,
    VerificationInput,
    verify_memo,
)

IDS = [case.text for case in CASES]
_KEYWORD = ("art", "Art")


def _parsed(text: str) -> tuple[tuple[str, str, str, str, bool], ...]:
    return tuple(
        (r.act, r.article, r.paragraph, r.letter, r.implied)
        for r in parse_references(text)
    )


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_planner_references_are_parsed(case: CitationCase) -> None:
    assert _parsed(case.text) == case.articles


@pytest.mark.parametrize(
    "case",
    [c for c in CASES if c.native],
    ids=[c.text for c in CASES if c.native],
)
def test_lr_fedlex_is_the_grammar(case: CitationCase) -> None:
    """The engine reads these exactly as lr_fedlex does: no second grammar."""
    references = extract_references(case.text)
    first = references[0] if references else fedlex_parse_reference(case.text)
    assert first is not None
    act, article = case.articles[0][0], case.articles[0][1]
    known = find_act(act)
    if first.cantonal_sr is not None:
        geneva = geneva_catalogue().by_number(first.cantonal_sr)
        assert geneva is not None and geneva.abbreviation == act
    elif known is not None:
        assert first.sr == known.sr
    else:
        assert first.act == act and first.sr is None
    assert first.article == article


@pytest.mark.parametrize(
    "case",
    [c for c in CASES if c.text.startswith(_KEYWORD)],
    ids=[c.text for c in CASES if c.text.startswith(_KEYWORD)],
)
def test_citations_are_found_in_prose(case: CitationCase) -> None:
    prose = f"Selon l'{case.text}, la demande est fondée [L1]."
    found = find_references(prose)
    # "Art. 337c Abs. 1 i.V.m. Art. 337 OR": two citations, each with its
    # own "Art.", of the same act.
    assert prose[found[0].start : found[-1].end] == case.text
    assert all(prose[f.start : f.end] == f.text for f in found)
    assert (
        tuple(
            (r.act, r.article, r.paragraph, r.letter, r.implied)
            for f in found
            for r in f.references
        )
        == case.articles
    )


def _statute(act: str, article: str, source_id: str) -> StatuteSource:
    known = find_act(act)
    assert known is not None
    return StatuteSource(
        source_id,
        StatuteArticle(
            sr=known.sr,
            act_abbr=known.abbreviation("fr"),
            act_title=known.title("fr"),
            lang="fr",
            article=article,
            heading="",
            text="Texte de l'article (test).",
            url="",
        ),
    )


def _verify(text: str, statutes: list[StatuteSource]) -> dict[str, Any]:
    memo: dict[str, Any] = {
        "title": "",
        "short_answer": text,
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
        "case_law": [],
    }
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            index=SourceIndex([], statutes),
            issue_status={},
            grounds=Grounds(
                money=frozenset(), days=frozenset(), question=frozenset()
            ),
            warnings=[],
        ),
    )
    return memo


CATALOGUE_CASES = [
    case for case in CASES if all(find_act(a[0]) for a in case.articles)
]


@pytest.mark.parametrize(
    "case", CATALOGUE_CASES, ids=[c.text for c in CATALOGUE_CASES]
)
def test_verification_keeps_a_correct_citation(case: CitationCase) -> None:
    """Real-data regression: « Art. 429 bis 431 StPO » was deleted although
    the three articles had been retrieved; an article inside a cited range
    need not be retrieved at all."""
    articles: list[tuple[str, str]] = []
    for act, article, _, _, implied in case.articles:
        if not implied and (act, article) not in articles:
            articles.append((act, article))
    statutes = [
        _statute(act, article, f"L{number}")
        for number, (act, article) in enumerate(articles, start=1)
    ]
    sentence = f"Le droit découle de l'{case.text} [L1]."
    memo = _verify(sentence, statutes)
    assert case.text in memo["short_answer"]
    warnings = memo["verification"]["warnings"]
    assert not any(case.text in warning for warning in warnings)


UNKNOWN_CASES = [
    case for case in CASES if not all(find_act(a[0]) for a in case.articles)
]


@pytest.mark.parametrize(
    "case", UNKNOWN_CASES, ids=[c.text for c in UNKNOWN_CASES]
)
def test_verification_never_takes_another_act_for_a_retrieved_one(
    case: CitationCase,
) -> None:
    """« art. 6 de la Convention de Lugano » is not art. 6 CEDH, and a
    cantonal constitution or an act outside the catalogue is not the
    federal act retrieved under the same number."""
    article = case.articles[0][1]
    statutes = [
        _statute(act, article, f"L{number}")
        for number, act in enumerate(("CEDH", "Cst.", "CPP"), start=1)
    ]
    sentence = f"Le droit découle de l'{case.text} [L1]."
    memo = _verify(sentence, statutes)
    assert case.text not in memo["short_answer"]


def test_review_finding_a_range_is_not_an_article_bis() -> None:
    """Whole-branch review: with art. 429, 430 and 431 CPP retrieved, this
    sentence was deleted because "429 bis" was read as article 429bis."""
    sentence = (
        "Die Entschädigung richtet sich nach Art. 429 bis 431 StPO [L1]."
    )
    statutes = [
        _statute("CPP", article, f"L{number}")
        for number, article in enumerate(("429", "430", "431"), start=1)
    ]
    memo = _verify(sentence, statutes)
    # (The memo has no decision, so the engine's statement comes first.)
    assert memo["short_answer"].endswith("\n\n" + sentence)
    assert memo["verification"]["warnings"] == []
