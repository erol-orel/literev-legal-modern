"""Tests for section-vs-generic RAG dispatch (``tasks._section_source_for``).

The section pipeline (structured multi-section answers + rich summary) must be
chosen when the project's single source has a usable ``<source>_sections``
index; a project over several sources must use the generic pipeline (the
section pipeline reads every decision from one source's index); and a missing
chamber index must be surfaced (WARNING) rather than silently
downgrading to the generic pipeline.
"""

from __future__ import annotations

import logging

from unittest import mock

import pytest

from django.contrib.auth.models import User

from literev import tasks
from literev.models import Document, Project, ProjectRAG


def test_returns_source_when_section_index_available() -> None:
    with mock.patch(
        "literev.libs.es_section_retrieval.has_section_index",
        return_value=True,
    ):
        assert (
            tasks._section_source_for(["chambre_penale"]) == "chambre_penale"
        )


def test_returns_none_when_no_section_index() -> None:
    with mock.patch(
        "literev.libs.es_section_retrieval.has_section_index",
        return_value=False,
    ):
        assert tasks._section_source_for(["chambre_penale"]) is None


def test_ignores_sources_outside_section_sources() -> None:
    with mock.patch(
        "literev.libs.es_section_retrieval.has_section_index",
        return_value=True,
    ) as has_coll:
        assert tasks._section_source_for(["not_a_registered_source"]) is None
    has_coll.assert_not_called()


def test_missing_chamber_index_logs_warning(caplog) -> None:
    with mock.patch(
        "literev.libs.es_section_retrieval.has_section_index",
        return_value=False,
    ):
        with caplog.at_level(logging.WARNING):
            tasks._section_source_for(["chambre_civile"])
    assert any(
        "chambre_civile" in record.getMessage()
        and record.levelno >= logging.WARNING
        for record in caplog.records
    ), "expected a WARNING naming the degraded chamber"


def test_mixed_sources_use_the_generic_pipeline() -> None:
    # The section pipeline reads every document from ONE source's index,
    # so a chambre_penale + bundesgericht project would answer half of its
    # decisions without context: it must use the generic pipeline instead,
    # even when both sources have section indexes.
    with mock.patch(
        "literev.libs.es_section_retrieval.has_section_index",
        return_value=True,
    ) as has_coll:
        result = tasks._section_source_for(["chambre_penale", "bundesgericht"])
    assert result is None
    has_coll.assert_not_called()


def test_a_repeated_source_is_still_a_single_source() -> None:
    with mock.patch(
        "literev.libs.es_section_retrieval.has_section_index",
        return_value=True,
    ):
        assert (
            tasks._section_source_for(["chambre_penale", "chambre_penale"])
            == "chambre_penale"
        )


@pytest.mark.django_db
def test_mixed_source_project_rag_answers_every_document_generically(
    user: User,
) -> None:
    project = Project.objects.create(
        user=user,
        name="Mixed",
        query='"détention"',
        selected_indices=["chambre_penale", "bundesgericht"],
    )
    documents = [
        Document.objects.create(project=project, chamber=chamber)
        for chamber in ("ata", "bundesgericht")
    ]
    project_rag = ProjectRAG.objects.create(project=project, query="Q ?")
    document_ids = [document.id for document in documents]

    with (
        mock.patch(
            "literev.libs.es_section_retrieval.has_section_index",
            return_value=True,
        ),
        mock.patch("literev.libs.rag_pdf.RagAnswersManager") as generic,
        mock.patch(
            "literev.libs.rag_pdf.CustomRagAnswersGenerator"
        ) as section,
    ):
        tasks.task_rag_result_table(project_rag.id, document_ids)

    section.assert_not_called()
    generic.assert_called_once_with(
        project_rag_id=project_rag.id, documents_ids=document_ids
    )
    generic.return_value.run_pipeline.assert_called_once_with()
