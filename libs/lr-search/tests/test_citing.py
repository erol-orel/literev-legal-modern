"""Unit tests for the "Cité par" Elasticsearch bodies.

Pure dict builders: they pin the query shapes the application sends in one
``msearch``. The shapes were checked against an ES 8 cluster holding the
imported case law (phrase, intervals and ``_index`` term queries).
"""

from __future__ import annotations

from lr_search import (
    HIGHLIGHT_POST,
    HIGHLIGHT_PRE,
    MAX_CITING_WINDOW,
    appeal_candidates_body,
    cited_by_body,
    cited_by_count_body,
    citing_query,
    negative_treatment_body,
    published_version_body,
    published_version_filter,
    references_body,
    split_highlight,
)

FIELDS = ["record_key", "citation"]


class TestCitingQuery:
    def test_one_phrase_per_form(self) -> None:
        query = citing_query(["143 IV 339", "6B_478/2016"])
        assert query == {
            "bool": {
                "should": [
                    {"match_phrase": {"document_text": "143 IV 339"}},
                    {"match_phrase": {"document_text": "6B_478/2016"}},
                ],
                "minimum_should_match": 1,
            }
        }

    def test_leaves_the_decision_and_its_twins_out(self) -> None:
        published = published_version_filter(
            "6B_478/2016", ["atf"], "2017-06-08"
        )
        query = citing_query(
            ["6B_478/2016"],
            exclude_ids=["CH_BGer_006_6B-478-2016_2017-06-08"],
            own_references=["6B_478/2016"],
            published_version=published,
        )
        assert query["bool"]["must_not"] == [
            {"ids": {"values": ["CH_BGer_006_6B-478-2016_2017-06-08"]}},
            {"terms": {"citation.keyword": ["6B_478/2016"]}},
            {"terms": {"decision_type.keyword": ["6B_478/2016"]}},
            published,
        ]


class TestCitedByBody:
    def test_page_sorted_by_date_with_passages(self) -> None:
        query = citing_query(["143 IV 339"])
        body = cited_by_body(query, source_fields=FIELDS, offset=20, size=20)
        assert body["from"] == 20
        assert body["size"] == 20
        assert body["track_total_hits"] is True
        assert body["query"] is query
        assert body["_source"] == FIELDS
        assert body["sort"][0]["decision_date"]["order"] == "desc"
        assert body["sort"][0]["decision_date"]["missing"] == "_last"
        highlight = body["highlight"]
        assert highlight["pre_tags"] == [HIGHLIGHT_PRE]
        assert highlight["post_tags"] == [HIGHLIGHT_POST]
        assert highlight["fields"]["document_text"]["fragment_size"] == 300

    def test_paging_stays_inside_the_window(self) -> None:
        body = cited_by_body(
            citing_query(["x1"]), source_fields=FIELDS, offset=5000, size=50
        )
        assert body["from"] == MAX_CITING_WINDOW
        assert body["size"] == 0
        body = cited_by_body(
            citing_query(["x1"]), source_fields=FIELDS, offset=990, size=50
        )
        assert body["from"] + body["size"] == MAX_CITING_WINDOW


def test_count_body() -> None:
    query = citing_query(["143 IV 339"])
    assert cited_by_count_body(query) == {
        "size": 0,
        "track_total_hits": True,
        "query": query,
    }


class TestNegativeTreatmentBody:
    def test_cue_near_a_phrase_with_the_same_exclusions(self) -> None:
        query = citing_query(["143 IV 339"], own_references=["ATF 143 IV 339"])
        body = negative_treatment_body(
            ["143 IV 339"],
            ["überholt", "jurisprudence antérieure"],
            query=query,
            source_fields=FIELDS,
        )
        near = body["query"]["bool"]["filter"][0]["intervals"]["document_text"]
        assert near["all_of"]["ordered"] is False
        # Wide enough for a cue in the next sentence; filtered in Python.
        assert near["all_of"]["max_gaps"] == 60
        assert body["size"] == 30
        phrases, cues = near["all_of"]["intervals"]
        assert phrases["any_of"]["intervals"] == [
            {
                "match": {
                    "query": "143 IV 339",
                    "ordered": True,
                    "max_gaps": 0,
                }
            }
        ]
        assert [i["match"]["query"] for i in cues["any_of"]["intervals"]] == [
            "überholt",
            "jurisprudence antérieure",
        ]
        assert body["query"]["bool"]["must_not"] == query["bool"]["must_not"]
        # The full text, to classify the citation in its sentence.
        assert body["_source"] == [*FIELDS, "document_text"]
        assert "highlight" not in body

    def test_no_exclusions(self) -> None:
        body = negative_treatment_body(
            ["143 IV 339"],
            ["kritisiert"],
            query=citing_query(["143 IV 339"]),
            source_fields=FIELDS,
        )
        assert "must_not" not in body["query"]["bool"]


