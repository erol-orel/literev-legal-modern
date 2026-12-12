"""The Geneva statute store and the store combining federal and Geneva law."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import pytest

from lr_contracts import StatutePort
from lr_fedlex import (
    CombinedStatuteStore,
    ElasticsearchStatuteStore,
    GenevaAct,
    GenevaStatuteStore,
    StatuteIndexError,
    geneva_article_document,
    geneva_catalogue,
    parse_silgeneve_act,
)

FIXTURES = Path(__file__).parent / "fixtures"


def geneva_documents(name: str) -> list[dict[str, Any]]:
    parsed = parse_silgeneve_act(
        (FIXTURES / f"silgeneve_{name}_html.txt").read_bytes()
    )
    act = geneva_catalogue().by_number(parsed.sr)
    assert act is not None
    return [
        geneva_article_document(act, article, version_date=parsed.version_date)
        for article in parsed.articles
    ]


@pytest.fixture(scope="module")
def documents() -> list[dict[str, Any]]:
    return [*geneva_documents("lpa"), *geneva_documents("lrec")]


@pytest.fixture
def geneva(
    make_es: Callable[..., Any], documents: list[dict[str, Any]]
) -> GenevaStatuteStore:
    return GenevaStatuteStore(make_es(documents))


@pytest.fixture
def combined(
    make_es: Callable[..., Any],
    statute_documents: list[dict[str, Any]],
    geneva: GenevaStatuteStore,
) -> CombinedStatuteStore:
    return CombinedStatuteStore(
        ElasticsearchStatuteStore(make_es(statute_documents)), geneva
    )


def test_stores_implement_the_statute_port(
    geneva: GenevaStatuteStore, combined: CombinedStatuteStore
) -> None:
    assert isinstance(geneva, StatutePort)
    assert isinstance(combined, StatutePort)


@pytest.mark.parametrize(
    "act", ["E 5 10", "rsGE E 5 10", "LPA", "lpa", "LPA/GE", "LPA GE"]
)
def test_geneva_get_by_number_or_abbreviation(
    geneva: GenevaStatuteStore, act: str
) -> None:
    article = geneva.get(act, "62", lang="de")
    assert article is not None
    assert (article.sr, article.act_abbr, article.article, article.lang) == (
        "E 5 10",
        "LPA",
        "62",
        "fr",
    )
    assert article.canton == "GE"
    assert article.heading == "Délai de recours"
    assert article.url == "https://silgeneve.ch/legis/data/rsg_e5_10.htm"
    assert article.paragraphs[0].letters[0][0] == "a"


def test_geneva_get_refuses_another_canton_and_missing_articles(
    geneva: GenevaStatuteStore,
) -> None:
    assert geneva.get("LPA/VD", "62", lang="fr") is None
    assert geneva.get("LPA", "999", lang="fr") is None
    assert geneva.get("LXYZ", "1", lang="fr") is None
    assert geneva.get("", "1", lang="fr") is None


def test_geneva_get_by_an_abbreviation_the_catalogue_lacks(
    make_es: Callable[..., Any],
) -> None:
    act = GenevaAct("K 1 03", "LS", "Loi sur la santé")
    parsed = parse_silgeneve_act(
        (FIXTURES / "silgeneve_lrec_html.txt").read_bytes()
    )
    document = geneva_article_document(
        act, parsed.articles[0], version_date="2025-01-01"
    )
    store = GenevaStatuteStore(make_es([document]))
    found = store.get("LS", "1", lang="fr")
    assert found is not None and found.sr == "K 1 03" and found.canton == "GE"


def test_geneva_search_is_french_and_cantonal(
    geneva: GenevaStatuteStore,
) -> None:
    results = geneva.search("délai de recours", lang="de", size=3)
    assert results and results[0].sr == "E 5 10"
    assert all(article.canton == "GE" for article in results)


def test_missing_geneva_index_is_an_error(
    make_es: Callable[..., Any],
) -> None:
    store = GenevaStatuteStore(make_es(missing=True))
    with pytest.raises(StatuteIndexError):
        store.get("E 5 10", "62", lang="fr")


def test_combined_get_routes_geneva_designations(
    combined: CombinedStatuteStore,
) -> None:
    federal = combined.get("CPP", "429", lang="fr")
    assert (
        federal is not None and federal.sr == "312.0" and federal.canton == ""
    )
    local = combined.get("LPA/GE", "62", lang="fr")
    assert local is not None and local.sr == "E 5 10" and local.canton == "GE"
    assert combined.get("E 5 10", "62", lang="fr") == local
    # A bare abbreviation is federal: the withheld LPA finds nothing.
    assert combined.get("LPA", "62", lang="fr") is None


def test_combined_get_without_geneva_store(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    store = CombinedStatuteStore(
        ElasticsearchStatuteStore(make_es(statute_documents))
    )
    assert store.get("LPA/GE", "62", lang="fr") is None
    assert store.search("détention", lang="fr", canton="GE")


def test_combined_search_adds_the_canton_after_the_federal_articles(
    combined: CombinedStatuteStore,
) -> None:
    federal = combined.search("indemnité", lang="fr", size=4)
    assert federal and all(article.canton == "" for article in federal)
    mixed = combined.search("indemnité", lang="fr", size=4, canton="ge")
    # Every federal result stays, in its order; at most 2 Geneva follow.
    assert mixed[: len(federal)] == federal
    added = mixed[len(federal) :]
    assert 1 <= len(added) <= 2
    assert all(article.canton == "GE" for article in added)


def test_combined_search_survives_a_failing_geneva_index(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    store = CombinedStatuteStore(
        ElasticsearchStatuteStore(make_es(statute_documents)),
        GenevaStatuteStore(make_es(missing=True)),
    )
    results = store.search("indemnité", lang="fr", size=3, canton="GE")
    assert results and all(article.canton == "" for article in results)
