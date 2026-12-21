"""The query finding the decisions that cite one statute article.

The unit tests pin its shape; the Elasticsearch test runs it on two
temporary case-law indexes on ``TEST_ES_URL`` (never ``ES_HOST_URL``),
with passages trimmed from decisions of the corpus.
"""

from __future__ import annotations

import os
import uuid

from typing import Any

import pytest

from lr_search import (
    HIGHLIGHT_POST,
    HIGHLIGHT_PRE,
    article_citing_query,
    case_law_index_body,
    cited_by_body,
    split_highlight,
)

# The citation forms of art. 429 CPP (lr_fedlex.article_citation_forms).
ART_429: dict[str, Any] = {
    "articles": ["art. 429", "Artikel 429"],
    "acts": ["CPP", "StPO"],
    "paragraph_markers": ["al.", "Abs.", "cpv."],
    "paragraphs": ["1", "2", "3"],
    "letter_markers": ["let.", "lit.", "lett."],
    "letters": ["a", "b", "c"],
    "following": ["ss", "ff."],
    "cantonal_suffixes": ["vd", "zh"],
    "since": "2011-01-01",
}


def _rules(query: dict[str, Any]) -> dict[str, Any]:
    [intervals] = [
        clause["intervals"]["document_text"]
        for clause in query["bool"]["filter"]
        if "intervals" in clause
    ]
    return intervals


class TestArticleCitingQuery:
    def test_without_an_act_nothing_matches(self) -> None:
        assert article_citing_query(["art. 429"], []) == {"match_none": {}}
        assert article_citing_query([], ["CPP"]) == {"match_none": {}}

    def test_the_article_then_the_act_without_slop(self) -> None:
        query = article_citing_query(["art. 429"], ["CPP", "StPO"])
        [form] = _rules(query)["any_of"]["intervals"]
        assert form == {
            "all_of": {
                "ordered": True,
                "max_gaps": 0,
                "intervals": [
                    {
                        "any_of": {
                            "intervals": [
                                {
                                    "match": {
                                        "query": "art. 429",
                                        "ordered": True,
                                        "max_gaps": 0,
                                    }
                                }
                            ]
                        }
                    },
                    {
                        "any_of": {
                            "intervals": [
                                {
                                    "match": {
                                        "query": "CPP",
                                        "ordered": True,
                                        "max_gaps": 0,
                                    }
                                },
                                {
                                    "match": {
                                        "query": "StPO",
                                        "ordered": True,
                                        "max_gaps": 0,
                                    }
                                },
                            ]
                        }
                    },
                ],
            }
        }
        assert query["bool"]["filter"] == [
            {"intervals": {"document_text": _rules(query)}}
        ]

    def test_every_form(self) -> None:
        query = article_citing_query(**ART_429, bare_paragraphs=True)
        forms = _rules(query)["any_of"]["intervals"]
        # Bare, with a paragraph, with a paragraph and a letter, with a
        # paragraph without marker (§), with the following articles.
        assert [len(form["all_of"]["intervals"]) for form in forms] == [
            2,
            4,
            6,
            3,
            3,
        ]
        assert {"range": {"decision_date": {"gte": "2011-01-01"}}} in query[
            "bool"
        ]["filter"]

    def test_a_canton_after_the_act_is_filtered_on_each_form(self) -> None:
        query = article_citing_query(
            ["art. 36"], ["Cst.", "Cst. féd."], cantonal_suffixes=["vd", "ge"]
        )
        [form] = _rules(query)["any_of"]["intervals"]
        forms = form["all_of"]["intervals"][1]["any_of"]
        assert "filter" not in forms
        for rule, name in zip(forms["intervals"], ["Cst.", "Cst. féd."]):
            assert rule["match"]["query"] == name
            cantonal = rule["match"]["filter"]["not_contained_by"]["all_of"]
            assert cantonal["max_gaps"] == 0
            assert cantonal["ordered"] is True
            # The form itself, then a canton: not another form.
            own, canton = cantonal["intervals"]
            assert own == {
                "match": {"query": name, "ordered": True, "max_gaps": 0}
            }
            assert [
                rule["match"]["query"]
                for rule in canton["any_of"]["intervals"]
            ] == ["vd", "ge"]

    def test_excluded_indices(self) -> None:
        query = article_citing_query(
            ["art. 6"], ["CO", "OR"], excluded_indices=["echr"]
        )
        assert query["bool"]["must_not"] == [{"terms": {"_index": ["echr"]}}]
        assert (
            "must_not" not in article_citing_query(["art. 6"], ["CO"])["bool"]
        )

    def test_designation_outside_the_free_indices(self) -> None:
        query = article_citing_query(
            ["art. 34"],
            ["LPers"],
            designations=["RS 172.220.1", "Bundespersonalgesetz"],
            designation_free_indices=["bundesgericht", "atf"],
        )
        designation = query["bool"]["filter"][1]["bool"]
        assert designation == {
            "should": [
                {"terms": {"_index": ["bundesgericht", "atf"]}},
                {"match_phrase": {"document_text": "RS 172.220.1"}},
                {"match_phrase": {"document_text": "Bundespersonalgesetz"}},
            ],
            "minimum_should_match": 1,
        }


