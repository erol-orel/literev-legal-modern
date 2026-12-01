"""Keep one document when HUDOC files the same text under two entries.

The French and English entries of a case are normally different texts (the
judgment and its translation). For old Commission decisions they often are
not: both entries point to one bilingual scan of the Decisions and Reports
(byte-identical OCR text), or one entry holds the clean text and the other a
scan of the same decision in the same language, filed under the other
language. :func:`resolve_twins` keeps the best document per case and
language and returns the others as duplicates.
"""

from __future__ import annotations

import hashlib

from dataclasses import dataclass
from typing import Any, Sequence

from lr_echr.records import HudocRecord
from lr_echr.text import language_scores


@dataclass(frozen=True, slots=True)
class Candidate:
    """A mapped document and the HUDOC record it came from.

    Attributes
    ----------
    record
        The record as HUDOC labels it.
    document
        The document from :func:`lr_echr.mapping.map_record` (its
        ``language`` may differ from the label when the text says so).
    """

    record: HudocRecord
    document: dict[str, Any]


def _case_key(candidate: Candidate) -> tuple[Any, ...]:
    numbers = tuple(candidate.document.get("application_numbers") or ())
    if not numbers:
        return ("itemid", candidate.record.itemid)
    return (
        numbers,
        candidate.document.get("decision_date"),
        candidate.record.kind,
    )


def _text_key(candidate: Candidate) -> str:
    text = candidate.document.get("document_text", "")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _quality(candidate: Candidate) -> tuple[bool, bool, bool, bool, int]:
    """Sort key, best last: complete, clean text, right label, longest."""
    document = candidate.document
    text = document.get("document_text", "")
    scores = language_scores(text)
    main_language = max(scores, key=lambda language: scores[language])
    return (
        not document.get("truncated", False),
        not document.get("ocr", False),
        candidate.record.language == document.get("language"),
        candidate.record.language == main_language,
        len(text),
    )


def _best_per(
    candidates: Sequence[Candidate], key: Any
) -> tuple[list[Candidate], dict[int, list[Candidate]]]:
    """Keep the best candidate per ``key``; map each to the ones it beat."""
    groups: dict[Any, list[Candidate]] = {}
    for candidate in candidates:
        groups.setdefault(key(candidate), []).append(candidate)
    kept: list[Candidate] = []
    beaten: dict[int, list[Candidate]] = {}
    for group in groups.values():
        ranked = sorted(group, key=_quality)
        kept.append(ranked[-1])
        beaten[id(ranked[-1])] = ranked[:-1]
    return kept, beaten


def resolve_twins(
    candidates: Sequence[Candidate],
) -> tuple[list[Candidate], list[Candidate]]:
    """Split ``candidates`` into the documents to keep and duplicates.

    Documents are twins when they concern the same application(s), date
    and kind of document and either hold the same text or are in the same
    language. Among twins the kept one is, in order: not truncated, not
    OCR, labelled by HUDOC in the language of its text, the longest. Each
    kept document gets a ``duplicate_itemids`` list (the ids of the
    duplicates it replaces, usually empty) so that a later run can tell
    those ids apart from documents it has never seen.

    Parameters
    ----------
    candidates
        Mapped documents, typically those of one decision date.

    Returns
    -------
    tuple[list[Candidate], list[Candidate]]
        The documents to index (in input order) and the duplicates.
        ``document["duplicate_itemids"]`` is set on every kept candidate.
    """
    kept: list[Candidate] = []
    dropped: list[Candidate] = []
    cases: dict[tuple[Any, ...], list[Candidate]] = {}
    for candidate in candidates:
        cases.setdefault(_case_key(candidate), []).append(candidate)
    for group in cases.values():
        unique_texts, same_text = _best_per(group, _text_key)
        per_language, same_language = _best_per(
            unique_texts, lambda c: c.document.get("language")
        )
        for best in per_language:
            duplicates = list(same_text[id(best)])
            for twin in same_language[id(best)]:
                duplicates += [twin, *same_text[id(twin)]]
            best.document["duplicate_itemids"] = sorted(
                duplicate.record.itemid for duplicate in duplicates
            )
            kept.append(best)
            dropped.extend(duplicates)
    order = {
        id(candidate): index for index, candidate in enumerate(candidates)
    }
    kept.sort(key=lambda candidate: order[id(candidate)])
    return kept, dropped
