"""Tests of the gold-decision probe (``libs.research.gold_probe``).

The probe runs the case-law adapter's own sub-searches restricted to one
decision; these tests check it on a disposable Elasticsearch
(``TEST_ES_URL``, never ``ES_HOST_URL``): where a decision ranks, and which
clause excludes it when it does not match.
"""

from __future__ import annotations

import os

from collections.abc import Iterator
from unittest.mock import patch

import pytest

from elasticsearch import Elasticsearch

from literev.libs.research import case_law, decision_links, gold_probe
from literev.libs.research.gold_probe import (
    GoldProbe,
    IndexedDecision,
    needed_words,
    outscoring,
    restricted,
)
from literev.libs.sources import SourceInfo
from lr_research.case_law import INTERNATIONAL_SOURCES, Search

ATF, BGER, GE = "test_gold_atf", "test_gold_bger", "test_gold_ge"
REGISTRY = (
    SourceInfo(BGER, "Tribunal fédéral", "federal", "CH"),
    SourceInfo(ATF, "ATF", "federal", "CH"),
    SourceInfo(GE, "Chambre pénale d'appel et de révision", "cantonal", "GE"),
)
DETENTION = "tort moral détention injustifiée"
DOCUMENTS: dict[str, dict[str, dict[str, object]]] = {
    ATF: {
        "ATF_143_IV_339": {
            "citation": "ATF 143 IV 339",
            "dockets": ["6B_478/2016"],
            "language": "fr",
            "decision_date": "2017-06-08",
            "title": "Tort moral pour privation de liberté",
            "document_text": "Le tort moral pour une détention injustifiée "
            "est de 200 francs par jour.",
        },
        "ATF_142_IV_237": {
            "citation": "BGE 142 IV 237",
            "language": "de",
            "decision_date": "2016-05-01",
            "document_text": "Genugtuung für Untersuchungshaft: 200 Franken "
            "pro Tag.",
        },
    },
    BGER: {
        "CH_BGer_6B_478_2016": {
            "citation": "6B_478/2016",
            "language": "fr",
            "decision_date": "2017-06-08",
            "document_text": "Tort moral, détention injustifiée, indemnité.",
        },
        "CH_BGer_6B_9_2019": {
            "citation": "6B_9/2019",
            "language": "fr",
            "decision_date": "2019-03-01",
            "document_text": "Art. 429 CPP : tort moral, indemnité.",
        },
        **{
            f"CH_BGer_6B_{n}_2020": {
                "citation": f"6B_{n}/2020",
                "language": "fr",
                "title": "Tort moral et détention injustifiée",
                "document_text": f"{DETENTION}. " * (n + 2),
            }
            for n in range(2)
        },
    },
    GE: {
        "AARP_318_2021": {
            "citation": "AARP/318/2021",
            "language": "fr",
            "decision_date": "2021-09-01",
            "document_text": "Le montant journalier du tort moral est "
            "réduit pour un prévenu domicilié à l'étranger.",
        },
    },
}


@pytest.fixture(autouse=True)
def registry() -> Iterator[None]:
    by_key = {source.key: source for source in REGISTRY}
    with (
        patch.object(case_law, "SOURCES", REGISTRY),
        patch.object(case_law, "source_info", by_key.get),
        patch.object(decision_links, "source_info", by_key.get),
        patch.object(gold_probe, "SOURCES", REGISTRY),
    ):
        yield


@pytest.fixture(scope="module")
def es() -> Iterator[Elasticsearch]:
    """The disposable cluster with the test indexes, or a skip."""
    from lr_search import case_law_index_body

    url = os.environ.get("TEST_ES_URL", "")
    if not url:
        pytest.skip("TEST_ES_URL is not set")
    client = Elasticsearch(url, request_timeout=10)
    if not client.ping():
        pytest.skip(f"No Elasticsearch at {url}")
    try:
        for index, documents in DOCUMENTS.items():
            client.indices.delete(index=index, ignore_unavailable=True)
            client.indices.create(index=index, **case_law_index_body())
            for record_key, document in documents.items():
                client.index(
                    index=index,
                    id=record_key,
                    document={"record_key": record_key, **document},
                )
            client.indices.refresh(index=index)
        yield client
    finally:
        for index in DOCUMENTS:
            client.indices.delete(index=index, ignore_unavailable=True)


def _probe(es: Elasticsearch) -> GoldProbe:
    return GoldProbe(es, case_law.ElasticsearchCaseLawSearch(es))


def _rule(query: str, language: str = "fr") -> Search:
    return Search(language, query, None, ("I1",), False)


def _decision(
    index: str, record_key: str, level: str = "federal"
) -> IndexedDecision:
    document = DOCUMENTS[index][record_key]
    return IndexedDecision(
        source=index,
        level=level,
        index=index,
        doc_id=record_key,
        record_key=record_key,
        language=str(document["language"]),
        date=str(document.get("decision_date", "")),
        citation=str(document["citation"]),
    )


def test_most_terms_rounds_down_and_needs_one() -> None:
    assert needed_words(7, "75%") == 5
    assert needed_words(4, "75%") == 3
    assert needed_words(1, "75%") == 1
    assert needed_words(8, "60%") == 4
    assert needed_words(7, "") == 1
    assert needed_words(7, "3") == 3
    assert needed_words(2, "3") == 2


def test_the_bodies_restrict_and_count_without_changing_the_query() -> None:
    body = case_law.build_search_body(DETENTION, languages=["fr"])
    decision = _decision(ATF, "ATF_143_IV_339")

    only = restricted(body, decision)
    above = outscoring(body, 2.0)

    assert only["query"]["bool"]["must"] == [body["query"]]
    assert {"ids": {"values": ["ATF_143_IV_339"]}} in only["query"]["bool"][
        "filter"
    ]
    assert "highlight" not in only and "highlight" not in above
    assert above["query"] == body["query"]
    assert above["min_score"] > 2.0 and above["track_total_hits"] is True