# (record key, decision date, text, cited)
DECISIONS: list[tuple[str, str, str, bool]] = [
    (
        "fr_letter",
        "2024-01-22",
        "Le grief est fondé, de sorte qu'une indemnité au sens de l'art. "
        "429 al. 1 let. c CPP d'un montant de 200 fr. lui est allouée.",
        True,
    ),
    (
        "de_letter",
        "2026-11-10",
        "Die Entschädigung richtet sich nach Art. 429 Abs. 1 lit. a StPO.",
        True,
    ),
    ("it_paragraph", "2019-10-02", "ex art. 429 cpv. 2 CPP", True),
    ("de_following", "2026-11-12", "nach den Artikel 429 ff. StPO.", True),
    (
        "both_cantonal_and_federal",
        "2015-03-01",
        "L'art. 429 CPP/VD ne s'applique pas; seul l'art. 429 CPP régit.",
        True,
    ),
    (
        "other_article",
        "2025-08-19",
        "Selon l'art. 42 CPP, les autorités",
        False,
    ),
    ("longer_number", "2020-01-01", "Selon l'art. 4290 CPP fictif", False),
    ("other_act", "2020-01-01", "Selon l'art. 429 CP fictif", False),
    ("unknown_paragraph", "2020-01-01", "art. 429 al. 9 CPP", False),
    ("cantonal_only", "2015-03-01", "Selon l'art. 429 CPP/VD", False),
    ("before_the_code", "2009-05-04", "Selon l'art. 429 CPP genevois", False),
    ("gap", "2020-01-01", "art. 429 du CPP", False),
]
# The forms of art. 36 of the federal Constitution, some of several words
# (lr_fedlex.article_citation_forms), and some cantonal suffixes.
ART_36_CST: dict[str, Any] = {
    "articles": ["art. 36", "Artikel 36"],
    "acts": ["Cst.", "BV", "Cost.", "Cst. féd.", "Cost. fed."],
    "cantonal_suffixes": ["ge", "vd", "ti", "zh", "vaudoise", "genevoise"],
}
# (record key, text, cites the federal article)
CONSTITUTION: list[tuple[str, str, bool]] = [
    (
        "cst",
        "La restriction respecte l'art. 36 Cst., dont les conditions",
        True,
    ),
    ("cst_fed", "au sens de l'art. 36 Cst. féd. et de la loi", True),
    ("bv", "Die Voraussetzungen von Art. 36 BV sind erfüllt.", True),
    ("cst_slash_ge", "Selon l'art. 36 Cst./GE, le Grand Conseil", False),
    ("cst_dash_ge", "Selon l'art. 36 Cst-GE, le Grand Conseil", False),
    ("cst_slash_vd", "Selon l'art. 36 Cst./VD, le Grand Conseil", False),
    ("cst_vaudoise", "Selon l'art. 36 Cst. vaudoise, le Grand Conseil", False),
    ("cst_ti", "selon l'art. 36 Cst. TI, le Grand Conseil", False),
    ("bv_zh", "nach Art. 36 BV-ZH ist der Kantonsrat", False),
]


