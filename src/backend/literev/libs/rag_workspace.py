from __future__ import annotations

import json
import re

from typing import Any, TypedDict

from literev.libs.project_workflows import validate_project_access
from literev.libs.rag_runs import revoke_rag_task
from literev.libs.statutes import norm_url
from literev.models import (
    Document,
    Project,
    ProjectDocumentRAG,
    ProjectRAG,
    ProjectRefinement,
    RefinementIteration,
    TableChoice,
    User,
)
from lr_legal.legal_refs import resolve as resolve_legal_ref


class RagHistoryEntry(TypedDict):
    id: int
    query: str
    status: str
    status_display: str
    valid_answer_count: int
    num_documents: int
    created_at: str
    can_delete: bool


class RagReference(TypedDict):
    id: int
    procedure_type: str


class RagContext(TypedDict, total=False):
    project: dict[str, Any]
    current: dict[str, Any] | None
    history: list[RagHistoryEntry]
    documents_ids: list[int]
    number_documents: int
    refinement: dict[str, int | None]


def _parse_summary_answer(summary_answer: Any) -> dict[str, Any]:
    if isinstance(summary_answer, str):
        try:
            return json.loads(summary_answer)
        except json.JSONDecodeError:
            return {"summary": "", "considerations": []}
    if isinstance(summary_answer, dict):
        return summary_answer
    return {"summary": "", "considerations": []}


def can_delete_rag(user: User, project: Project, rag: ProjectRAG) -> bool:
    """Whether the user may delete the run.

    The project's owner may delete every run; another user who sees the
    project (a viewer it is shared with, ADR 0011, or anyone on a corpus
    project) only the runs they asked.

    Parameters
    ----------
    user : User
        The signed-in user.
    project : Project
        The run's project.
    rag : ProjectRAG
        The run.

    Returns
    -------
    bool
        ``True`` when the user may delete it.
    """
    return user.pk in (project.user_id, rag.user_id)


def _serialize_history(project: Project, user: User) -> list[RagHistoryEntry]:
    history: list[RagHistoryEntry] = []
    for rag in ProjectRAG.objects.filter(project=project).order_by(
        "-created_at"
    ):
        history.append(
            {
                "id": rag.id,
                "query": rag.query,
                "status": rag.status,
                "status_display": rag.get_status_display(),
                "valid_answer_count": rag.valid_answer_count,
                "num_documents": rag.num_documents,
                "created_at": rag.created_at.isoformat(),
                "can_delete": can_delete_rag(user, project, rag),
            }
        )
    return history


def _resolve_references(value: Any, project_id: int) -> list[RagReference]:
    """The project's decisions a summary row refers to, in its order.

    The model writes them as numbers or text (``12``, ``"[12]"``, ``"12,
    15"``): every number is read, and one that is not a decision of the
    project is left out.
    """
    items = value if isinstance(value, list) else [value]
    doc_ids = list(
        dict.fromkeys(
            int(number)
            for item in items
            for number in re.findall(r"[0-9]+", str(item))
        )
    )
    procedure_types = dict(
        Document.objects.filter(
            project_id=project_id, id__in=doc_ids
        ).values_list("id", "procedure_type")
    )
    return [
        {"id": doc_id, "procedure_type": procedure_types[doc_id]}
        for doc_id in doc_ids
        if doc_id in procedure_types
    ]


def _normalize_reference_table(
    rows: Any, project_id: int
) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []

    normalized: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        cleaned: dict[str, Any] = {}
        for key, value in row.items():
            if key == "references":
                cleaned[key] = _resolve_references(value, project_id)
            else:
                cleaned[key] = value
        normalized.append(cleaned)
    return normalized


def _enrich_law_articles(
    rows: Any, project_id: int, lang: str = "fr"
) -> list[dict[str, Any]]:
    """Normalize the law-article rows and attach a canonical statute URL.

    Each row's free-text ``article`` (e.g. ``art. 336c CO``) is resolved to a
    Fedlex deep link for any federal act in force, or to the act's page for
    any Geneva act; other citations keep the plain text (no ``article_url``
    key).
    """
    normalized = _normalize_reference_table(rows, project_id)
    for row in normalized:
        article_text = row.get("article")
        if isinstance(article_text, str) and article_text.strip():
            ref = resolve_legal_ref(article_text, lang)
            url = (
                ref.url or norm_url(ref.code, ref.article, lang)
                if ref is not None
                else None
            )
            if url:
                row["article_url"] = url
    return normalized


