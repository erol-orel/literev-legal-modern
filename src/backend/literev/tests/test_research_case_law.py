"""Unit tests for the research case-law adapter (``libs.research.case_law``).

The Elasticsearch client is a mock: these pin the query the adapter sends
(one sub-search per court level, language as a preference, highlighted
passages), how hits map to ``CaseLawHit`` and decision objects, the
cross-encoder reranking hook and the document lookup fallbacks.
"""

from __future__ import annotations

import os

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from django.test import override_settings
from elasticsearch import (
    ApiError,
    BadRequestError,
    Elasticsearch,
    NotFoundError,
)
from elasticsearch import ConnectionError as ESConnectionError

from literev.libs.research import case_law
from literev.libs.sources import SourceInfo
from lr_contracts.research import CaseLawHits, SearchReport

REGISTRY = (
    SourceInfo("bundesgericht", "Tribunal fédéral", "federal", "CH"),
    SourceInfo("atf", "ATF", "federal", "CH"),
    SourceInfo("chambre_penale", "Chambre Penale", "cantonal", "GE"),
    SourceInfo("vd_tc", "Vaud — Tribunal cantonal", "cantonal", "VD"),
    SourceInfo(
        "echr", "Cour européenne des droits de l'homme", "international", ""
    ),
)
SECTIONED_TEXT = (
    "ARRÊT\n\nEN FAIT\n\nA. Le prévenu a « écrit » à la plaignante. "
    + "Il conteste les faits. " * 8
    + "\n\nEN DROIT\n\n1. Le recours est recevable. "
    + "Le grief est infondé. " * 25
    + "\n\nPAR CES MOTIFS,\nLA CHAMBRE PÉNALE D'APPEL ET DE RÉVISION\n\n"
    "statuant contradictoirement :\n\n1. Rejette l'appel.\n\n"
    "La Greffière\n\nCarole DUPONT\n"
)


@pytest.fixture(autouse=True)
def registry():
    by_key = {source.key: source for source in REGISTRY}
    with (
        patch.object(case_law, "SOURCES", REGISTRY),
        patch.object(case_law, "source_info", by_key.get),
    ):
        yield


def _hit(index: str, record_key: str, score: float = 1.0, **source) -> dict:
    return {
        "_index": index,
        "_id": record_key,
        "_score": score,
        "_source": {"record_key": record_key, **source},
        "highlight": {"document_text": [f"passage of {record_key}"]},
    }


def _responses(*groups: list[dict] | dict) -> dict:
    responses = []
    for group in groups:
        if isinstance(group, dict):
            responses.append(group)
        else:
            responses.append({"hits": {"hits": group}})
    return {"responses": responses}


def _local_es_or_skip():
    """Return a client for a disposable test cluster, or skip.

    Only ``TEST_ES_URL`` is used, never ``ES_HOST_URL``: tests must not write
    indexes into a shared or production cluster.
    """
    url = os.environ.get("TEST_ES_URL", "")
    if not url:
        pytest.skip("TEST_ES_URL is not set")
    es = Elasticsearch(url, request_timeout=5)
    if not es.ping():
        pytest.skip(f"No Elasticsearch at {url}")
    return es


def _not_found() -> NotFoundError:
    return NotFoundError("not found", MagicMock(status=404), {})