@pytest.fixture
def es_indices() -> Any:
    """Two temporary case-law indexes on ``TEST_ES_URL``, or skip.

    Never ``ES_HOST_URL``: tests must not write into a shared cluster.
    """
    url = os.environ.get("TEST_ES_URL", "")
    if not url:
        pytest.skip("TEST_ES_URL is not set")
    from elasticsearch import Elasticsearch

    es = Elasticsearch(url, request_timeout=10)
    if not es.ping():
        pytest.skip(f"No Elasticsearch at {url}")
    prefix = f"test-article-citing-{uuid.uuid4().hex[:8]}"
    federal, cantonal = f"{prefix}-federal", f"{prefix}-cantonal"
    try:
        for name in (federal, cantonal):
            es.indices.create(index=name, **case_law_index_body())
        for key, date, text, _ in DECISIONS:
            es.index(
                index=cantonal,
                id=key,
                document={
                    "record_key": key,
                    "decision_date": date,
                    "document_text": text,
                },
            )
        for key, text, _ in CONSTITUTION:
            es.index(
                index=cantonal,
                id=key,
                document={
                    "record_key": key,
                    "decision_date": "2020-01-01",
                    "document_text": text,
                },
            )
        staff = "Selon l'art. 34 LPers, l'employeur résilie."
        for index in (federal, cantonal):
            es.index(
                index=index,
                id=f"staff-{index}",
                document={
                    "record_key": f"staff-{index}",
                    "decision_date": "2020-01-01",
                    "document_text": staff,
                },
            )
        es.index(
            index=cantonal,
            id="staff-designated",
            document={
                "record_key": "staff-designated",
                "decision_date": "2020-01-01",
                "document_text": staff + " (RS 172.220.1)",
            },
        )
        es.indices.refresh(index=f"{prefix}-*")
        yield es, federal, cantonal
    finally:
        es.indices.delete(index=[federal, cantonal], ignore_unavailable=True)


def _search(es: Any, indices: str, query: dict[str, Any]) -> dict[str, Any]:
    body = cited_by_body(query, source_fields=["record_key"], size=50)
    return es.search(index=indices, **body).body


def test_the_decisions_citing_the_article(es_indices: Any) -> None:
    es, _, cantonal = es_indices
    response = _search(es, cantonal, article_citing_query(**ART_429))

    found = {hit["_id"] for hit in response["hits"]["hits"]}
    assert found == {key for key, _, _, cited in DECISIONS if cited}
    assert response["hits"]["total"]["value"] == len(found)
    # Most recent first, each with its citation highlighted.
    dates = [hit["sort"][0] for hit in response["hits"]["hits"]]
    assert dates == sorted(dates, reverse=True)
    letter = next(
        hit for hit in response["hits"]["hits"] if hit["_id"] == "de_letter"
    )
    [fragment] = letter["highlight"]["document_text"]
    assert HIGHLIGHT_PRE in fragment and HIGHLIGHT_POST in fragment
    text, spans = split_highlight(fragment)
    # Its words are highlighted (not the dots between them).
    assert text[spans[0][0] : spans[-1][1]] == "Art. 429 Abs. 1 lit. a StPO"


def test_a_cantonal_constitution_is_not_the_federal_one(
    es_indices: Any,
) -> None:
    """« Cst./GE », « Cst. vaudoise », « BV-ZH »: not art. 36 Cst.

    The act has forms of several words (« Cst. féd. »): each is filtered
    on itself followed by a canton.
    """
    es, _, cantonal = es_indices
    response = _search(es, cantonal, article_citing_query(**ART_36_CST))
    found = {hit["_id"] for hit in response["hits"]["hits"]}
    assert found == {key for key, _, cited in CONSTITUTION if cited}


def test_a_generated_act_in_a_cantonal_decision_needs_its_designation(
    es_indices: Any,
) -> None:
    es, federal, cantonal = es_indices
    query = article_citing_query(
        ["art. 34"],
        ["LPers"],
        designations=["RS 172.220.1"],
        designation_free_indices=[federal],
    )
    response = _search(es, f"{federal},{cantonal}", query)
    assert {hit["_id"] for hit in response["hits"]["hits"]} == {
        f"staff-{federal}",
        "staff-designated",
    }