def _build_current_rag(
    project_rag: ProjectRAG,
) -> dict[str, Any]:
    summary_data = _parse_summary_answer(project_rag.summary_answer)

    considerations: list[dict[str, Any]] = []
    raw_considerations = summary_data.get("considerations", [])
    if isinstance(raw_considerations, list):
        for item in raw_considerations:
            if isinstance(item, dict):
                considerations.append(
                    {
                        "text": item.get("text", "").strip(),
                        "frequency": item.get("frequency", 0),
                        "percent": item.get("percent", 0.0),
                        "procedure_types": item.get("procedure_types", []),
                    }
                )

    considerations.sort(
        key=lambda entry: float(entry.get("percent", 0.0) or 0.0),
        reverse=True,
    )

    stats = getattr(project_rag, "stats", None)
    counts = {"oui": 0, "non": 0, "peut_etre": 0, "mixte": 0}
    percentages = {"oui": 0, "non": 0, "peut_etre": 0, "mixte": 0}
    show_closed_stats = False

    if stats and stats.classification_stats:
        if "counts" in stats.classification_stats:
            show_closed_stats = True
            counts = stats.classification_stats.get("counts", counts)
            percentages = stats.classification_stats.get(
                "percentages", percentages
            )

    has_confidence_score = False
    # The section-based pipeline (CustomRagAnswersGenerator) stores per-section
    # blocks as a dict in ``citation_context``; the generic pipeline stores a
    # list. Deriving ``has_section_ans`` from what was actually produced keeps
    # the section UI consistent with the pipeline that ran — including federal
    # sources that fall back to the generic manager when section embeddings are
    # absent.
    has_section_ans = False
    first_document_rag = ProjectDocumentRAG.objects.filter(
        project_rag=project_rag
    ).first()
    if first_document_rag:
        has_confidence_score = first_document_rag.confidence_score is not None
        has_section_ans = isinstance(first_document_rag.citation_context, dict)

    return {
        "id": project_rag.id,
        "query": project_rag.query,
        "status": project_rag.status,
        "status_display": project_rag.get_status_display(),
        "summary_text": summary_data.get("summary", ""),
        "considerations": considerations,
        "regle_droit": summary_data.get("regle_droit", ""),
        "key_elements": _normalize_reference_table(
            summary_data.get("key_elements", []), project_rag.project_id
        ),
        "law_articles": _enrich_law_articles(
            summary_data.get("law_articles", []), project_rag.project_id
        ),
        "show_closed_stats": show_closed_stats,
        "counts": counts,
        "percentages": percentages,
        "has_section_ans": has_section_ans,
        "has_confidence_score": has_confidence_score,
        "valid_answer_count": project_rag.valid_answer_count,
        "num_documents": project_rag.num_documents,
    }


def build_rag_context(
    user: User,
    project_id: int,
    rag_id: int | None = None,
) -> RagContext | None:
    project = validate_project_access(user, project_id)
    if not project:
        return None

    documents_ids = list(
        TableChoice.objects.filter(
            project=project, user=user, is_check=True
        ).values_list("document_id", flat=True)
    )

    last_refinement = (
        ProjectRefinement.objects.filter(project=project, owner=user)
        .order_by("-id")
        .first()
    )
    last_iteration = (
        RefinementIteration.objects.filter(refinement=last_refinement)
        .order_by("-id")
        .first()
        if last_refinement
        else None
    )

    current_rag: dict[str, Any] | None = None
    if rag_id:
        project_rag = ProjectRAG.objects.filter(
            project=project, id=rag_id
        ).first()
        if project_rag:
            current_rag = _build_current_rag(project_rag)

    context: RagContext = {
        "project": {
            "id": project.id,
            "name": project.name,
            "natural_language_query": project.natural_language_query or "",
        },
        "current": current_rag,
        "history": _serialize_history(project, user),
        "documents_ids": documents_ids,
        "number_documents": len(documents_ids),
        "refinement": {
            "id": last_refinement.id if last_refinement else None,
            "iteration_id": last_iteration.id if last_iteration else None,
        },
    }
    return context


def delete_rag_entry(user: User, project_id: int, rag_id: int) -> bool:
    """Delete a run of the project and stop its Celery task.

    Parameters
    ----------
    user : User
        The signed-in user.
    project_id : int
        The project the run belongs to.
    rag_id : int
        The run to delete.

    Returns
    -------
    bool
        ``True`` when a run was deleted; ``False`` when there is none the
        user may delete (see :func:`can_delete_rag`).
    """
    project = validate_project_access(user, project_id)
    if not project:
        return False

    rag = ProjectRAG.objects.filter(project=project, id=rag_id).first()
    if rag is None or not can_delete_rag(user, project, rag):
        return False
    rag.delete()
    revoke_rag_task(rag_id)
    return True