def test_a_decision_is_located_by_citation_and_docket(
    es: Elasticsearch,
) -> None:
    probe = _probe(es)

    [atf] = probe.locate("atf:143:IV:339", "ATF 143 IV 339")
    docket = probe.locate("docket:6B:478:2016", "6B_478/2016")
    [german] = probe.locate("atf:142:IV:237", "ATF 142 IV 237")

    assert (atf.source, atf.record_key, atf.level) == (
        ATF,
        "ATF_143_IV_339",
        "federal",
    )
    assert (atf.language, atf.date, atf.index) == ("fr", "2017-06-08", ATF)
    # The docket's own judgment and the ATF published from it.
    assert {d.record_key for d in docket} == {
        "CH_BGer_6B_478_2016",
        "ATF_143_IV_339",
    }
    # An ATF cited in French is found under its German citation.
    assert (german.record_key, german.language) == ("ATF_142_IV_237", "de")
    assert probe.locate("atf:150:I:1", "ATF 150 I 1") == []
    assert probe.locate("cant:ACJC20251388", "ACJC/1388/2025") == []


def test_the_rank_is_the_one_of_the_level_search(es: Elasticsearch) -> None:
    probe = _probe(es)
    decision = _decision(BGER, "CH_BGer_6B_478_2016")
    search = _rule(DETENTION)

    [result] = probe.probe(decision, [search])

    [(_level, header, body)] = [
        entry
        for entry in case_law.ElasticsearchCaseLawSearch(es).level_searches(
            DETENTION, languages=("fr",), size=20, require_most_terms=True
        )
        if entry[0] == "federal"
    ]
    hits = es.search(
        index=header["index"],
        body=body,
        search_type=header["search_type"],
    )["hits"]["hits"]
    expected = 1 + [hit["_id"] for hit in hits].index("CH_BGer_6B_478_2016")
    assert result.in_scope and result.rank == expected
    assert expected > 1


def test_the_failing_clause_is_named(es: Elasticsearch) -> None:
    probe = _probe(es)
    atf = _decision(ATF, "ATF_143_IV_339")
    german = _decision(ATF, "ATF_142_IV_237")
    # 4 of 9 words: a long query without an article and act needs 75 %
    # of them, 6.
    wordy = _rule(f"{DETENTION} prostitution perte gain nuit contrat")

    (too_many,) = probe.probe(atf, [wordy])
    (filtered,) = probe.probe(german, [_rule("Genugtuung Untersuchungshaft")])

    assert too_many.rank is None and too_many.lenient
    assert too_many.words == [
        "tort",
        "moral",
        "détention",
        "injustifiée",
        "prostitution",
        "perte",
        "gain",
        "nuit",
        "contrat",
    ]
    assert too_many.missing == [
        "prostitution",
        "perte",
        "gain",
        "nuit",
        "contrat",
    ]
    assert too_many.needed == 6
    # Tagged German: only the French language filter excludes it.
    assert filtered.rank is None and filtered.unfiltered
    assert not filtered.lenient


def test_a_long_query_needs_the_looser_share_with_its_article(
    es: Elasticsearch,
) -> None:
    probe = _probe(es)
    query = _rule(f"429 CPP {DETENTION} prostitution")

    (found,) = probe.probe(_decision(BGER, "CH_BGer_6B_9_2019"), [query])
    (without,) = probe.probe(_decision(ATF, "ATF_143_IV_339"), [query])

    # 4 of 7 words: enough at 60 % with the article and act, not without.
    assert found.rank is not None
    assert without.rank is None and without.needed == 5


def test_a_long_query_needs_fewer_words_with_its_article(
    es: Elasticsearch,
) -> None:
    probe = _probe(es)
    query = _rule(f"429 CPP {DETENTION} prostitution perte gain nuit")

    (anchored,) = probe.probe(_decision(BGER, "CH_BGer_6B_9_2019"), [query])
    (without,) = probe.probe(_decision(ATF, "ATF_143_IV_339"), [query])

    # 10 words: 7 (75 %) without the article and act, 6 (60 %) with them;
    # each decision holds 4.
    assert anchored.rank is None and anchored.needed == 6
    assert len(anchored.present) == 4
    assert without.rank is None and without.needed == 7
    assert len(without.present) == 4


def test_the_needed_words_follow_an_override_of_the_share(
    es: Elasticsearch,
) -> None:
    query = _rule(f"429 CPP {DETENTION} prostitution perte gain nuit")

    # As scripts/diagnose_gold.py --set does: a search asking for 60 % of
    # the words has no looser match left, with or without the article.
    with patch.object(case_law, "KEYWORD_MINIMUM_SHOULD_MATCH", "60%"):
        (without,) = _probe(es).probe(
            _decision(ATF, "ATF_143_IV_339"), [query]
        )

    assert without.rank is None and without.needed == 6


def test_searches_out_of_the_decision_scope_are_marked(
    es: Elasticsearch,
) -> None:
    probe = _probe(es)
    forum = Search(
        "fr",
        "montant journalier tort moral",
        None,
        ("I1",),
        False,
        kind="forum",
        cantons=("GE",),
    )
    echr = Search(
        "en",
        "detention compensation",
        tuple(INTERNATIONAL_SOURCES),
        ("I1",),
        False,
    )

    federal = probe.probe(_decision(ATF, "ATF_143_IV_339"), [forum, echr])
    local, _ = probe.probe(
        _decision(GE, "AARP_318_2021", level="cantonal"), [forum, echr]
    )

    assert [p.in_scope for p in federal] == [False, False]
    assert local.in_scope and local.rank == 1
