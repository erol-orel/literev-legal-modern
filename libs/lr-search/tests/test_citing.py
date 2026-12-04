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
    cited_by_body,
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
        published = published_version_filter(["atf"], "2017-06-08")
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
            {
                "bool": {
                    "filter": [
                        {"terms": {"_index": ["atf"]}},
                        {"term": {"decision_date": "2017-06-08"}},
                    ]
                }
            },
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


class TestNegativeTreatmentBody:
    def test_cue_near_a_phrase_with_the_same_exclusions(self) -> None:
        query = citing_query(["143 IV 339"], own_references=["ATF 143 IV 339"])
        body = negative_treatment_body(
            ["143 IV 339"],
            ["praxisänderung", "revirement de jurisprudence"],
            query=query,
            source_fields=FIELDS,
            size=5,
            max_gaps=20,
        )
        near = body["query"]["bool"]["filter"][0]["intervals"]["document_text"]
        assert near["all_of"]["ordered"] is False
        assert near["all_of"]["max_gaps"] == 20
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
            "praxisänderung",
            "revirement de jurisprudence",
        ]
        assert body["query"]["bool"]["must_not"] == query["bool"]["must_not"]
        assert body["size"] == 5

    def test_no_exclusions(self) -> None:
        body = negative_treatment_body(
            ["143 IV 339"],
            ["critiquable"],
            query=citing_query(["143 IV 339"]),
            source_fields=FIELDS,
        )
        assert "must_not" not in body["query"]["bool"]


def test_published_version_body() -> None:
    body = published_version_body(
        "6B_478/2016",
        indices=["atf", "atf_avant_1954"],
        decision_date="2017-06-08",
        source_fields=FIELDS,
    )
    assert body["size"] == 1
    assert body["query"]["bool"]["must"] == [
        {"match_phrase": {"document_text": "6B_478/2016"}}
    ]
    assert body["query"]["bool"]["filter"] == [
        published_version_filter(["atf", "atf_avant_1954"], "2017-06-08")
    ]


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