class TestBuildSearchBody:
    def test_multi_match_over_weighted_fields_with_passages(self) -> None:
        body = case_law.build_search_body("détention provisoire", size=7)

        assert body["size"] == 7
        either = body["query"]["bool"]["must"][0]["bool"]
        assert either["minimum_should_match"] == 1
        text_match, reference_match = (
            clause["multi_match"] for clause in either["should"][:2]
        )
        assert text_match["query"] == "détention provisoire"
        assert text_match["fields"] == [
            "title^3",
            "descriptors^2.5",
            "summary^2",
            "document_text",
        ]
        # The citation and docket number count only for the whole reference.
        assert reference_match["query"] == "détention provisoire"
        assert reference_match["fields"] == ["citation^4", "decision_type^3"]
        assert reference_match["minimum_should_match"] == "-1"
        # Any term matches unless the caller requires most of them.
        assert "minimum_should_match" not in text_match
        highlight = body["highlight"]
        assert highlight["pre_tags"] == [""]
        assert highlight["post_tags"] == [""]
        fragments = highlight["fields"]["document_text"]
        assert fragments["number_of_fragments"] == case_law.PASSAGES_PER_HIT
        # No "opening of the decision" stand-in when the text did not match.
        assert "no_match_size" not in fragments
        assert "document_text" not in body["_source"]

    def test_a_keyword_search_matches_most_of_its_terms(self) -> None:
        body = case_law.build_search_body(
            "429 CPP tort moral détention", require_most_terms=True
        )
        either = body["query"]["bool"]["must"][0]["bool"]["should"]
        text_match, reference_match = (
            clause["multi_match"] for clause in either[:2]
        )
        assert text_match["minimum_should_match"] == "75%"
        assert reference_match["minimum_should_match"] == "-1"

    @patch.object(case_law, "LONG_QUERY_TERMS", None)
    def test_long_queries_are_matched_as_others_when_off(self) -> None:
        query = "429 CPP perte de revenu prostitution indemnité"
        body = case_law.build_search_body(query, require_most_terms=True)
        text = body["query"]["bool"]["must"][0]["bool"]["should"][0]
        assert text["multi_match"]["minimum_should_match"] == "75%"
        assert case_law.query_anchor(query) == ""

    def test_a_long_query_also_matches_fewer_terms_with_its_article(
        self,
    ) -> None:
        body = case_law.build_search_body(
            "429 CPP perte de revenu prostitution indemnité",
            require_most_terms=True,
        )
        text = body["query"]["bool"]["must"][0]["bool"]["should"][0]["bool"]
        strict, looser = text["should"]
        assert text["minimum_should_match"] == 1
        # Three quarters of the words are enough, as for a short query, and
        # weigh STRICT_BOOST times more; the scores of the two matches add.
        assert strict["multi_match"]["minimum_should_match"] == "75%"
        assert strict["multi_match"]["boost"] == case_law.STRICT_BOOST > 1
        # Fewer words only with the article and act the query starts with.
        looser = looser["bool"]
        assert (
            looser["must"][0]["multi_match"]["minimum_should_match"] == "60%"
        )
        anchor = looser["filter"][0]["multi_match"]
        assert anchor["query"] == "429 CPP"
        assert anchor["operator"] == "and"
        assert anchor["type"] == "cross_fields"

    def test_a_long_query_without_an_article_matches_as_a_short_one(
        self,
    ) -> None:
        body = case_law.build_search_body(
            "tort moral détention injustifiée montant jour",
            require_most_terms=True,
        )
        text = body["query"]["bool"]["must"][0]["bool"]["should"][0]
        # Without the article and act, 60 % of six words would be three,
        # stop words included: three quarters, as for a short query.
        assert text["multi_match"]["minimum_should_match"] == "75%"

    @pytest.mark.parametrize(
        ("query", "share", "anchor"),
        [
            ("429 CPP tort moral détention", "75%", ""),
            ("429 CPP tort moral de l'imputation", "60%", "429 CPP"),
            ("8a LTr travail de nuit compensation repos", "60%", "8a LTr"),
            (
                "337 OR fristlose Kündigung Stempelkarte Betrug",
                "60%",
                "337 OR",
            ),
            ("396 Beschwerde verspätet Frist Einstellung Busse", "75%", ""),
            ("tort moral détention injustifiée montant jour", "75%", ""),
        ],
    )
    def test_long_queries_and_their_anchor(
        self, query: str, share: str, anchor: str
    ) -> None:
        assert case_law.most_terms(query) == share
        assert case_law.query_anchor(query) == anchor

    def test_elided_articles_are_not_counted(self) -> None:
        assert case_law.query_words("429 CPP l'indemnité d'office 5%") == [
            "429",
            "CPP",
            "indemnité",
            "office",
            "5",
        ]

    def test_the_decision_bearing_the_reference_comes_first(self) -> None:
        """A Geneva decision has its reference in ``decision_type`` alone;
        the chamber's word « AARP » is common there, the number is not."""
        es = _local_es_or_skip()
        index = "test_research_exact_reference"
        es.indices.delete(index=index, ignore_unavailable=True)
        numbers = [("AARP", n) for n in range(290, 300)] + [("E", 296)]
        try:
            for name, number in numbers:
                joined = "-" if name == "E" else "/"
                es.index(
                    index=index,
                    id=f"{name}{number}",
                    document={
                        "decision_type": f"{name}{joined}{number}/2013",
                        "title": f"{number} 2013 " * (name == "E"),
                        "document_text": "Indemnité. " * 5,
                    },
                )
            es.indices.refresh(index=index)
            found = es.search(
                index=index,
                body=case_law.build_search_body("AARP/296/2013"),
            )["hits"]["hits"]
            assert found[0]["_id"] == "AARP296"
            assert found[0]["_score"] >= case_law.EXACT_REFERENCE_BOOST
        finally:
            es.indices.delete(index=index, ignore_unavailable=True)

    def test_every_search_has_the_exact_reference_clause(self) -> None:
        body = case_law.build_search_body("  AARP/296/2013 ")
        exact = body["query"]["bool"]["must"][0]["bool"]["should"][2]
        assert exact["constant_score"]["filter"]["bool"]["should"] == [
            {"term": {"citation.keyword": "AARP/296/2013"}},
            {"term": {"decision_type.keyword": "AARP/296/2013"}},
        ]

    def test_citation_lookup_ranks_the_cited_decision_first(self) -> None:
        """The engine's citation chaining searches by reference string.

        Runs the real body against a throwaway index so the field boosts are
        checked on Elasticsearch's own scoring, not on a mock.
        """
        es = _local_es_or_skip()
        index = "test_research_citation_lookup"
        es.indices.delete(index=index, ignore_unavailable=True)
        try:
            docs = [
                (
                    "atf-143-iv-339",
                    {
                        "citation": "ATF 143 IV 339",
                        "decision_type": "6B_478/2016",
                        "document_text": "Indemnité pour détention.",
                    },
                ),
                (
                    "other",
                    {
                        "citation": "6B_1/2020",
                        "decision_type": "6B_1/2020",
                        "document_text": (
                            "Voir ATF 143 IV 339 et ATF 149 IV 289 consid. 2."
                        ),
                    },
                ),
            ]
            for doc_id, doc in docs:
                es.index(index=index, id=doc_id, document=doc)
            es.indices.refresh(index=index)

            body = case_law.build_search_body("ATF 143 IV 339", size=2)
            hits = es.search(index=index, body=body)["hits"]["hits"]

            assert hits[0]["_id"] == "atf-143-iv-339"
            # The same decision cited as BGE (German) is found too.
            body = case_law.build_search_body("BGE 143 IV 339", size=2)
            hits = es.search(index=index, body=body)["hits"]["hits"]
            assert hits[0]["_id"] == "atf-143-iv-339"
        finally:
            es.indices.delete(index=index, ignore_unavailable=True)

    def test_article_number_in_a_docket_does_not_rank_a_decision(
        self,
    ) -> None:
        """Keyword queries start with an article number ("429 CPP …").

        A decision whose docket number merely contains that number
        ("CAPE 6 décembre 2019/429") used to outrank decisions about the
        subject; found end to end on the benchmark question.
        """
        es = _local_es_or_skip()
        index = "test_research_docket_noise"
        es.indices.delete(index=index, ignore_unavailable=True)
        try:
            docs = [
                (
                    "docket",
                    {
                        "citation": "CAPE 6 décembre 2019/429",
                        "decision_type": "CAPE 6 décembre 2019/429",
                        "document_text": "Le recours est rejeté.",
                    },
                ),
                (
                    "subject",
                    {
                        "citation": "ARMP.2014.71",
                        "decision_type": "ARMP.2014.71",
                        "title": "Indemnité de l'article 429 al. 1 let. c CPP",
                        "document_text": (
                            "Le prévenu acquitté a droit à une réparation du "
                            "tort moral pour la détention injustifiée."
                        ),
                    },
                ),
            ]
            for doc_id, doc in docs:
                es.index(index=index, id=doc_id, document=doc)
            es.indices.refresh(index=index)

            body = case_law.build_search_body(
                "429 CPP tort moral détention injustifiée", size=5
            )
            hits = es.search(index=index, body=body)["hits"]["hits"]

            assert [hit["_id"] for hit in hits] == ["subject"]
        finally:
            es.indices.delete(index=index, ignore_unavailable=True)

    def test_no_language_means_no_language_clause(self) -> None:
        query = case_law.build_search_body("bail", languages=())["query"]
        # The only filter left asks for a text to read.
        assert query["bool"]["filter"] == [case_law.TEXT_FILTER]
        assert "should" not in query["bool"]

    def test_only_decisions_with_a_text_are_found(self) -> None:
        # S5: 5,502 Geneva decisions have neither document_text nor
        # document; a chosen one wasted a reading slot.
        body = case_law.build_search_body("bail", languages=["fr"])
        text_filter = body["query"]["bool"]["filter"][-1]
        assert text_filter == {
            "bool": {
                "should": [
                    {"exists": {"field": "document_text"}},
                    {"exists": {"field": "document"}},
                ],
                "minimum_should_match": 1,
            }
        }
        with patch.object(case_law, "REQUIRE_TEXT", False):
            query = case_law.build_search_body("bail", languages=())["query"]
        assert "filter" not in query["bool"]

    def test_language_is_a_preference_not_a_hard_filter(self) -> None:
        """Untagged and mis-tagged decisions (``lt``, ``sl``) stay eligible.

        Only decisions tagged with another *known* language are excluded,
        and the requested languages are boosted.
        """
        query = case_law.build_search_body(
            "bail", languages=["FR", "it", "fr"]
        )
        bool_query = query["query"]["bool"]

        language_filter = bool_query["filter"][0]["bool"]
        assert language_filter["minimum_should_match"] == 1
        wanted, unknown = language_filter["should"]
        assert wanted == {"terms": {"language": ["fr", "it"]}}
        assert unknown == {
            "bool": {
                "must_not": [{"terms": {"language": ["de", "fr", "it", "en"]}}]
            }
        }
        assert bool_query["should"] == [
            {
                "terms": {
                    "language": ["fr", "it"],
                    "boost": case_law.LANGUAGE_BOOST,
                }
            }
        ]


