"""Unit tests for the Elasticsearch section-RAG retrieval (Chroma replacement).

The Elasticsearch client is mocked, so these run without a live cluster or
Hactar. They pin the query the retrieval POSTs (a dense ``knn`` query, filtered
to one decision, against the ``<source>_sections`` index) and that the response
is grouped into the same per-section block shape the Chroma path returned.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from literev.libs import es_section_retrieval as esr


def _response() -> dict:
    return {
        "hits": {
            "hits": [
                {"_source": {"section": "Conclusion", "text": "c1"}},
                {"_source": {"section": "Mineure-Faits", "text": "f1"}},
                {"_source": {"section": "Conclusion", "text": "c2"}},
                {"_source": {"section": "Metadata", "text": "ignored"}},
            ]
        }
    }


class TestGetBestSectionChunksEs:
    def test_groups_hits_into_section_blocks(self) -> None:
        client = MagicMock()
        client.search.return_value = _response()
        with patch.object(esr, "_es_client", return_value=client):
            blocks = esr.get_best_section_chunks_es(
                "REC_KEY",
                "le congé est-il valable ?",
                [0.1, 0.2],
                "chambre_civile",
            )
        assert blocks["Conclusion"] == ["c1", "c2"]
        assert blocks["Mineure-Faits"] == ["f1"]
        assert blocks["Majeure"] == []  # present, empty
        assert "Metadata" not in blocks  # unknown section dropped

    def test_queries_the_source_section_index_filtered_to_the_decision(
        self,
    ) -> None:
        client = MagicMock()
        client.search.return_value = {"hits": {"hits": []}}
        with patch.object(esr, "_es_client", return_value=client):
            esr.get_best_section_chunks_es(
                "REC_KEY", "question", [0.3, 0.4], "bundesgericht"
            )
        _, kwargs = client.search.call_args
        assert kwargs["index"] == "bundesgericht_sections"
        body = kwargs["body"]
        knn = body["knn"]
        # dense knn over the section vectors, constrained to this decision only
        assert knn["field"] == "section_vector"
        assert knn["filter"] == [{"term": {"record_key": "REC_KEY"}}]
        # the knn leg carries the caller-provided query vector
        assert knn["query_vector"] == [0.3, 0.4]

    def test_empty_response_yields_all_empty_sections(self) -> None:
        client = MagicMock()
        client.search.return_value = {"hits": {"hits": []}}
        with patch.object(esr, "_es_client", return_value=client):
            blocks = esr.get_best_section_chunks_es(
                "K", "q", [0.0], "chambre_penale"
            )
        assert blocks == {name: [] for name in esr.SECTION_NAMES}


class TestHasSectionIndex:
    def test_true_when_the_section_index_holds_chunks(self) -> None:
        client = MagicMock()
        client.count.return_value = {"count": 42}
        with patch.object(esr, "_es_client", return_value=client):
            assert esr.has_section_index("chambre_civile") is True
        client.count.assert_called_once_with(index="chambre_civile_sections")

    def test_false_when_the_section_index_is_empty(self) -> None:
        client = MagicMock()
        client.count.return_value = {"count": 0}
        with patch.object(esr, "_es_client", return_value=client):
            assert esr.has_section_index("chambre_civile") is False

    def test_false_and_quiet_when_the_index_is_missing(self, caplog) -> None:
        from elasticsearch import NotFoundError

        client = MagicMock()
        client.count.side_effect = NotFoundError(
            "index_not_found_exception", MagicMock(status=404), {}
        )
        with patch.object(esr, "_es_client", return_value=client):
            assert esr.has_section_index("bundesgericht") is False
        assert not [r for r in caplog.records if r.levelname == "WARNING"]

    def test_false_and_warns_on_other_errors(self, caplog) -> None:
        client = MagicMock()
        client.count.side_effect = ConnectionError("cluster down")
        with patch.object(esr, "_es_client", return_value=client):
            assert esr.has_section_index("chambre_penale") is False
        assert any(
            "chambre_penale_sections" in r.getMessage()
            for r in caplog.records
            if r.levelname == "WARNING"
        )


class TestSectionDispatchStore:
    """``has_section_collection`` asks the store the section worker reads."""

    def test_uses_elasticsearch_when_hybrid_retrieval_is_enabled(
        self, settings
    ) -> None:
        from literev.libs import chroma_utils

        settings.HYBRID_RETRIEVAL_ENABLED = True
        with (
            patch.object(esr, "has_section_index", return_value=True) as es,
            patch.object(chroma_utils, "get_chamber_collection") as chroma,
        ):
            assert chroma_utils.has_section_collection("chambre_civile")
        es.assert_called_once_with("chambre_civile")
        chroma.assert_not_called()

    def test_uses_chroma_when_hybrid_retrieval_is_disabled(
        self, settings
    ) -> None:
        from literev.libs import chroma_utils

        settings.HYBRID_RETRIEVAL_ENABLED = False
        collection = MagicMock()
        collection.count.return_value = 3
        with (
            patch.object(esr, "has_section_index") as es,
            patch.object(
                chroma_utils, "get_chamber_collection", return_value=collection
            ),
        ):
            assert chroma_utils.has_section_collection("chambre_civile")
        es.assert_not_called()