def test_appeal_candidates_body() -> None:
    query = citing_query(["ARMP.2023.167"], exclude_ids=["NE_1"])
    body = appeal_candidates_body(
        ["ARMP.2023.167"],
        nouns=["recours", "Beschwerde"],
        prepositions=["contre", "gegen"],
        query=query,
        decision_date="2024-01-22",
        source_fields=FIELDS,
    )
    named, later = body["query"]["bool"]["filter"]
    outer = named["intervals"]["document_text"]["all_of"]
    assert outer["ordered"] is True
    clause, phrase = outer["intervals"]
    assert clause["all_of"]["ordered"] is True
    assert clause["all_of"]["max_gaps"] == 4
    nouns, prepositions = clause["all_of"]["intervals"]
    assert [i["match"]["query"] for i in nouns["any_of"]["intervals"]] == [
        "recours",
        "Beschwerde",
    ]
    assert [
        i["match"]["query"] for i in prepositions["any_of"]["intervals"]
    ] == ["contre", "gegen"]
    assert phrase["any_of"]["intervals"][0]["match"]["query"] == (
        "ARMP.2023.167"
    )
    assert later == {"range": {"decision_date": {"gte": "2024-01-22"}}}
    assert body["query"]["bool"]["must_not"] == query["bool"]["must_not"]
    assert body["sort"][0]["decision_date"]["order"] == "asc"
    assert body["_source"] == [*FIELDS, "document_text"]
    assert body["size"] == 5


class TestPublishedVersion:
    def test_by_dockets_field_or_by_date_and_text(self) -> None:
        published = published_version_filter(
            "6B_478/2016", ["atf", "atf_avant_1954"], "2017-06-08"
        )
        assert published["bool"]["filter"] == [
            {"terms": {"_index": ["atf", "atf_avant_1954"]}}
        ]
        by_field, by_text = published["bool"]["should"]
        assert by_field == {"match_phrase": {"dockets": "6B_478/2016"}}
        # Without a dockets field: the same day and the docket in the text,
        # not every leading decision of that day.
        assert by_text["bool"]["filter"] == [
            {"term": {"decision_date": "2017-06-08"}},
            {"match_phrase": {"document_text": "6B_478/2016"}},
        ]
        assert by_text["bool"]["must_not"] == [
            {"exists": {"field": "dockets"}}
        ]
        assert published["bool"]["minimum_should_match"] == 1

    def test_body(self) -> None:
        body = published_version_body(
            "6B_478/2016",
            indices=["atf"],
            decision_date="2017-06-08",
            source_fields=FIELDS,
        )
        assert body["size"] == 1
        assert body["query"] == published_version_filter(
            "6B_478/2016", ["atf"], "2017-06-08"
        )


def test_references_body() -> None:
    body = references_body(
        ["ATF 143 IV 339", "6B_478/2016"], source_fields=FIELDS, size=40
    )
    assert body["size"] == 40
    assert body["query"]["bool"]["should"] == [
        {"terms": {"citation.keyword": ["ATF 143 IV 339", "6B_478/2016"]}},
        {
            "terms": {
                "decision_type.keyword": ["ATF 143 IV 339", "6B_478/2016"]
            }
        },
    ]


class TestSplitHighlight:
    def test_merges_the_words_of_one_phrase(self) -> None:
        fragment = (
            f"(BGE   {HIGHLIGHT_PRE}143{HIGHLIGHT_POST} "
            f"{HIGHLIGHT_PRE}IV{HIGHLIGHT_POST} "
            f"{HIGHLIGHT_PRE}339{HIGHLIGHT_POST} E. 3.1)"
        )
        plain, spans = split_highlight(fragment)
        assert plain == "(BGE   143 IV 339 E. 3.1)"
        assert spans == [(7, 17)]
        assert plain[7:17] == "143 IV 339"

    def test_separate_highlights_stay_apart(self) -> None:
        fragment = (
            f"{HIGHLIGHT_PRE}Selon{HIGHLIGHT_POST} la jurisprudence "
            f"(ATF {HIGHLIGHT_PRE}143{HIGHLIGHT_POST})"
        )
        plain, spans = split_highlight(fragment)
        assert plain == "Selon la jurisprudence (ATF 143)"
        assert spans == [(0, 5), (28, 31)]

    def test_plain_text(self) -> None:
        assert split_highlight("no marks") == ("no marks", [])
