"""Unit tests for the research dense leg (``libs.research.similar``).

The Elasticsearch client is a mock and the embedder a fake, so no test calls
an embedding service: these pin the count gate (nothing is embedded for
sources without a section index), the one batched embedding, the ``knn``
sub-searches per text and court level, how chunks become one hit per
decision with its case-law metadata, the language filter, the errors, and
when the runner builds the port. One test runs against a disposable cluster
(``TEST_ES_URL``, never ``ES_HOST_URL``) and deletes its own indexes.
"""

from __future__ import annotations

import logging
import os

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from django.test import override_settings
from elasticsearch import ConnectionError as ESConnectionError
from elasticsearch import Elasticsearch

from literev.libs import es_section_retrieval
from literev.libs.research import case_law, similar
from literev.libs.research.similar import (
    ElasticsearchSimilarCaseLaw,
    SimilarSearchUnavailable,
    build_similar_port,
    chunk_source,
    decision_chunks,
    knn_body,
)
from literev.libs.sources import SourceInfo
from lr_contracts.research import SimilarCaseLawPort
from lr_search import section_index_mapping

REGISTRY = (
    SourceInfo("bundesgericht", "Tribunal fédéral", "federal", "CH"),
    SourceInfo("atf", "ATF", "federal", "CH"),
    SourceInfo("chambre_penale", "Chambre Penale", "cantonal", "GE"),
    SourceInfo("vd_tc", "Vaud — Tribunal cantonal", "cantonal", "VD"),
    SourceInfo(
        "echr", "Cour européenne des droits de l'homme", "international", ""
    ),
)
SECRET = "travailleuse du sexe incarcérée 130 jours"


@pytest.fixture(autouse=True)
def registry():
    by_key = {source.key: source for source in REGISTRY}
    with (
        patch.object(case_law, "SOURCES", REGISTRY),
        patch.object(case_law, "source_info", by_key.get),
    ):
        yield


class FakeEmbedder:
    """Records each request; answers one vector per text."""

    def __init__(self, *, fail: bool = False, short: bool = False) -> None:
        self.calls: list[list[str]] = []
        self.fail = fail
        self.short = short

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail:
            raise RuntimeError(f"embedding refused for {texts[0]}")
        vectors = [[float(index), 1.0] for index, _ in enumerate(texts)]
        return vectors[:-1] if self.short else vectors


def _chunk(source: str, record_key: str, score: float, text: str) -> dict:
    return {
        "_index": f"{source}_sections",
        "_score": score,
        "_source": {"record_key": record_key, "source": source, "text": text},
    }


def _client(
    responses: list[dict],
    documents: dict[tuple[str, str], dict[str, Any]],
    *,
    count: int = 10,
) -> MagicMock:
    client = MagicMock()
    client.count.return_value = {"count": count}
    client.msearch.return_value = {"responses": responses}

    def mget(docs: list[dict[str, Any]]) -> dict[str, Any]:
        found = []
        for doc in docs:
            key = (doc["_index"], doc["_id"])
            if key in documents:
                found.append(
                    {
                        "_id": doc["_id"],
                        "found": True,
                        "_source": documents[key],
                    }
                )
            else:
                found.append({"_id": doc["_id"], "found": False})
        return {"docs": found}

    client.mget.side_effect = mget
    return client


def _metadata(record_key: str, **fields: Any) -> dict[str, Any]:
    return {"record_key": record_key, "citation": record_key, **fields}


class TestKnnBody:
    def test_knn_over_the_section_vectors(self) -> None:
        body = knn_body([0.5, 0.25], k=50, num_candidates=200)

        assert body == {
            "knn": {
                "field": "section_vector",
                "query_vector": [0.5, 0.25],
                "k": 50,
                "num_candidates": 200,
            },
            "size": 50,
            "_source": ["record_key", "source", "text"],
        }

    def test_candidates_cover_k_within_the_cluster_limits(self) -> None:
        assert (
            knn_body([1.0], k=80, num_candidates=20)["knn"]["num_candidates"]
            == 80
        )
        body = knn_body([1.0], k=50_000, num_candidates=90_000)
        assert body["knn"]["k"] == 10_000
        assert body["knn"]["num_candidates"] == 10_000
        assert knn_body([1.0], k=0, num_candidates=0)["knn"]["k"] == 1


