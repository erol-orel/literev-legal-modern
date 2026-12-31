"""Unit tests for the similar-decision search (``libs.research.similar``).

The Elasticsearch client is a mock: these pin the ``knn`` sub-search per court
level, how chunks become one hit per decision with its case-law metadata, and
the errors. One test runs against a disposable cluster (``TEST_ES_URL``, never
``ES_HOST_URL``) and deletes its own indexes.
"""

from __future__ import annotations

import logging
import os

from typing import Any, Iterator
from unittest.mock import MagicMock, patch

import pytest

from elasticsearch import ConnectionError as ESConnectionError
from elasticsearch import Elasticsearch

from literev.libs.research import case_law, similar
from literev.libs.research.similar import (
    chunk_source,
    closest_chunks,
    similar_decisions,
)
from literev.libs.sources import SourceInfo
from lr_search import section_index_mapping

REGISTRY = (
    SourceInfo("atf", "ATF", "federal", "CH"),
    SourceInfo("chambre_penale", "Chambre Penale", "cantonal", "GE"),
    SourceInfo("vd_tc", "Vaud — Tribunal cantonal", "cantonal", "VD"),
    SourceInfo("ch_admin", "Federal authorities", "administrative", "CH"),
)
ERROR = {"error": {"type": "search_phase_execution_exception"}}


@pytest.fixture(autouse=True)
def registry() -> Iterator[None]:
    by_key = {source.key: source for source in REGISTRY}
    with (
        patch.object(case_law, "SOURCES", REGISTRY),
        patch.object(case_law, "source_info", by_key.get),
    ):
        yield


def _chunk(source: str, record_key: str, score: float) -> dict[str, Any]:
    return {
        "_index": f"{source}_sections",
        "_score": score,
        "_source": {"record_key": record_key, "source": source},
    }


def _answer(*hits: dict[str, Any]) -> dict[str, Any]:
    return {"hits": {"hits": list(hits)}}


def _client(
    responses: list[dict[str, Any]],
    documents: dict[tuple[str, str], dict[str, Any]],
) -> MagicMock:
    client = MagicMock()
    client.msearch.return_value = {"responses": responses}

    def mget(docs: list[dict[str, Any]]) -> dict[str, Any]:
        found = []
        for doc in docs:
            source = documents.get((doc["_index"], doc["_id"]))
            found.append(
                {
                    "_id": doc["_id"],
                    "found": source is not None,
                    "_source": source,
                }
            )
        return {"docs": found}

    client.mget.side_effect = mget
    return client


def _metadata(record_key: str, **fields: Any) -> dict[str, Any]:
    return {"record_key": record_key, "citation": record_key, **fields}


def test_source_of_a_chunk() -> None:
    assert chunk_source(_chunk("atf", "A", 1.0)) == "atf"
    assert chunk_source({"_index": "vd_tc_sections", "_source": {}}) == "vd_tc"
    # An index behind the ``<source>_sections`` alias.
    versioned = {"_index": "vd_tc_sections-20261208120000", "_source": {}}
    assert chunk_source(versioned) == "vd_tc"
    assert chunk_source({"_index": "other", "_source": {}}) == ""


def test_a_decision_keeps_its_closest_chunk() -> None:
    hits = [
        _chunk("atf", "A", 0.9),
        _chunk("vd_tc", "V", 0.85),
        _chunk("atf", "B", 0.8),
        _chunk("atf", "A", 0.7),
        _chunk("atf", "", 0.3),
    ]
    assert closest_chunks(hits, {"atf"}) == {
        ("atf", "A"): 0.9,
        ("atf", "B"): 0.8,
    }


def test_one_hit_per_decision_with_its_metadata(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=similar.__name__)
    client = _client(
        [
            _answer(
                _chunk("atf", "A1", 0.9),
                _chunk("atf", "A1", 0.8),
                _chunk("atf", "A2", 0.7),
                _chunk("atf", "A3", 0.6),
            ),
            _answer(
                _chunk("chambre_penale", "C1", 0.95),
                _chunk("vd_tc", "V1", 0.6),
            ),
        ],
        {
            ("atf", "A1"): _metadata("A1", citation="ATF 150 IV 1"),
            # Not a court, by its own metadata.
            ("atf", "A3"): _metadata("A3", level="arbitration"),
            ("chambre_penale", "C1"): _metadata("C1"),
            ("vd_tc", "V1"): _metadata("V1"),
        },
    )

    found = similar_decisions(client, [0.5, 0.25], size=10)

    # One sub-search per court level, none over the practice.
    searches = client.msearch.call_args.kwargs["searches"]
    assert [header["index"] for header in searches[0::2]] == [
        "atf_sections",
        "chambre_penale_sections,vd_tc_sections",
    ]
    assert all(header["ignore_unavailable"] for header in searches[0::2])
    assert searches[1] == {
        "knn": {
            "field": "section_vector",
            "query_vector": [0.5, 0.25],
            "k": 10,
            "num_candidates": 50,
        },
        "size": 10,
        "_source": ["record_key", "source"],
    }
    client.mget.assert_called_once()
    # The levels interleaved by rank; A2 is missing from its index.
    assert [(hit.source, hit.record_key) for hit in found] == [
        ("atf", "A1"),
        ("chambre_penale", "C1"),
        ("vd_tc", "V1"),
    ]
    assert found[0].citation == "ATF 150 IV 1"
    assert found[0].level == "federal"
    assert found[0].score == pytest.approx(0.9)
    assert "1 of 5 decisions are not in their case-law index" in caplog.text