class TestSearch:
    def test_one_sub_search_per_level_over_every_registered_source(
        self,
    ) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([], [], [])

        case_law.ElasticsearchCaseLawSearch(client).search(
            "indemnité détention", languages=["fr"], size=5
        )

        searches = client.msearch.call_args.kwargs["searches"]
        headers, bodies = searches[0::2], searches[1::2]
        assert [header["index"] for header in headers] == [
            "bundesgericht,atf",
            "chambre_penale,vd_tc",
            "echr",
        ]
        for header in headers:
            assert header["ignore_unavailable"] is True
            assert header["allow_no_indices"] is True
            # Term statistics across the indexes of a level, so a small
            # index of leading decisions is not scored on its own scale.
            assert header["search_type"] == "dfs_query_then_fetch"
        assert all(body["size"] == 5 for body in bodies)

    def test_the_sub_searches_of_a_query_prefer_the_same_shards(
        self,
    ) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([], [], [])
        port = case_law.ElasticsearchCaseLawSearch(client)

        preferences = []
        for query in ("indemnité détention", "indemnité détention", "bail"):
            port.search(query)
            headers = client.msearch.call_args.kwargs["searches"][0::2]
            preferences.append({header["preference"] for header in headers})

        # One per query, the same on every run: its decisions rank the same.
        assert len(preferences[0]) == 1
        assert preferences[0] == preferences[1] != preferences[2]
        assert not next(iter(preferences[0])).startswith("_")

    @pytest.mark.parametrize(
        ("query", "key"),
        [
            ("ATF 143 IV 339", "atf:143:IV:339"),
            ("ATF 143 IV 339 consid. 3", "atf:143:IV:339"),
            ("6B_478/2016", "docket:6B:478:2016"),
            ("tort moral ATF 143 IV 339", ""),
            ("ATF 143 IV 339; 142 IV 237", ""),
            ("indemnité détention", ""),
        ],
    )
    def test_a_lookup_by_reference_is_one_citation_alone(
        self, query: str, key: str
    ) -> None:
        assert case_law.reference_key(query) == key

    @pytest.mark.parametrize("query", ["ATF 143 IV 339", "6B_478/2016"])
    def test_a_federal_reference_is_looked_up_in_the_federal_courts(
        self, query: str
    ) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([])

        case_law.ElasticsearchCaseLawSearch(client).search(query)

        searches = client.msearch.call_args.kwargs["searches"]
        assert [header["index"] for header in searches[0::2]] == [
            "bundesgericht,atf"
        ]

    def test_practice_sub_searches_return_what_is_kept(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([], [])
        registry = (
            *REGISTRY,
            SourceInfo("fr_authority", "Autorité", "administrative", "FR"),
        )
        with patch.object(case_law, "SOURCES", registry):
            case_law.ElasticsearchCaseLawSearch(client).search(
                "indemnité", sources=["atf", "fr_authority"], size=20
            )

        searches = client.msearch.call_args.kwargs["searches"]
        assert [header["index"] for header in searches[0::2]] == [
            "atf",
            "fr_authority",
        ]
        # interleave_levels keeps a quarter of the size of practice.
        assert [body["size"] for body in searches[1::2]] == [20, 5]

    def test_most_terms_reach_every_sub_search(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([], [])

        case_law.ElasticsearchCaseLawSearch(client).search(
            "429 CPP tort moral",
            sources=["atf", "vd_tc"],
            require_most_terms=True,
        )

        bodies = client.msearch.call_args.kwargs["searches"][1::2]
        assert len(bodies) == 2
        for body in bodies:
            text_match = body["query"]["bool"]["must"][0]["bool"]["should"][0]
            assert text_match["multi_match"]["minimum_should_match"] == "75%"

    def test_cantons_restrict_the_search_to_the_forum_courts(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([])

        case_law.ElasticsearchCaseLawSearch(client).search(
            "indemnité détention", cantons=["ge"]
        )

        searches = client.msearch.call_args.kwargs["searches"]
        assert len(searches) == 2
        assert searches[0]["index"] == "chambre_penale"

    def test_cantons_outside_the_requested_sources_search_nothing(
        self,
    ) -> None:
        client = MagicMock()

        hits = case_law.ElasticsearchCaseLawSearch(client).search(
            "bail", sources=["vd_tc", "atf"], cantons=["GE"]
        )

        assert hits == []
        client.msearch.assert_not_called()

    def test_requested_sources_only_and_unknown_ones_ignored(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([])

        case_law.ElasticsearchCaseLawSearch(client).search(
            "bail", sources=["vd_tc", "nope"]
        )

        searches = client.msearch.call_args.kwargs["searches"]
        assert len(searches) == 2
        assert searches[0]["index"] == "vd_tc"

    def test_levels_restrict_the_sub_searches(self) -> None:
        # S2: the engine's Swiss keyword searches leave the ECtHR out.
        client = MagicMock()
        client.msearch.return_value = _responses([], [])

        case_law.ElasticsearchCaseLawSearch(client).search(
            "tort moral", levels=("federal", "cantonal", "administrative")
        )

        searches = client.msearch.call_args.kwargs["searches"]
        indexes = [part["index"] for part in searches[::2]]
        assert indexes == ["bundesgericht,atf", "chambre_penale,vd_tc"]

    def test_default_sources_apply_when_none_requested(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([])

        case_law.ElasticsearchCaseLawSearch(
            client, default_sources=["echr"]
        ).search("art. 5 CEDH")

        assert (
            client.msearch.call_args.kwargs["searches"][0]["index"] == "echr"
        )

    def test_levels_are_interleaved_and_size_is_respected(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            [
                _hit("bundesgericht", "F1", 30),
                _hit("bundesgericht", "F2", 25),
                _hit("atf", "F3", 20),
            ],
            [_hit("chambre_penale", "C1", 3)],
            [_hit("echr", "E1", 2), _hit("echr", "E2", 1)],
        )

        hits = case_law.ElasticsearchCaseLawSearch(client).search(
            "détention", size=4
        )

        assert [hit.record_key for hit in hits] == ["F1", "C1", "E1", "F2"]
        assert [hit.level for hit in hits] == [
            "federal",
            "cantonal",
            "international",
            "federal",
        ]

    def test_partial_failure_keeps_results_and_records_a_warning(
        self,
    ) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            {"error": {"type": "search_phase_execution_exception"}},
            [_hit("chambre_penale", "C1")],
            [],
        )
        port = case_law.ElasticsearchCaseLawSearch(client)

        hits = port.search("bail")
        port.search("bail encore")

        assert [hit.record_key for hit in hits] == ["C1"]
        assert port.warnings == [
            "The federal courts could not be searched for some queries: "
            "decisions from them may be missing."
        ]

    def test_failed_shards_keep_results_and_record_a_warning(self) -> None:
        client = MagicMock()
        partial = {
            "_shards": {"total": 5, "successful": 3, "failed": 2},
            "hits": {"hits": [_hit("vd_tc", "C1")]},
        }
        client.msearch.return_value = _responses(partial)
        port = case_law.ElasticsearchCaseLawSearch(client)

        hits = port.search("bail", sources=["vd_tc"])

        assert [hit.record_key for hit in hits] == ["C1"]
        assert port.warnings == [
            "Some searches of the cantonal courts returned partial results: "
            "decisions from them may be missing."
        ]

    def test_warnings_are_written_in_the_memos_language(self) -> None:
        # Audit C9: a French memo carried the English sentence.
        client = MagicMock()
        partial = {
            "_shards": {"total": 5, "successful": 3, "failed": 2},
            "hits": {"hits": [_hit("vd_tc", "C1")]},
        }
        port = case_law.ElasticsearchCaseLawSearch(client)
        client.msearch.return_value = _responses(partial)
        port.search("bail", sources=["vd_tc"])
        client.msearch.return_value = _responses(
            [], {"error": {"type": "search_phase_execution_exception"}}, []
        )
        port.search("bail encore")

        assert port.warnings_in("fr") == [
            "Certaines recherches portant sur les tribunaux cantonaux n'ont "
            "donné que des résultats partiels : des décisions peuvent manquer.",
            "La recherche n'a pas pu porter sur les tribunaux cantonaux pour "
            "certaines requêtes : des décisions peuvent manquer.",
        ]
        assert port.warnings_in("de")[0] == (
            "Einige Suchanfragen für die kantonalen Gerichte lieferten nur "
            "Teilergebnisse: Entscheide daraus können fehlen."
        )
        assert port.warnings_in("it")[1] == (
            "Per alcune ricerche non è stato possibile consultare i tribunali "
            "cantonali: possono mancare delle decisioni."
        )

    def test_shards_rejected_for_load_are_retried(self) -> None:
        # Research 53: one cantonal search lost 90 of its 93 shards to
        # es_rejected_execution_exception while a force merge ran.
        client = MagicMock()
        rejected = {
            "_shards": {
                "total": 93,
                "successful": 3,
                "failed": 90,
                "failures": [
                    {
                        "shard": 0,
                        "index": "ge_cj",
                        "reason": {"type": "es_rejected_execution_exception"},
                    }
                ],
            },
            "hits": {"hits": [_hit("vd_tc", "C1")]},
        }
        whole = {
            "_shards": {"total": 93, "successful": 93, "failed": 0},
            "hits": {"hits": [_hit("ge_cj", "G1"), _hit("vd_tc", "C1")]},
        }
        client.msearch.side_effect = [
            _responses(rejected),
            _responses(whole),
        ]
        sleep = MagicMock()
        port = case_law.ElasticsearchCaseLawSearch(client, sleep=sleep)

        hits = port.search("bail", sources=["ge_cj", "vd_tc"])

        assert [hit.record_key for hit in hits] == ["G1", "C1"]
        sleep.assert_called_once_with(case_law.MSEARCH_BACKOFF_S)
        assert port.warnings == []

    def test_shards_still_rejected_keep_the_last_partial_answer(self) -> None:
        client = MagicMock()
        rejected = {
            "_shards": {
                "total": 5,
                "successful": 3,
                "failed": 2,
                "failures": [
                    {"reason": {"type": "es_rejected_execution_exception"}}
                ],
            },
            "hits": {"hits": [_hit("vd_tc", "C1")]},
        }
        client.msearch.return_value = _responses(rejected)
        port = case_law.ElasticsearchCaseLawSearch(client, sleep=MagicMock())

        hits = port.search("bail", sources=["vd_tc"])

        assert client.msearch.call_count == case_law.MSEARCH_RETRIES + 1
        assert [hit.record_key for hit in hits] == ["C1"]
        assert "partial results" in port.warnings[0]

    def test_a_search_reports_its_partial_shards_and_retries(self) -> None:
        # 2-F5 / 2-F9: a partial or retried search left no trace in the
        # memo; the hits now carry the port's report.
        client = MagicMock()
        rejected = {
            "_shards": {
                "total": 5,
                "successful": 3,
                "failed": 2,
                "failures": [
                    {"reason": {"type": "es_rejected_execution_exception"}}
                ],
            },
            "hits": {"hits": [_hit("vd_tc", "C1")]},
        }
        client.msearch.side_effect = [
            _responses(
                {"error": {"type": "index_closed_exception"}}, rejected
            ),
            *[_responses(rejected)] * case_law.MSEARCH_RETRIES,
        ]
        port = case_law.ElasticsearchCaseLawSearch(client, sleep=MagicMock())

        hits = port.search("bail", sources=["atf", "vd_tc"])

        assert isinstance(hits, CaseLawHits)
        assert [hit.record_key for hit in hits] == ["C1"]
        assert hits.report == SearchReport(
            failed_shards=2,
            total_shards=5,
            retried=case_law.MSEARCH_RETRIES,
            failed_levels=("federal",),
        )

    def test_a_whole_search_reports_its_shards(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            {
                "_shards": {"total": 4, "successful": 4, "failed": 0},
                "hits": {"hits": [_hit("vd_tc", "C1")]},
            }
        )

        hits = case_law.ElasticsearchCaseLawSearch(client).search(
            "bail", sources=["vd_tc"]
        )

        assert hits.report == SearchReport(total_shards=4)

    def test_retries_are_counted_per_sub_search(self) -> None:
        client = MagicMock()
        rejected = {
            "error": {"type": "es_rejected_execution_exception"},
            "status": 429,
        }
        client.msearch.side_effect = [
            _responses(rejected, [_hit("vd_tc", "C1")]),
            _responses([_hit("atf", "F1")]),
        ]
        retried: dict[str, int] = {}

        case_law.msearch_with_retries(
            client,
            [("a", {"index": "atf"}, {}), ("b", {"index": "vd_tc"}, {})],
            sleep=MagicMock(),
            retried=retried,
        )

        assert retried == {"a": 1}

    def test_a_timed_out_search_is_retried(self) -> None:
        client = MagicMock()
        client.msearch.side_effect = [
            _responses({"timed_out": True, "hits": {"hits": []}}),
            _responses([_hit("vd_tc", "C1")]),
        ]
        hits = case_law.ElasticsearchCaseLawSearch(
            client, sleep=MagicMock()
        ).search("bail", sources=["vd_tc"])
        assert [hit.record_key for hit in hits] == ["C1"]

    def test_every_level_failing_is_an_outage_not_an_empty_result(
        self,
    ) -> None:
        client = MagicMock()
        error = {"error": {"type": "index_closed_exception"}, "status": 400}
        client.msearch.return_value = _responses(error, error, error)

        with pytest.raises(case_law.CaseLawUnavailable):
            case_law.ElasticsearchCaseLawSearch(client).search("bail")

    def test_rejected_sub_searches_are_retried(self) -> None:
        client = MagicMock()
        rejected = {
            "error": {"type": "es_rejected_execution_exception"},
            "status": 429,
        }
        client.msearch.side_effect = [
            _responses(rejected, [_hit("vd_tc", "C1")]),
            _responses([_hit("atf", "F1")]),
        ]
        sleep = MagicMock()
        port = case_law.ElasticsearchCaseLawSearch(client, sleep=sleep)

        hits = port.search("bail", sources=["atf", "vd_tc"])

        assert [hit.record_key for hit in hits] == ["F1", "C1"]
        retried = client.msearch.call_args_list[1].kwargs["searches"]
        assert len(retried) == 2
        assert retried[0]["index"] == "atf"
        sleep.assert_called_once()
        assert port.warnings == []

    def test_persistent_rejection_ends_as_a_failed_level(self) -> None:
        client = MagicMock()
        rejected = {"error": {"type": "circuit_breaking_exception"}}
        client.msearch.side_effect = [
            _responses(rejected, [_hit("vd_tc", "C1")]),
            *[_responses(rejected)] * case_law.MSEARCH_RETRIES,
        ]
        port = case_law.ElasticsearchCaseLawSearch(client, sleep=MagicMock())

        hits = port.search("bail", sources=["atf", "vd_tc"])

        assert client.msearch.call_count == case_law.MSEARCH_RETRIES + 1
        assert [hit.record_key for hit in hits] == ["C1"]
        assert "federal courts" in port.warnings[0]

    def test_rejected_request_is_retried_then_succeeds(self) -> None:
        client = MagicMock()
        client.msearch.side_effect = [
            ApiError("busy", MagicMock(status=429), {}),
            _responses([_hit("atf", "F1")]),
        ]
        hits = case_law.ElasticsearchCaseLawSearch(
            client, sleep=MagicMock()
        ).search("bail", sources=["atf"])
        assert [hit.record_key for hit in hits] == ["F1"]

    def test_duplicates_are_dropped(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            [_hit("bundesgericht", "F1"), _hit("bundesgericht", "F1")],
        )
        hits = case_law.ElasticsearchCaseLawSearch(client).search(
            "bail", sources=["bundesgericht"]
        )
        assert [hit.record_key for hit in hits] == ["F1"]

    def test_empty_query_or_no_source_does_not_query(self) -> None:
        client = MagicMock()
        port = case_law.ElasticsearchCaseLawSearch(client)

        assert port.search("   ") == []
        assert port.search("bail", sources=["unknown"]) == []
        client.msearch.assert_not_called()

    def test_connection_error_is_reported_as_unavailable(self) -> None:
        client = MagicMock()
        client.msearch.side_effect = ESConnectionError("down")

        with pytest.raises(case_law.CaseLawUnavailable):
            case_law.ElasticsearchCaseLawSearch(client).search("bail")

    def test_errors_never_quote_the_query(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """ES reasons can quote the query, built from the client's facts."""
        reason = "failed to create query: [Dupont a vole]"
        body = {
            "error": {
                "type": "parsing_exception",
                "root_cause": [
                    {"type": "parsing_exception", "reason": reason}
                ],
            },
            "status": 400,
        }
        client = MagicMock()
        client.msearch.side_effect = BadRequestError(
            "parsing_exception", MagicMock(status=400), body
        )

        with pytest.raises(case_law.CaseLawUnavailable) as raised:
            case_law.ElasticsearchCaseLawSearch(client).search("Dupont a vole")

        assert str(raised.value) == (
            "BadRequestError (HTTP 400, parsing_exception)"
        )
        assert "Dupont" not in caplog.text

        client.msearch.side_effect = None
        client.msearch.return_value = _responses(
            {"error": {"type": "query_shard_exception", "reason": reason}},
            {"error": {"type": reason}},
            [],
        )
        case_law.ElasticsearchCaseLawSearch(client).search("Dupont a vole")
        assert "Dupont" not in caplog.text
        assert "query_shard_exception" in caplog.text
        assert case_law.describe_error(ApiError(str(body), None, body)) == (
            "ApiError"
        )


class TestHitMapping:
    def test_document_fields_win_over_the_registry(self) -> None:
        hit = case_law.hit_to_case_law(
            {
                "_index": "bundesgericht",
                "_id": "CH_BGer_6B-1234-2020",
                "_score": 12.5,
                "_source": {
                    "record_key": "CH_BGer_6B-1234-2020",
                    "court": "Bundesgericht",
                    "citation": "6B_1234/2020",
                    "decision_date": "2021-03-01T00:00:00",
                    "language": "DE",
                    "title": "Entschädigung",
                    "summary": "Zusammenfassung",
                    "url": "https://entscheidsuche.ch/x",
                },
                "highlight": {
                    "document_text": ["  Haft \n  Entschädigung  ", ""]
                },
            }
        )

        assert hit is not None
        assert hit.source == "bundesgericht"
        assert hit.court == "Bundesgericht"
        assert hit.level == "federal"
        assert hit.citation == "6B_1234/2020"
        assert hit.decision_date == "2021-03-01"
        assert hit.language == "de"
        assert hit.title == "Entschädigung"
        assert hit.summary == "Zusammenfassung"
        assert hit.url == "https://entscheidsuche.ch/x"
        assert hit.score == 12.5
        assert hit.passages == ("Haft Entschädigung",)
        assert hit.canton == "CH"

    def test_registry_and_field_fallbacks(self) -> None:
        hit = case_law.hit_to_case_law(
            {
                "_index": "chambre_penale",
                "_id": "ACPR-1-2021",
                "_score": None,
                "_source": {
                    "decision_type": "ACPR/1/2021",
                    "descriptors": "détention;   indemnité",
                },
            }
        )

        assert hit is not None
        assert hit.record_key == "ACPR-1-2021"
        assert hit.court == "Chambre Penale"
        assert hit.level == "cantonal"
        assert hit.citation == "ACPR/1/2021"
        assert hit.title == "détention; indemnité"
        assert hit.decision_date is None
        assert hit.score == 0.0
        assert hit.passages == ()
        assert hit.canton == "GE"

    def test_canton_comes_from_the_document_when_set(self) -> None:
        hit = case_law.hit_to_case_law(_hit("vd_tc", "K1", canton="FR"))
        assert hit is not None
        assert hit.canton == "FR"

    def test_citation_falls_back_to_record_key(self) -> None:
        hit = case_law.hit_to_case_law(_hit("vd_tc", "VD_TC_42"))
        assert hit is not None
        assert hit.citation == "VD_TC_42"

    def test_alias_index_resolves_through_collector_name(self) -> None:
        hit = case_law.hit_to_case_law(
            _hit("vd_tc_v2", "K1", collector_name="vd_tc")
        )
        assert hit is not None
        assert hit.source == "vd_tc"
        assert hit.court == "Vaud — Tribunal cantonal"

    def test_versioned_index_resolves_to_its_alias(self) -> None:
        # After reindex_case_law the Geneva chambers are aliases; their
        # collector_name holds the collection code, not the source key.
        hit = case_law.hit_to_case_law(
            _hit(
                "chambre_penale-20261204043324689438",
                "ACPR/1/2024",
                collector_name="acpr",
            )
        )
        assert hit is not None
        assert hit.source == "chambre_penale"
        assert hit.court == "Chambre Penale"
        assert hit.canton == "GE"

    def test_index_not_named_like_a_version_is_not_an_alias(self) -> None:
        hit = case_law.hit_to_case_law(
            _hit("chambre_penale-old", "K1", collector_name="vd_tc")
        )
        assert hit is not None
        assert hit.source == "vd_tc"

    def test_dockets_of_a_leading_decision_become_its_aliases(self) -> None:
        hit = case_law.hit_to_case_law(
            _hit(
                "atf",
                "CH_BGE_006_BGE-143-IV-339_2017",
                citation="ATF 143 IV 339",
                dockets=["6B_478/2016", "", "ATF 143 IV 339"],
            )
        )
        assert hit is not None
        assert hit.aliases == ("6B_478/2016",)
        # Decisions imported before the field existed have no aliases.
        older = case_law.hit_to_case_law(_hit("atf", "K1"))
        assert older is not None
        assert older.aliases == ()

    def test_a_text_cut_upstream_is_flagged(self) -> None:
        cut = case_law.hit_to_case_law(_hit("ge_cj_014", "K1", truncated=True))
        assert cut is not None
        assert cut.truncated is True
        whole = case_law.hit_to_case_law(_hit("ge_cj_014", "K2"))
        assert whole is not None
        assert whole.truncated is False

    def test_an_ecthr_case_carries_its_respondents_and_key_case(
        self,
    ) -> None:
        # S1: the engine gives the Grand Chamber's leading bonus only to a
        # case against Switzerland or a key case.
        hit = case_law.hit_to_case_law(
            _hit("echr", "001-1", respondents=["che", "TUR"], importance=1)
        )
        assert hit is not None
        assert hit.respondents == ("CHE", "TUR")
        assert hit.key_case is True
        other = case_law.hit_to_case_law(
            _hit("echr", "001-2", respondents="TUR", importance="2")
        )
        assert other is not None
        assert (other.respondents, other.key_case) == (("TUR",), False)
        swiss = case_law.hit_to_case_law(_hit("atf", "K1"))
        assert swiss is not None
        assert (swiss.respondents, swiss.key_case) == ((), False)

    def test_hit_without_identifier_is_dropped(self) -> None:
        assert (
            case_law.hit_to_case_law({"_index": "atf", "_source": {}}) is None
        )


class TestReranking:
    @override_settings(RERANK_ENABLED=True, RERANK_TOP_K=30)
    def test_reranks_each_level_and_widens_the_pool(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            [_hit("bundesgericht", "F1", 9), _hit("bundesgericht", "F2", 8)],
            [_hit("vd_tc", "C1", 7), _hit("vd_tc", "C2", 6)],
        )
        with patch.object(
            case_law, "rerank_scores", return_value=[0.1, 0.9, 0.8, 0.2]
        ) as rerank:
            hits = case_law.ElasticsearchCaseLawSearch(client).search(
                "détention", sources=["bundesgericht", "vd_tc"], size=4
            )

        assert client.msearch.call_args.kwargs["searches"][1]["size"] == 30
        assert rerank.call_args.args[0] == "détention"
        assert [hit.record_key for hit in hits] == ["F2", "C1", "F1", "C2"]
        assert [hit.score for hit in hits] == [0.9, 0.8, 0.1, 0.2]

    @override_settings(RERANK_ENABLED=True)
    def test_reranker_failure_keeps_bm25_order(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            [_hit("bundesgericht", "F1", 9), _hit("bundesgericht", "F2", 8)],
        )
        with patch.object(case_law, "rerank_scores", return_value=None):
            hits = case_law.ElasticsearchCaseLawSearch(client).search(
                "détention", sources=["bundesgericht"], size=5
            )

        assert [hit.record_key for hit in hits] == ["F1", "F2"]
        assert [hit.score for hit in hits] == [9, 8]

    @override_settings(RERANK_ENABLED=True, RERANK_TOP_K=30)
    def test_a_lookup_by_reference_is_not_reranked(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            [_hit("atf", "ATF_143_IV_339"), _hit("bundesgericht", "F2")]
        )
        with patch.object(case_law, "rerank_scores") as rerank:
            hits = case_law.ElasticsearchCaseLawSearch(client).search(
                "ATF 143 IV 339", size=5
            )

        # The cross-encoder reads the citation as text and could drop the
        # decision it names.
        rerank.assert_not_called()
        assert client.msearch.call_args.kwargs["searches"][1]["size"] == 5
        assert hits[0].record_key == "ATF_143_IV_339"

    @override_settings(RERANK_ENABLED=False)
    def test_reranker_not_called_when_disabled(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            [_hit("atf", "F1"), _hit("atf", "F2")]
        )
        with patch.object(case_law, "rerank_scores") as rerank:
            case_law.ElasticsearchCaseLawSearch(client).search(
                "bail", sources=["atf"], size=3
            )
        rerank.assert_not_called()
        assert client.msearch.call_args.kwargs["searches"][1]["size"] == 3


# Identical text, so only the authority factor tells these documents apart.
GARDE_A_VUE = (
    "Le requérant n'a pas eu l'assistance d'un avocat pendant sa garde à vue."
)
EQUAL_TEXT_CASES = {
    "swiss": {"respondents": ["CHE"], "importance": 4, "grand_chamber": False},
    "grand_chamber": {
        "respondents": ["TUR"],
        "importance": 1,
        "grand_chamber": True,
    },
    "key_case": {
        "respondents": ["FRA"],
        "importance": 1,
        "grand_chamber": False,
    },
    "level_1": {
        "respondents": ["DEU"],
        "importance": 2,
        "grand_chamber": False,
    },
    "chamber": {
        "respondents": ["ITA"],
        "importance": 3,
        "grand_chamber": False,
    },
    # An international document without the ECHR fields.
    "other_court": {},
}


class TestAuthorityRanking:
    """Swiss and leading ECtHR cases first, at the international level."""

    def test_only_the_international_sub_search_is_ranked_by_authority(
        self,
    ) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses([], [], [])

        case_law.ElasticsearchCaseLawSearch(client).search(
            "garde à vue avocat",
            languages=["fr"],
            size=5,
            require_most_terms=True,
        )

        federal, cantonal, international = client.msearch.call_args.kwargs[
            "searches"
        ][1::2]
        plain = case_law.build_search_body(
            "garde à vue avocat",
            languages=["fr"],
            size=5,
            require_most_terms=True,
        )
        assert federal == plain
        assert cantonal == plain
        scored = international["query"]["function_score"]
        assert scored["query"] == plain["query"]
        assert scored["score_mode"] == "max"
        assert scored["boost_mode"] == "multiply"
        assert scored["functions"] == [
            {
                "filter": {"terms": {"respondents.keyword": ["CHE"]}},
                "weight": 2.0,
            },
            {"filter": {"terms": {"grand_chamber": [True]}}, "weight": 1.5},
            {"filter": {"terms": {"importance": [1]}}, "weight": 1.5},
            {"filter": {"terms": {"importance": [2]}}, "weight": 1.25},
        ]
        assert international["size"] == 5
        assert international["highlight"] == plain["highlight"]
        assert international["_source"] == [
            *case_law.HIT_SOURCE_FIELDS,
            "respondents",
            "grand_chamber",
            "importance",
        ]

    @pytest.mark.parametrize(
        "document, factor",
        [
            (EQUAL_TEXT_CASES["swiss"], 2.0),
            # A Swiss Grand Chamber key case: the largest factor, not a
            # product.
            (
                {
                    "respondents": ["CHE", "ITA"],
                    "importance": 1,
                    "grand_chamber": True,
                },
                2.0,
            ),
            (EQUAL_TEXT_CASES["grand_chamber"], 1.5),
            (EQUAL_TEXT_CASES["key_case"], 1.5),
            (EQUAL_TEXT_CASES["level_1"], 1.25),
            (EQUAL_TEXT_CASES["chamber"], 1.0),
            (EQUAL_TEXT_CASES["other_court"], 1.0),
            ({"respondents": "CHE"}, 2.0),
        ],
    )
    def test_authority_factor(
        self, document: dict[str, object], factor: float
    ) -> None:
        assert case_law.authority_factor(document) == factor

    @override_settings(RERANK_ENABLED=True)
    def test_reranked_international_hits_keep_the_factor(self) -> None:
        client = MagicMock()
        client.msearch.return_value = _responses(
            [
                _hit("echr", "E1", 9, **EQUAL_TEXT_CASES["chamber"]),
                _hit("echr", "E2", 8, **EQUAL_TEXT_CASES["key_case"]),
                _hit("echr", "E3", 7, **EQUAL_TEXT_CASES["swiss"]),
            ]
        )
        with patch.object(
            case_law, "rerank_scores", return_value=[0.6, 0.45, 0.4]
        ):
            hits = case_law.ElasticsearchCaseLawSearch(client).search(
                "garde à vue", sources=["echr"], size=3
            )

        assert [hit.record_key for hit in hits] == ["E3", "E2", "E1"]
        assert [hit.score for hit in hits] == pytest.approx([0.8, 0.675, 0.6])

    def test_swiss_and_leading_cases_rank_first_on_elasticsearch(
        self,
    ) -> None:
        """The factors on Elasticsearch's own scoring (``TEST_ES_URL``)."""
        from lr_search import case_law_index_body

        es = _local_es_or_skip()
        index = "test_research_authority_ranking"
        es.indices.delete(index=index, ignore_unavailable=True)
        documents: dict[str, dict[str, object]] = {
            key: {"title": GARDE_A_VUE, "document_text": GARDE_A_VUE, **fields}
            for key, fields in EQUAL_TEXT_CASES.items()
        }
        documents.update(
            {
                "swiss_strong": {
                    "title": GARDE_A_VUE,
                    "document_text": GARDE_A_VUE
                    + " L'assistance d'un avocat dès la garde à vue est un "
                    "droit.",
                    **EQUAL_TEXT_CASES["swiss"],
                },
                "swiss_weak": {
                    "document_text": "Le requérant invoque sa garde à vue.",
                    **EQUAL_TEXT_CASES["swiss"],
                },
                # The only document about a minor.
                "chamber_strong": {
                    "title": "Garde à vue d'un mineur sans avocat",
                    "document_text": GARDE_A_VUE
                    + " Le requérant était mineur.",
                    **EQUAL_TEXT_CASES["chamber"],
                },
            }
        )
        try:
            es.indices.create(index=index, **case_law_index_body())
            for key, document in documents.items():
                es.index(
                    index=index,
                    id=key,
                    document={"record_key": key, "language": "fr", **document},
                )
            es.indices.refresh(index=index)

            plain_body = case_law.build_search_body(
                "assistance avocat garde à vue mineur",
                languages=["fr"],
                size=20,
            )
            plain = {
                hit["_id"]: hit["_score"]
                for hit in es.search(index=index, body=plain_body)["hits"][
                    "hits"
                ]
            }
            ranked_hits = es.search(
                index=index, body=case_law.authority_ranked(plain_body)
            )["hits"]["hits"]
            ranked = {hit["_id"]: hit["_score"] for hit in ranked_hits}
            order = [hit["_id"] for hit in ranked_hits]
        finally:
            es.indices.delete(index=index, ignore_unavailable=True)

        assert set(ranked) == set(documents)
        # Elasticsearch applies the factors authority_factor computes.
        for key, document in documents.items():
            assert ranked[key] == pytest.approx(
                plain[key] * case_law.authority_factor(document), rel=1e-5
            )
        # Same text: Swiss, then Grand Chamber and key cases, then level 1,
        # then an ordinary judgment against another State (or no fields).
        equal = [key for key in order if key in EQUAL_TEXT_CASES]
        assert equal[0] == "swiss"
        assert set(equal[1:3]) == {"grand_chamber", "key_case"}
        assert equal[3] == "level_1"
        assert set(equal[4:]) == {"chamber", "other_court"}
        # The Swiss cases keep their order among themselves.
        swiss = ["swiss_strong", "swiss", "swiss_weak"]
        assert sorted(swiss, key=plain.__getitem__, reverse=True) == [
            key for key in order if key in swiss
        ]
        # A signal, not a filter: a foreign judgment matching more than
        # twice as well still outranks a Swiss one.
        assert plain["chamber_strong"] > 2 * plain["swiss_weak"]
        assert order.index("chamber_strong") < order.index("swiss_weak")

    def test_a_long_query_on_elasticsearch(self) -> None:
        """The looser match of a long query on ``TEST_ES_URL``."""
        from lr_search import case_law_index_body

        es = _local_es_or_skip()
        index = "test_research_long_query"
        es.indices.delete(index=index, ignore_unavailable=True)
        documents = {
            # 6 of the query's 7 words.
            "most_words": "Art. 429 CPP : perte de revenu, indemnité.",
            # 4 of 7, its article and act among them.
            "on_point": "Art. 429 CPP : la perte de gain alléguée, en "
            "perte de gain et perte de gain encore.",
            # 5 of 7 words, without the article.
            "other_article": "Art. 431 CPP : perte de revenu, indemnité.",
            # 3 of 7 words.
            "far": "Art. 429 CPP : indemnité.",
            # 4 of 7 words, without the article.
            "no_article": "Art. 431 CPP : perte de revenu.",
            # 4 of 7 words, the article of another act.
            "other_act": "Art. 429 LTr : perte de revenu.",
        }
        try:
            es.indices.create(index=index, **case_law_index_body())
            for key, text in documents.items():
                es.index(
                    index=index,
                    id=key,
                    document={
                        "record_key": key,
                        "language": "fr",
                        "document_text": text,
                    },
                )
            es.indices.refresh(index=index)
            body = case_law.build_search_body(
                "429 CPP perte de revenu prostitution indemnité",
                languages=["fr"],
                require_most_terms=True,
            )
            found = [
                hit["_id"]
                for hit in es.search(index=index, body=body)["hits"]["hits"]
            ]
        finally:
            es.indices.delete(index=index, ignore_unavailable=True)

        # Three quarters of the words need no article, and weigh more,
        # however often the decision holding fewer repeats its own; that
        # one needs both the article and the act.
        assert found == ["most_words", "other_article", "on_point"]
        assert "no_article" not in found and "other_act" not in found


class TestDocumentLookup:
    def test_fetch_text_gets_the_document_by_record_key(self) -> None:
        client = MagicMock()
        client.get.return_value = {
            "found": True,
            "_source": {"document_text": "Full text"},
        }

        text = case_law.ElasticsearchCaseLawSearch(client).fetch_text(
            "atf", "ATF_147_IV_73"
        )

        assert text == "Full text"
        kwargs = client.get.call_args.kwargs
        assert kwargs["index"] == "atf"
        assert kwargs["id"] == "ATF_147_IV_73"

    def test_fetch_text_falls_back_to_a_record_key_query(self) -> None:
        client = MagicMock()
        client.get.side_effect = _not_found()
        client.search.return_value = {
            "hits": {"hits": [{"_source": {"document": "<p>A &amp; B</p>"}}]}
        }

        text = case_law.ElasticsearchCaseLawSearch(client).fetch_text(
            "chambre_penale", "K/1"
        )

        assert text == "A & B"
        should = client.search.call_args.kwargs["body"]["query"]["bool"][
            "should"
        ]
        assert {"term": {"record_key.keyword": "K/1"}} in should

    def test_fetch_text_of_a_missing_decision_is_empty(self) -> None:
        client = MagicMock()
        client.get.side_effect = _not_found()
        client.search.return_value = {"hits": {"hits": []}}

        assert (
            case_law.ElasticsearchCaseLawSearch(client).fetch_text("atf", "X")
            == ""
        )

    def test_fetch_decision_returns_the_contract_shape(self) -> None:
        client = MagicMock()
        client.get.return_value = {
            "found": True,
            "_source": {
                "record_key": "CH_BGer_6B-1234-2020",
                "document_text": "Full text",
                "decision_type": "6B_1234/2020",
                "decision_date": "2021-03-01",
                "language": "fr",
            },
        }

        decision = case_law.fetch_decision(
            "bundesgericht", "CH_BGer_6B-1234-2020", client=client
        )

        assert decision == {
            "source": "bundesgericht",
            "record_key": "CH_BGer_6B-1234-2020",
            "court": "Tribunal fédéral",
            "level": "federal",
            "canton": "CH",
            "citation": "6B_1234/2020",
            "decision_date": "2021-03-01",
            "language": "fr",
            "title": "",
            "url": "",
            "credit": "",
            "ocr": False,
            "unofficial_translation": False,
            "text": "Full text",
            "sections": None,
            "outcome": None,
            "links": [],
        }
        assert set(case_law.ATTRIBUTION_FIELDS) <= set(
            client.get.call_args.kwargs["source_includes"]
        )
        assert "result" in client.get.call_args.kwargs["source_includes"]

    def test_fetch_decision_locates_the_parts(self) -> None:
        client = MagicMock()
        client.get.return_value = {
            "_source": {"record_key": "P/1", "document_text": SECTIONED_TEXT}
        }

        decision = case_law.fetch_decision(
            "chambre_penale", "P/1", client=client
        )

        assert decision is not None
        sections = decision["sections"]
        assert set(sections) == {"facts", "reasoning", "operative"}
        starts = {
            name: SECTIONED_TEXT[start:]
            for name, (start, _) in sections.items()
        }
        assert starts["facts"].startswith("EN FAIT")
        assert starts["reasoning"].startswith("EN DROIT")
        assert starts["operative"].startswith("PAR CES MOTIFS")
        assert SECTIONED_TEXT[sections["operative"][1] :].startswith(
            "La Greffière"
        )

    def test_fetch_decision_reads_the_outcome_of_its_operative_part(
        self,
    ) -> None:
        client = MagicMock()
        client.get.return_value = {
            "_source": {
                "record_key": "AARP/1/2021",
                "document_text": SECTIONED_TEXT,
                # The operative part comes first: the label is a fallback.
                "result": "ADMIS",
            }
        }

        decision = case_law.fetch_decision(
            "chambre_penale", "AARP/1/2021", client=client
        )

        assert decision is not None
        assert decision["outcome"] == {
            "value": "dismissed",
            "basis": "operative",
            "passage": "Rejette l'appel.",
        }

    @pytest.mark.parametrize(
        ("result", "expected"),
        [
            ("PARTIELMNT ADMIS", "partly_admitted"),
            ("  sans objet ", "moot"),
            ("IRRECEVABLE", "inadmissible"),
        ],
    )
    def test_outcome_falls_back_on_the_court_label(
        self, result: str, expected: str
    ) -> None:
        outcome = case_law.outcome_of(
            {"document_text": "Le recours est rejeté.", "result": result}
        )
        assert outcome == {"value": expected, "basis": "court", "passage": ""}

    def test_the_label_never_overrides_rulings_that_disagree(self) -> None:
        # Geneva ATA/337/2023: two appeals ruled differently, labelled
        # « REJETE » after one of them.
        assert "Rejette l'appel." in SECTIONED_TEXT
        text = SECTIONED_TEXT.replace(
            "Rejette l'appel.", "Admet l'appel de A. Rejette l'appel de B."
        )
        document = {"document_text": text, "result": "REJETE"}

        assert case_law.outcome_of(document) is None

    @pytest.mark.parametrize("result", ["", "REFUSE", "ACCORDE", None])
    def test_no_outcome_without_a_ruling_or_a_known_label(
        self, result: str | None
    ) -> None:
        # A refused or granted request is no ruling on an appeal.
        assert case_law.outcome_of({"result": result}) is None
        assert case_law.outcome_of({}, "") is None

    def test_sections_are_code_point_offsets(self) -> None:
        # An emoji is one code point (two UTF-16 code units in JavaScript).
        text = SECTIONED_TEXT.replace("« écrit »", "« \U0001f600 »")
        assert "\U0001f600" in text

        sections = case_law.decision_sections(text)

        assert sections is not None
        assert text[sections["reasoning"][0] :].startswith("EN DROIT")
        assert text[sections["operative"][0] :].startswith("PAR CES MOTIFS")
        assert text[sections["operative"][1] :].startswith("La Greffière")

    def test_text_without_headings_has_no_sections(self) -> None:
        assert case_law.decision_sections(None) is None
        assert case_law.decision_sections("") is None
        assert case_law.decision_sections("Le recours est rejeté.") is None

    def test_fetch_decision_passes_the_echr_attribution_through(self) -> None:
        client = MagicMock()
        client.get.return_value = {
            "_source": {
                "record_key": "001-123456",
                "document_text": "Texte",
                "credit": "© ECHR-CEDH",
                "ocr": True,
                "unofficial_translation": "false",
            }
        }
        decision = case_law.fetch_decision("echr", "001-123456", client=client)
        assert decision is not None
        assert decision["credit"] == "© ECHR-CEDH"
        assert decision["ocr"] is True
        assert decision["unofficial_translation"] is False

    @pytest.mark.parametrize(
        ("stored", "expected"),
        [
            (True, True),
            ("true", True),
            ("True", True),
            (1, True),
            (False, False),
            ("false", False),
            (0, False),
            (None, False),
            ("", False),
        ],
    )
    def test_attribution_flags_accept_index_variants(
        self, stored: object, expected: bool
    ) -> None:
        attribution = case_law.decision_attribution(
            {
                "credit": "Translation: X",
                "ocr": stored,
                "unofficial_translation": stored,
            }
        )
        assert attribution == {
            "credit": "Translation: X",
            "ocr": expected,
            "unofficial_translation": expected,
        }

    def test_fetch_decision_keeps_an_explicit_empty_canton(self) -> None:
        client = MagicMock()
        client.get.return_value = {
            "_source": {"record_key": "001-1", "canton": "", "court": "CEDH"}
        }
        decision = case_law.fetch_decision("vd_tc", "001-1", client=client)
        assert decision is not None
        assert decision["canton"] == ""

    def test_fetch_decision_ignores_unregistered_sources(self) -> None:
        client = MagicMock()
        assert (
            case_law.fetch_decision("secret_index", "X", client=client) is None
        )
        client.get.assert_not_called()

    def test_connection_errors_raise_unavailable(self) -> None:
        client = MagicMock()
        client.get.side_effect = ESConnectionError("down")
        with pytest.raises(case_law.CaseLawUnavailable):
            case_law.fetch_decision("atf", "X", client=client)


class _CollectionsClient:
    """Elasticsearch answering the courts of a source's collections."""

    def __init__(self) -> None:
        self.calls = 0

    def search(self, **kwargs: Any) -> dict[str, Any]:
        self.calls += 1
        assert kwargs["aggs"]["collections"]["terms"]["field"] == (
            "collector_name.keyword"
        )
        return {
            "aggregations": {
                "collections": {
                    "buckets": [
                        {
                            "key": "caph",
                            "courts": {
                                "buckets": [
                                    {
                                        "key": "Cour de justice, Chambre des "
                                        "prud'hommes"
                                    }
                                ]
                            },
                        },
                        # Two courts named: no single court of the collection.
                        {
                            "key": "dccr",
                            "courts": {
                                "buckets": [{"key": "A"}, {"key": "B"}]
                            },
                        },
                    ]
                }
            }
        }


def test_a_decision_is_named_after_its_collection_s_court() -> None:
    # Audit of research 218: CAPH/50/2006 was shown as « Chambre Civile »,
    # the label of the index the Geneva export put it in.
    from django.core.cache import cache

    cache.clear()
    client = _CollectionsClient()
    with patch.object(case_law, "elasticsearch_client", lambda: client):
        caph = case_law.decision_metadata(
            "chambre_civile", {"collector_name": "caph"}, "1861942"
        )
        mixed = case_law.decision_metadata(
            "chambre_civile", {"collector_name": "dccr"}, "1"
        )
        own = case_law.decision_metadata(
            "chambre_civile", {"collector_name": "caph", "court": "X"}, "2"
        )
    assert caph["court"] == "Cour de justice, Chambre des prud'hommes"
    info = case_law.source_info("chambre_civile")
    assert mixed["court"] == (info.label if info else "")
    assert own["court"] == "X"
    assert client.calls == 1
    cache.clear()
