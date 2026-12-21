from __future__ import annotations

from typing import Any

from literev.libs.collectors import MetaData
from literev.models import Document, Project

# What a project's pipeline starts from: a restarted project is a new
# project with these fields (``literev.tasks.restart_pipeline``).
PIPELINE_FIELDS: tuple[str, ...] = (
    "user",
    "name",
    "creation_date",
    "query",
    "natural_language_query",
    "range_begin_date",
    "range_end_date",
    "total_documents",
    "selected_indices",
    "research",
    "seed_decisions",
)


def pipeline_fields(project: Project) -> dict[str, Any]:
    """The fields a new run of ``project``'s pipeline is created with.

    Parameters
    ----------
    project
        The project to run again.

    Returns
    -------
    dict[str, Any]
        ``Project`` field values, by :data:`PIPELINE_FIELDS`.
    """
    return {name: getattr(project, name) for name in PIPELINE_FIELDS}


def convert_to_target_type(
    value: object | None,
    target_type: type[str] = str,
) -> str:
    """Normalize metadata values before creating a Document row.

    The current pipeline stores the incoming Elasticsearch metadata in text
    fields, so `None` becomes an empty string and everything else is coerced to
    `str`.
    """
    if target_type is not str:
        raise TypeError("convert_to_target_type only supports str targets")
    if value is None:
        return ""
    return str(value)


def document_row(project: Project, document: MetaData) -> Document:
    """The unsaved ``Document`` row of a collected decision."""
    return Document(
        project=project,
        raw_document_id=convert_to_target_type(document.doc_id),
        chamber=document.chamber,
        raw_document_text=convert_to_target_type(document.document_text),
        document_html_text=document.document_html_text,
        decision_date=document.decision_date,
        decision_type=convert_to_target_type(document.decision_type),
        procedure_type=convert_to_target_type(document.procedure_type),
        descriptors=convert_to_target_type(document.descriptors),
        standards=convert_to_target_type(document.standards),
        result=convert_to_target_type(document.result),
        record_key=document.record_key,
        language=convert_to_target_type(document.language),
    )


def create_document_db(project: Project, document: MetaData) -> int:
    """Create and save a document object in the database."""
    new_document = document_row(project, document)
    new_document.save()
    return new_document.id


def update_pp_document(pk: int, pp_corpus: str) -> None:
    document = Document.objects.get(pk=pk)
    document.preprocessed_document = pp_corpus
    document.save()