class TestChunks:
    def test_source_of_a_chunk(self) -> None:
        assert chunk_source(_chunk("atf", "A", 1.0, "")) == "atf"
        assert chunk_source({"_index": "vd_tc_sections", "_source": {}}) == (
            "vd_tc"
        )
        # An index behind the ``<source>_sections`` alias.
        assert (
            chunk_source(
                {"_index": "vd_tc_sections-20261208120000", "_source": {}}
            )
            == "vd_tc"
        )
        assert chunk_source({"_index": "other", "_source": {}}) == ""

    def test_chunks_are_grouped_per_decision_best_first(self) -> None:
        hits = [
            _chunk("atf", "A", 0.9, "first   chunk"),
            _chunk("vd_tc", "V", 0.85, "not asked for"),
            _chunk("atf", "B", 0.8, "b"),
            _chunk("atf", "A", 0.7, "second chunk"),
            _chunk("atf", "A", 0.65, "first chunk"),
            _chunk("atf", "A", 0.6, "third chunk"),
            _chunk("atf", "A", 0.5, "fourth chunk"),
            _chunk("atf", "C", 0.4, "c"),
            _chunk("atf", "", 0.3, "no record key"),
        ]

        found = decision_chunks(hits, allowed={"atf"}, size=2)

        assert list(found) == [("atf", "A"), ("atf", "B")]
        assert found[("atf", "A")] == (
            0.9,
            ["first chunk", "second chunk", "third chunk"],
        )
        assert found[("atf", "B")] == (0.8, ["b"])

    def test_a_passage_is_one_chunk_at_most(self) -> None:
        found = decision_chunks(
            [_chunk("atf", "A", 1.0, "x" * 5000)], allowed={"atf"}, size=5
        )
        assert len(found[("atf", "A")][1][0]) == similar.PASSAGE_CHARS


