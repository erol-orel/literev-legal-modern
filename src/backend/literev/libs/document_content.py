from __future__ import annotations

import re

from collections.abc import Iterable, Iterator
from typing import Any, TypedDict

from django.utils.html import escape
from rapidfuzz import fuzz

from literev.libs.project_workflows import validate_project_access
from literev.libs.statutes import norm_url
from literev.models import Document, ProjectDocumentRAG, User
from lr_legal.legal_refs import NormRef, resolve_citation, resolve_norm_token


class NormRefEntry(TypedDict):
    token: str
    label: str
    url: str | None


class DocumentSummary(TypedDict):
    id: int
    procedure_type: str
    decision_type: str
    decision_date: str | None
    result: str
    standards: str
    standards_refs: list[NormRefEntry]
    language: str


def _url(ref: NormRef | None, language: str) -> str | None:
    """The page of a reference: its own link, else any federal or Geneva
    act's (:func:`literev.libs.statutes.norm_url`)."""
    if ref is None:
        return None
    return ref.url or norm_url(ref.code, ref.article, language or "fr")


def _build_standards_refs(
    standards: str, language: str = "fr"
) -> list[NormRefEntry]:
    """Split the ``;``-separated ``standards`` field into linkable references.

    Each compact token (e.g. ``CO.336c.al1.letb``) becomes
    ``{token, label, url}``; ``url`` is ``None`` for cantonal/unmapped codes
    so the UI shows plain text. Sources that store written citations (the
    ECHR's ``art. 5 § 1 let. e CEDH``) keep them as their label: they are not
    compact tokens, and splitting them on dots would yield ``art``.
    """
    refs: list[NormRefEntry] = []
    for raw in (standards or "").split(";"):
        token = raw.strip()
        if not token:
            continue
        if any(char.isspace() for char in token):
            citation = resolve_citation(token)
            url = _url(citation, language)
            refs.append({"token": token, "label": token, "url": url})
            continue
        ref = resolve_norm_token(token)
        if ref is not None:
            refs.append(
                {
                    "token": token,
                    "label": ref.label,
                    "url": _url(ref, language),
                }
            )
        else:
            refs.append({"token": token, "label": token, "url": None})
    return refs


class DocumentContentPayload(TypedDict):
    document: DocumentSummary
    content: dict[str, Any]


def split_into_sentences(text: str) -> list[str]:
    """Split a text into coarse sentences.

    Parameters
    ----------
    text : str
        Raw text.

    Returns
    -------
    list[str]
        Sentence-like chunks, line breaks read as spaces.
    """
    normalized_text = text.replace("\n", " ")
    return [
        sentence
        for sentence in re.split(r"(?<=[.!?])\s+", normalized_text)
        if sentence
    ]


def _similar_sentences(
    text: str, sentences: list[str], threshold: int = 65
) -> Iterator[tuple[int, int]]:
    """The spans of the sentences of ``text`` that resemble one of
    ``sentences`` (``token_sort_ratio``, from ``threshold``)."""
    for match in re.finditer(r"\S.*?(?:[.!?](?=\s)|\Z)", text, re.DOTALL):
        sentence = " ".join(match[0].split())
        if any(
            fuzz.token_sort_ratio(sentence, target) >= threshold
            for target in sentences
        ):
            yield match.span()


def highlight_passages(text: str, passages: Iterable[str]) -> str:
    """Mark in a decision the passages an answer quotes.

    Parameters
    ----------
    text : str
        The decision's text.
    passages : Iterable[str]
        The passages: marked where they stand word for word, whatever the
        line breaks. For one that does not, the sentences that resemble its
        own are marked.

    Returns
    -------
    str
        HTML: the escaped text, line breaks kept as they are, the passages
        in ``<mark>`` (styled by the frontend's ``legal-prose``).
    """
    spans: list[tuple[int, int]] = []
    reworded: list[str] = []
    for passage in passages:
        words = passage.split()
        if not words:
            continue
        found = re.search(r"\s+".join(map(re.escape, words)), text)
        if found:
            spans.append(found.span())
        else:
            reworded += split_into_sentences(passage)
    if reworded:
        spans += _similar_sentences(text, reworded)
    html: list[str] = []
    position = 0
    for start, end in sorted(spans):
        start = max(start, position)
        if end <= start:  # inside a passage already marked
            continue
        html.append(escape(text[position:start]))
        html.append(f"<mark>{escape(text[start:end])}</mark>")
        position = end
    html.append(escape(text[position:]))
    return "".join(html)


def cited_passages(document_rag: ProjectDocumentRAG) -> list[str]:
    """The passages of its decision an answer rests on.

    An answer in three parts keeps them in ``citation_context``, then a dict
    (the answers of before hold there the chunks they were read from); the
    others quote one, ``citation``.
    """
    passages: list[str] = []
    context = document_rag.citation_context
    if isinstance(context, dict):
        for section in ("Passages", "Mineure-Faits", "Mineure-Subsommation"):
            passages += [str(item) for item in context.get(section, [])]
    return [*passages, document_rag.citation or ""]


def _build_document_summary(document: Document) -> DocumentSummary:
    return {
        "id": document.id,
        "procedure_type": document.procedure_type,
        "decision_type": document.decision_type or "",
        "decision_date": document.decision_date.isoformat()
        if document.decision_date
        else None,
        "result": document.result or "",
        "standards": document.standards or "",
        "standards_refs": _build_standards_refs(
            document.standards or "", document.language or "fr"
        ),
        "language": document.language or "",
    }


def build_document_content_payload(
    user: User,
    document_id: int,
) -> DocumentContentPayload | None:
    document = (
        Document.objects.select_related("project")
        .filter(id=document_id)
        .first()
    )
    if not document:
        return None

    if not validate_project_access(user, document.project_id):
        return None

    return {
        "document": _build_document_summary(document),
        "content": {
            "html_text": document.document_html_text or "",
            "raw_text": document.raw_document_text or "",
        },
    }


def build_highlighted_document_content_payload(
    user: User,
    document_rag_id: int,
) -> DocumentContentPayload | None:
    document_rag = (
        ProjectDocumentRAG.objects.select_related(
            "document", "project_rag__project"
        )
        .filter(id=document_rag_id)
        .first()
    )
    if not document_rag:
        return None

    if not validate_project_access(user, document_rag.project_rag.project_id):
        return None

    raw_document_text = document_rag.document.raw_document_text or ""
    html_text = document_rag.document.document_html_text or ""
    highlighted_text = highlight_passages(
        raw_document_text, cited_passages(document_rag)
    )

    return {
        "document": _build_document_summary(document_rag.document),
        "content": {
            "html_text": html_text,
            "raw_text": raw_document_text,
            "highlighted_text": highlighted_text,
        },
    }


__all__ = [
    "build_document_content_payload",
    "build_highlighted_document_content_payload",
    "cited_passages",
    "highlight_passages",
    "split_into_sentences",
]
