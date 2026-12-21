"""Unit tests for the Elasticsearch section-RAG retrieval.

The Elasticsearch client is mocked, so these run without a live cluster or
Hactar. They pin the query the retrieval POSTs (a dense ``knn`` query, filtered
to one decision, against the ``<source>_sections`` index) and that the response
is grouped into per-section blocks.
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


class TestRagSectionStatus:
    """``rag_section_status`` reports the ``<source>_sections`` indexes."""

    def test_a_chamber_without_section_index_is_flagged(self) -> None:
        from io import StringIO

        from django.core.management import call_command

        from literev.management.commands import rag_section_status

        def has_index(source: str) -> bool:
            return source != "chambre_civile"

        out = StringIO()
        with (
            patch.object(
                rag_section_status, "has_section_index", side_effect=has_index
            ),
            patch.object(
                rag_section_status, "section_index_count", return_value=5
            ),
        ):
            call_command("rag_section_status", stdout=out)

        lines = out.getvalue().splitlines()
        civile = next(
            line for line in lines if "chambre_civile_sections" in line
        )
        assert "generic (fallback)" in civile
        penale = next(
            line for line in lines if "chambre_penale_sections" in line
        )
        assert "SECTION (full)" in penale
        assert any(
            line.startswith("Geneva chambers on the generic fallback")
            and "chambre_civile" in line
            for line in lines
        )


def test_one_client_serves_every_decision() -> None:
    esr._es_client.cache_clear()
    try:
        with patch("elasticsearch.Elasticsearch") as client_class:
            first = esr._es_client()
            second = esr._es_client()
        assert first is second
        client_class.assert_called_once()
    finally:
        esr._es_client.cache_clear()