class TestSimilar:
    def test_one_hit_per_decision_per_text_with_its_metadata(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.INFO, logger=similar.__name__)
        embed = FakeEmbedder()
        client = _client(
            [
                # First text: federal, then cantonal.
                {
                    "hits": {
                        "hits": [
                            _chunk("atf", "A1", 0.9, "a1 best"),
                            _chunk("atf", "A1", 0.8, "a1 next"),
                            _chunk("atf", "A2", 0.7, "a2 not indexed"),
                        ]
                    }
                },
                {
                    "hits": {
                        "hits": [
                            _chunk("chambre_penale", "C1", 0.95, "c1"),
                            _chunk("vd_tc", "V1", 0.6, "v1 in German"),
                        ]
                    }
                },
                # Third text: the federal sub-search failed.
                {"error": {"type": "search_phase_execution_exception"}},
                {
                    "hits": {
                        "hits": [_chunk("chambre_penale", "C1", 0.5, "c1 bis")]
                    }
                },
            ],
            {
                ("atf", "A1"): _metadata(
                    "A1", citation="ATF 150 IV 1", language="fr"
                ),
                ("chambre_penale", "C1"): _metadata("C1"),
                ("vd_tc", "V1"): _metadata("V1", language="de"),
            },
        )
        port = ElasticsearchSimilarCaseLaw(
            client, embed=embed, k=30, num_candidates=120
        )

        first, empty, third = port.similar(
            [f"Issue  {SECRET}", "  ", "question"],
            languages=["FR", "it"],
            sources=["atf", "chambre_penale", "vd_tc"],
            size=10,
        )

        client.count.assert_called_once_with(
            index="atf_sections,chambre_penale_sections,vd_tc_sections",
            ignore_unavailable=True,
            allow_no_indices=True,
        )
        # One request embeds every non-empty text.
        assert embed.calls == [[f"Issue {SECRET}", "question"]]
        searches = client.msearch.call_args.kwargs["searches"]
        headers, bodies = searches[0::2], searches[1::2]
        assert headers == [
            {
                "index": index,
                "ignore_unavailable": True,
                "allow_no_indices": True,
            }
            for index in [
                "atf_sections",
                "chambre_penale_sections,vd_tc_sections",
            ]
            * 2
        ]
        assert [body["knn"]["query_vector"] for body in bodies] == [
            [0.0, 1.0],
            [0.0, 1.0],
            [1.0, 1.0],
            [1.0, 1.0],
        ]
        assert {body["knn"]["k"] for body in bodies} == {30}
        assert {body["knn"]["num_candidates"] for body in bodies} == {120}
        # One metadata read for every decision found.
        [mget] = client.mget.call_args_list
        assert {
            (doc["_index"], doc["_id"]) for doc in mget.kwargs["docs"]
        } == {
            ("atf", "A1"),
            ("atf", "A2"),
            ("chambre_penale", "C1"),
            ("vd_tc", "V1"),
        }
        assert {tuple(doc["_source"]) for doc in mget.kwargs["docs"]} == {
            tuple(case_law.HIT_SOURCE_FIELDS)
        }

        # Levels interleaved by rank; the German decision is dropped, the
        # untagged one kept, the one missing from its index left out.
        assert [(hit.source, hit.record_key) for hit in first] == [
            ("atf", "A1"),
            ("chambre_penale", "C1"),
        ]
        atf, penal = first
        assert atf.citation == "ATF 150 IV 1"
        assert atf.level == "federal"
        assert atf.court == "ATF"
        assert atf.score == pytest.approx(0.9)
        assert atf.passages == ("a1 best", "a1 next")
        assert penal.level == "cantonal"
        assert penal.canton == "GE"
        assert empty == []
        assert [(hit.record_key, hit.passages) for hit in third] == [
            ("C1", ("c1 bis",))
        ]

        assert "federal courts failed" in caplog.text
        assert (
            "1 of 4 decisions are not in their case-law index" in caplog.text
        )
        assert SECRET not in caplog.text

    def test_nothing_is_embedded_without_section_chunks(self) -> None:
        embed = FakeEmbedder()
        client = _client([], {}, count=0)
        port = ElasticsearchSimilarCaseLaw(client, embed=embed)

        assert port.similar(["a", "b"], sources=["atf"]) == [[], []]
        assert embed.calls == []
        client.msearch.assert_not_called()

    def test_no_request_without_texts_or_sources(self) -> None:
        embed = FakeEmbedder()
        client = _client([], {})
        port = ElasticsearchSimilarCaseLaw(client, embed=embed)

        assert port.similar(["", " "]) == [[], []]
        assert port.similar(["a"], sources=["unregistered"]) == [[]]
        assert port.similar([]) == []
        client.count.assert_not_called()
        assert embed.calls == []

    def test_only_the_courts_are_searched(self) -> None:
        practice = SourceInfo(
            "ch_admin", "Federal authorities", "administrative", "CH"
        )
        registry = (*REGISTRY, practice)
        by_key = {source.key: source for source in registry}
        client = _client(
            [
                {
                    "hits": {
                        "hits": [
                            _chunk("atf", "A1", 0.9, "court"),
                            _chunk("atf", "A2", 0.8, "tagged as practice"),
                            _chunk("ch_admin", "P1", 0.7, "practice"),
                        ]
                    }
                }
            ],
            {
                ("atf", "A1"): _metadata("A1"),
                ("atf", "A2"): _metadata("A2", level="arbitration"),
                ("ch_admin", "P1"): _metadata("P1"),
            },
        )
        port = ElasticsearchSimilarCaseLaw(client, embed=FakeEmbedder())

        with (
            patch.object(case_law, "SOURCES", registry),
            patch.object(case_law, "source_info", by_key.get),
        ):
            [found] = port.similar(["a"], sources=["atf", "ch_admin"])
            # A practice source alone: nothing to search.
            assert port.similar(["a"], sources=["ch_admin"]) == [[]]

        assert client.count.call_count == 1
        assert client.count.call_args.kwargs["index"] == "atf_sections"
        [header] = client.msearch.call_args.kwargs["searches"][0::2]
        assert header["index"] == "atf_sections"
        assert [hit.record_key for hit in found] == ["A1"]

    def test_default_sources_when_none_are_given(self) -> None:
        client = _client([{"hits": {"hits": []}}], {})
        port = ElasticsearchSimilarCaseLaw(
            client, embed=FakeEmbedder(), default_sources=["echr"]
        )

        assert port.similar(["a"]) == [[]]
        assert client.count.call_args.kwargs["index"] == "echr_sections"

    def test_every_registered_source_by_default(self) -> None:
        client = _client([{"hits": {"hits": []}}] * 3, {})
        port = ElasticsearchSimilarCaseLaw(client, embed=FakeEmbedder())

        port.similar(["a"])

        assert client.count.call_args.kwargs["index"] == ",".join(
            f"{source.key}_sections" for source in REGISTRY
        )

    def test_size_caps_the_decisions_per_text(self) -> None:
        hits = [_chunk("atf", f"A{n}", 1.0 - n / 10, "t") for n in range(5)]
        client = _client(
            [{"hits": {"hits": hits}}],
            {("atf", f"A{n}"): _metadata(f"A{n}") for n in range(5)},
        )
        port = ElasticsearchSimilarCaseLaw(client, embed=FakeEmbedder())

        [found] = port.similar(["a"], sources=["atf"], size=3)

        assert [hit.record_key for hit in found] == ["A0", "A1", "A2"]

    @pytest.mark.parametrize(
        "embed", [FakeEmbedder(fail=True), FakeEmbedder(short=True)]
    )
    def test_texts_that_cannot_be_embedded_raise(
        self, embed: FakeEmbedder, caplog: pytest.LogCaptureFixture
    ) -> None:
        client = _client([], {})
        port = ElasticsearchSimilarCaseLaw(client, embed=embed)

        with pytest.raises(SimilarSearchUnavailable):
            port.similar([SECRET, "b"], sources=["atf"])

        client.msearch.assert_not_called()
        assert SECRET not in caplog.text

    def test_every_sub_search_failing_is_an_outage(self) -> None:
        error = {"error": {"type": "search_phase_execution_exception"}}
        client = _client([error, error], {})
        port = ElasticsearchSimilarCaseLaw(client, embed=FakeEmbedder())

        with pytest.raises(case_law.CaseLawUnavailable):
            port.similar(["a"], sources=["atf", "vd_tc"])

        client.mget.assert_not_called()

    @pytest.mark.parametrize("call", ["count", "msearch", "mget"])
    def test_an_unreachable_cluster_is_an_outage(self, call: str) -> None:
        client = _client(
            [{"hits": {"hits": [_chunk("atf", "A", 1.0, "t")]}}],
            {("atf", "A"): _metadata("A")},
        )
        getattr(client, call).side_effect = ESConnectionError("down")
        port = ElasticsearchSimilarCaseLaw(
            client, embed=FakeEmbedder(), sleep=lambda _: None
        )

        with pytest.raises(case_law.CaseLawUnavailable):
            port.similar(["a"], sources=["atf"])

    def test_it_is_a_similar_case_law_port(self) -> None:
        port = ElasticsearchSimilarCaseLaw(MagicMock(), embed=FakeEmbedder())
        assert isinstance(port, SimilarCaseLawPort)