def test_size_caps_the_decisions() -> None:
    client = _client(
        [_answer(*[_chunk("atf", f"A{n}", 1 - n / 10) for n in range(5)])] * 2,
        {("atf", f"A{n}"): _metadata(f"A{n}") for n in range(5)},
    )
    found = similar_decisions(client, [1.0], size=3)
    assert [hit.record_key for hit in found] == ["A0", "A1", "A2"]


def test_no_chunk_reads_no_metadata() -> None:
    client = _client([_answer(), _answer()], {})
    assert similar_decisions(client, [1.0], size=3) == []
    client.mget.assert_not_called()


def test_one_failed_level_leaves_the_others(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _client(
        [ERROR, _answer(_chunk("vd_tc", "V1", 0.6))],
        {("vd_tc", "V1"): _metadata("V1")},
    )
    found = similar_decisions(client, [1.0], size=3)
    assert [hit.record_key for hit in found] == ["V1"]
    assert "federal courts failed" in caplog.text


def test_every_level_failing_is_an_outage() -> None:
    client = _client([ERROR, ERROR], {})
    with pytest.raises(case_law.CaseLawUnavailable):
        similar_decisions(client, [1.0], size=3)
    client.mget.assert_not_called()


@pytest.mark.parametrize("call", ["msearch", "mget"])
def test_an_unreachable_cluster_is_an_outage(call: str) -> None:
    client = _client(
        [_answer(_chunk("atf", "A", 1.0)), _answer()],
        {("atf", "A"): _metadata("A")},
    )
    getattr(client, call).side_effect = ESConnectionError("down")
    with pytest.raises(case_law.CaseLawUnavailable):
        similar_decisions(client, [1.0], size=3, sleep=lambda _: None)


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
    detention, rent = [1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]
    try:
        mapping = section_index_mapping(4, index_type="hnsw")
        es.indices.create(index=f"{FEDERAL}_sections", **mapping)
        # The cantonal section index sits behind its ``_sections`` alias.
        es.indices.create(index=cantonal_version, **mapping)
        es.indices.put_alias(
            index=cantonal_version, name=f"{CANTONAL}_sections"
        )
        chunks = [
            (f"{FEDERAL}_sections", FEDERAL, "F1", detention),
            (f"{FEDERAL}_sections", FEDERAL, "F1", rent),
            (f"{FEDERAL}_sections", FEDERAL, "F2", rent),
            (cantonal_version, None, "G1", detention),
        ]
        for number, (index, source, key, vector) in enumerate(chunks):
            document: dict[str, Any] = {
                "record_key": key,
                "section": "Majeure",
                "text": key,
                "section_vector": vector,
            }
            if source:
                document["source"] = source
            es.index(index=index, id=str(number), document=document)
        for source, key in [
            (FEDERAL, "F1"),
            (FEDERAL, "F2"),
            (CANTONAL, "G1"),
        ]:
            es.index(
                index=source,
                id=key,
                document={"record_key": key, "citation": f"{key}/2026"},
            )
        es.indices.refresh(index=",".join(names))
        by_key = {source.key: source for source in registry}
        with (
            patch.object(case_law, "SOURCES", registry),
            patch.object(case_law, "source_info", by_key.get),
        ):
            found = similar_decisions(es, detention, size=5)
    finally:
        for name in names:
            es.indices.delete(index=name, ignore_unavailable=True)

    assert [(hit.source, hit.record_key) for hit in found[:2]] == [
        (FEDERAL, "F1"),
        (CANTONAL, "G1"),
    ]
    assert found[0].citation == "F1/2026"
    assert found[0].score == pytest.approx(1.0)
    assert found[1].level == "cantonal"