class TestEmbedding:
    def test_queries_are_embedded_within_the_timeout(self) -> None:
        with patch.object(
            similar, "embed_section_queries", return_value=[[1.0]]
        ) as embed:
            assert similar.embed_queries(["a"]) == [[1.0]]

        embed.assert_called_once_with(["a"], timeout=similar.EMBED_TIMEOUT_S)

    @override_settings(HYBRID_EMBED_ENGINE="hactar")
    def test_section_queries_use_the_index_engine(self) -> None:
        from literev.libs import chroma_utils

        with patch.object(
            chroma_utils, "embed_texts", return_value=[[1.0], [2.0]]
        ) as embed:
            vectors = es_section_retrieval.embed_section_queries(
                ["a", "b"], timeout=3.0
            )

        assert vectors == [[1.0], [2.0]]
        embed.assert_called_once_with(["a", "b"], "hactar", timeout=3.0)


class TestBuildSimilarPort:
    @override_settings(RESEARCH_DENSE_ENABLED=False)
    def test_off_by_default(self) -> None:
        assert build_similar_port(MagicMock()) is None

    @override_settings(
        RESEARCH_DENSE_ENABLED=True,
        RESEARCH_DENSE_K=30,
        RESEARCH_DENSE_NUM_CANDIDATES=120,
        USE_HACTAR_LLM=False,
        HYBRID_EMBED_ENGINE="openai",
    )
    def test_on_with_its_settings(self) -> None:
        client = MagicMock()
        port = build_similar_port(client)

        assert isinstance(port, ElasticsearchSimilarCaseLaw)
        assert port._client is client
        assert port._k == 30
        assert port._num_candidates == 120
        assert build_similar_port(client, enabled=False) is None

    @override_settings(RESEARCH_DENSE_ENABLED=False, USE_HACTAR_LLM=False)
    def test_the_replay_can_switch_it_on(self) -> None:
        assert build_similar_port(MagicMock(), enabled=True) is not None

    @override_settings(
        RESEARCH_DENSE_ENABLED=True,
        USE_HACTAR_LLM=True,
        HYBRID_EMBED_ENGINE="openai",
    )
    def test_a_research_on_hactar_sends_no_text_to_openai(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        assert build_similar_port(MagicMock()) is None
        assert "similar-decision search is off" in caplog.text

    @override_settings(
        RESEARCH_DENSE_ENABLED=True,
        USE_HACTAR_LLM=True,
        HYBRID_EMBED_ENGINE="hactar",
    )
    def test_a_research_on_hactar_keeps_a_hactar_index(self) -> None:
        assert build_similar_port(MagicMock()) is not None


def _local_es_or_skip() -> Elasticsearch:
    """A client for a disposable test cluster, or skip.

    Only ``TEST_ES_URL`` is used, never ``ES_HOST_URL``: tests must not write
    indexes into a shared or production cluster.
    """
    url = os.environ.get("TEST_ES_URL", "")
    if not url:
        pytest.skip("TEST_ES_URL is not set")
    es = Elasticsearch(url, request_timeout=10)
    if not es.ping():
        pytest.skip(f"No Elasticsearch at {url}")
    return es


FEDERAL = "test_research_similar_fed"
CANTONAL = "test_research_similar_ge"
VECTORS = {
    "detention": [1.0, 0.0, 0.0, 0.0],
    "rent": [0.0, 1.0, 0.0, 0.0],
    "dismissal": [0.0, 0.0, 1.0, 0.0],
}


def test_similar_decisions_on_a_real_cluster() -> None:
    es = _local_es_or_skip()
    cantonal_version = f"{CANTONAL}_sections-20261208120000"
    names = [FEDERAL, CANTONAL, f"{FEDERAL}_sections", cantonal_version]
    for name in names:
        es.indices.delete(index=name, ignore_unavailable=True)
    registry = (
        SourceInfo(FEDERAL, "Federal test court", "federal", "CH"),
        SourceInfo(CANTONAL, "Cantonal test court", "cantonal", "GE"),
    )
    try:
        mapping = section_index_mapping(4, index_type="hnsw")
        es.indices.create(index=f"{FEDERAL}_sections", **mapping)
        # The cantonal section index sits behind its ``_sections`` alias.
        es.indices.create(index=cantonal_version, **mapping)
        es.indices.put_alias(
            index=cantonal_version, name=f"{CANTONAL}_sections"
        )
        chunks = [
            (
                f"{FEDERAL}_sections",
                FEDERAL,
                "F1",
                "detention",
                "F1 detention",
            ),
            (f"{FEDERAL}_sections", FEDERAL, "F1", "rent", "F1 rent"),
            (f"{FEDERAL}_sections", FEDERAL, "F2", "dismissal", "F2"),
            (cantonal_version, None, "G1", "detention", "G1 detention"),
        ]
        for number, (index, source, key, topic, text) in enumerate(chunks):
            document: dict[str, Any] = {
                "record_key": key,
                "section": "Majeure",
                "text": text,
                "section_vector": VECTORS[topic],
            }
            if source:
                document["source"] = source
            es.index(index=index, id=str(number), document=document)
        for source, key, language in [
            (FEDERAL, "F1", "fr"),
            (FEDERAL, "F2", "fr"),
            (CANTONAL, "G1", "fr"),
        ]:
            es.index(
                index=source,
                id=key,
                document={
                    "record_key": key,
                    "citation": f"{key}/2026",
                    "language": language,
                    "document_text": "Le texte entier n'est pas relu.",
                },
            )
        es.indices.refresh(index=",".join(names))

        def embed(texts: list[str]) -> list[list[float]]:
            return [VECTORS[text] for text in texts]

        by_key = {source.key: source for source in registry}
        with (
            patch.object(case_law, "SOURCES", registry),
            patch.object(case_law, "source_info", by_key.get),
        ):
            port = ElasticsearchSimilarCaseLaw(
                es, embed=embed, k=3, num_candidates=10
            )
            detention, dismissal = port.similar(
                ["detention", "dismissal"], languages=["fr"], size=5
            )
    finally:
        for name in names:
            es.indices.delete(index=name, ignore_unavailable=True)

    assert [(hit.source, hit.record_key) for hit in detention[:2]] == [
        (FEDERAL, "F1"),
        (CANTONAL, "G1"),
    ]
    federal, cantonal = detention[:2]
    assert federal.citation == "F1/2026"
    assert federal.passages[0] == "F1 detention"
    assert federal.score == pytest.approx(1.0)
    assert cantonal.level == "cantonal"
    assert cantonal.passages == ("G1 detention",)
    assert dismissal[0].record_key == "F2"
