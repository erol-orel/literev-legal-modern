"""Render a research memo (``LegalResearch.result``) as a Word (.docx) file.

Free of Django imports, like ``libs.report_docx`` whose document setup and
text helpers it reuses; ``python-docx`` is only imported (lazily) by
``report_docx.new_memo_document``. The memo schema is the one in
docs/legal-research.md; every field is optional here, so a stored memo
written before the newer keys still renders. The memo and the question are
cleaned once (``text_cleaning``) before anything is written, so no control
character can reach python-docx.

The memo is exported in two forms (« The note and the full dossier » in
docs/legal-research.md). The **note** (``mode="note"``, the default) follows
the web page's order (``sections``) and says each thing once: page 1
« L'essentiel » (answer, scenarios, amount, the first three things to do,
main risk, chances, reliability, one line on verification), the analysis by
issue with its arguments for and against, the body sections that have
content, « À compléter », then appendices A (the cited decisions as a
table), B (the cited paragraphs) and C (method and verification). The
**full dossier** (``mode="full"``) is the export as it was before the note,
in the order of ``fullSections``: every section and appendix (case law,
statutes, every amount, method and verification), nothing left out. Both end
with the follow-up questions and the disclaimer. The headings, the section
orders and the rules for each section come from ``memo-labels.json``, the
table the web page reads too (``src/frontend/src/lib/memo-labels.json``), so
the two cannot drift apart; the selection rules below mirror
``src/frontend/src/lib/research-memo.ts``: change one, change the other.

Inline ``[L1]`` / ``[S1]`` markers become the references they cite
(``(Art. 429 CPP)``, ``(6B_1234/2020)``) unless the sentence already names
them; source keys become court names and issue ids « question N ».
"""

from __future__ import annotations

import json
import re
import unicodedata

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Sequence
from urllib.parse import quote

from literev.libs.report_docx import (
    as_text,
    document_bytes,
    new_memo_document,
)
from literev.libs.sources import SOURCES_BY_KEY
from literev.libs.text_cleaning import clean_json, clean_text

# The label and order table shared with the web page.
LABELS_FILE = (
    Path(__file__).resolve().parents[4]
    / "frontend"
    / "src"
    / "lib"
    / "memo-labels.json"
)

LEVELS: tuple[str, ...] = (
    "federal",
    "cantonal",
    "international",
    "administrative",
    "arbitration",
)
# Decisions of bodies that are not courts: listed apart, never as case law.
PRACTICE_LEVELS: tuple[str, ...] = ("administrative", "arbitration")
# Source key of the European Court of Human Rights and the credit its terms of
# use require wherever its text is reproduced.
ECHR_SOURCE = "echr"
ECHR_CREDIT = "© ECHR-CEDH"

# Page 1 limits and body limits, as on the web page.
BODY_COMPARABLES = 5
ESSENTIAL_TODO = 5
# Rows of page 1's « À faire » in the note; the others go to « Procédure et
# délais ».
NOTE_TODO = 3
ESSENTIAL_AMOUNT_ITEMS = 3
# Share of a facts summary's words the question must contain for the
# summary to add nothing.
SUMMARY_OVERLAP = 0.5
# How far back a sentence is searched for the reference a marker repeats.
REDUNDANT_WINDOW = 120

_UNITS = ("per_day", "per_month", "total", "percent")
_RATE_UNITS = ("per_day", "per_month")
_QUANTITY_UNITS = ("day", "month")
_KINDS = ("awarded", "claimed", "costs", "other")
_CONFIDENCES = ("high", "medium", "low")
_RATINGS = ("good", "uncertain", "poor")
_STANCES = ("favourable", "adverse", "mixed", "neutral")
# What a case-law search looked for; ``similar`` is a semantic search.
_SEARCH_KINDS = ("forum", "rule", "adverse", "echr", "similar")

_MARKER = re.compile(r"\[\s*([LS]\d+(?:\s*[,;]\s*[LS]\d+)*)\s*\](?!\()")
_MARKER_ID = re.compile(r"[LS]\d+")
_ADJACENT_MARKERS = re.compile(
    r"(\[\s*[LS]\d+(?:\s*[,;]\s*[LS]\d+)*)\s*\]\s*\[\s*"
    r"(?=[LS]\d+(?:\s*[,;]\s*[LS]\d+)*\s*\])"
)
_SOURCE_KEY = re.compile(
    r"(https?://\S+)|(?<![\w/.-])([a-z][a-z0-9]*(?:_[a-z0-9]+)*)(?![\w/-])"
)
_BULLET = re.compile(r"^\s*[-*+•]\s+(.*)$")
_NUMBERED = re.compile(r"^\s*(\d+)[.)]\s+(.*)$")
_HEADING = re.compile(r"^\s*#{1,6}\s+(.*)$")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_CODE = re.compile(r"`([^`]+)`")
_EMPHASIS = re.compile(r"(\*\*[^*]+?\*\*|\*[^*\s](?:[^*]*?[^*\s])?\*)")
_ISO_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_LEADING_NUMBER = re.compile(r"^\s*\d{1,2}[.)]\s+")
_VERSION = re.compile(r"[?&]version=(\d{8})\b")
_WORD = re.compile(r"[^\W\d_]{4,}")
# The number (or range, en dash or hyphen) a figure ends with: ``11'200``,
# ``0-33'600``.
_FIGURE_TAIL = re.compile(
    r"(\d[\d'\u2019.,]*(?:\s*[\u2013-]\s*\d[\d'\u2019.,]*)?)$"
)

_MONTHS: dict[str, tuple[str, ...]] = {
    "fr": (
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
    ),
    "de": (
        "Januar",
        "Februar",
        "März",
        "April",
        "Mai",
        "Juni",
        "Juli",
        "August",
        "September",
        "Oktober",
        "November",
        "Dezember",
    ),
    "it": (
        "gennaio",
        "febbraio",
        "marzo",
        "aprile",
        "maggio",
        "giugno",
        "luglio",
        "agosto",
        "settembre",
        "ottobre",
        "novembre",
        "dicembre",
    ),
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
}
# Group separator, decimal separator and the fewest integer digits that
# are grouped (the web page's Intl.NumberFormat for fr-CH, de-CH, it-CH and
# en-GB).
_NUMBER_FORMATS: dict[str, tuple[str, str, int]] = {
    "fr": ("'", ",", 4),
    "de": ("'", ".", 4),
    "it": ("'", ".", 5),
    "en": (",", ".", 4),
}

# The export modes: the note (the default) and the full dossier.
MODES: tuple[str, ...] = ("note", "full")

_TABLE_STYLE = "Light Grid Accent 1"
_EN_DASH = " \u2013 "
_TIMES = " \u00d7 "
_EM_DASH = " \u2014 "

Memo = dict[str, Any]


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def label_table() -> dict[str, Any]:
    """The label and order table shared with the web page.

    Raises
    ------
    RuntimeError
        When the file is not where the source tree puts it (an image that
        copies ``src/backend`` without ``src/frontend/src/lib``).
    """
    try:
        with LABELS_FILE.open(encoding="utf-8") as handle:
            table: dict[str, Any] = json.load(handle)
    except FileNotFoundError as error:
        raise RuntimeError(
            f"The memo label table {LABELS_FILE} is missing: the Word memo "
            "reads the web page's labels, so src/frontend/src/lib/"
            "memo-labels.json must ship beside src/backend."
        ) from error
    return table


def memo_language(language: Any) -> str:
    """``fr``, ``de`` or ``it`` for a memo in that language, else ``en``."""
    code = text_of(language).lower()[:2]
    return code if code in ("fr", "de", "it") else "en"


def memo_labels(language: Any) -> dict[str, Any]:
    """The memo's labels in its language."""
    labels: dict[str, Any] = label_table()["labels"][memo_language(language)]
    return labels


def memo_sections() -> list[str]:
    """The note's sections in reading order, page 1 first (the web page's)."""
    return list(label_table()["sections"])


def full_sections() -> list[str]:
    """The full dossier's sections in reading order, page 1 first."""
    return list(label_table()["fullSections"])


def annex_sections() -> list[str]:
    """Appendix sections in order."""
    return list(label_table()["annexSections"])


def fill(template: str, **values: Any) -> str:
    """Fill ``{name}`` placeholders of a label."""
    return re.sub(
        r"\{(\w+)\}",
        lambda match: (
            str(values[match.group(1)])
            if match.group(1) in values
            else match.group(0)
        ),
        template,
    )


def plural(forms: dict[str, str], count: float, language: str) -> str:
    """A counted label in the right form (French counts 0 and 1 as one)."""
    one = 0 <= count < 2 if language == "fr" else count == 1
    return fill(forms["one"] if one else forms["other"], count=count)


def format_number(value: float, language: str) -> str:
    """``13'700`` / ``2'500,5`` / ``13,700``, as the web page shows it."""
    group, decimal, min_digits = _NUMBER_FORMATS[language]
    rounded = round(float(value), 2)
    integer, _, fraction = f"{abs(rounded):.2f}".partition(".")
    fraction = fraction.rstrip("0")
    if len(integer) >= min_digits:
        head = len(integer) % 3 or 3
        integer = group.join(
            [integer[:head]]
            + [integer[i : i + 3] for i in range(head, len(integer), 3)]
        )
    text = f"{integer}{decimal}{fraction}" if fraction else integer
    return f"-{text}" if rounded < 0 else text


def format_date(value: Any, language: str) -> str:
    """``1 mars 2021`` / ``1. März 2021``; the raw value when not a date."""
    text = text_of(value)
    match = _ISO_DATE.match(text)
    if not match:
        return text
    year, month, day = (int(part) for part in match.groups())
    if not 1 <= month <= 12:
        return text
    name = _MONTHS[language][month - 1]
    if language == "de":
        return f"{day}. {name} {year}"
    return f"{day} {name} {year}"


def canton_name(code: str, language: str) -> str:
    """The canton's name in the memo language (``GE`` → ``Genève``)."""
    names = label_table()["cantons"].get(code.upper())
    return names.get(language, code) if isinstance(names, dict) else code


# ---------------------------------------------------------------------------
# Reading the memo: every field optional, nothing trusted
# ---------------------------------------------------------------------------


def text_of(value: Any) -> str:
    """Readable text of a memo value, never a Python repr.

    A string as written, a number, the values of a list (``, ``) or of an
    object (`` — ``) joined; ``None`` and booleans are no text. The same
    reading as ``str`` in ``src/frontend/src/api/research.ts``.
    """
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, dict):
        return _EM_DASH.join(
            text for text in (text_of(item) for item in value.values()) if text
        )
    if isinstance(value, (list, tuple)):
        return ", ".join(
            text for text in (text_of(item) for item in value) if text
        )
    if isinstance(value, float):
        if value != value or abs(value) == float("inf"):
            return ""
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
    return as_text(value)


def _record(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _records(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [text for text in (text_of(item) for item in value) if text]


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return (
            number
            if number == number and abs(number) != float("inf")
            else None
        )
    if isinstance(value, str) and re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", value):
        return float(value)
    return None


def _count(value: Any) -> float | None:
    number = _finite(value)
    return number if number is not None and number >= 0 else None


def _one_of(value: Any, allowed: Sequence[str], fallback: str | None) -> Any:
    return value if value in allowed else fallback


def _url(value: Any) -> str:
    text = text_of(value)
    return text if re.match(r"^https?://", text, re.IGNORECASE) else ""


def _decision(raw: dict[str, Any]) -> dict[str, Any]:
    former_law = raw.get("former_law") is True
    cited_in_body = raw.get("cited_in_body")
    return {
        "id": text_of(raw.get("id")),
        "source": text_of(raw.get("source")),
        "record_key": text_of(raw.get("record_key")),
        "court": text_of(raw.get("court")),
        "level": _one_of(raw.get("level"), LEVELS, "cantonal"),
        "canton": text_of(raw.get("canton")),
        "citation": text_of(raw.get("citation")),
        "decision_date": text_of(raw.get("decision_date")),
        "url": _url(raw.get("url")),
        "holding": text_of(raw.get("holding")),
        "outcome": text_of(raw.get("outcome")),
        "facts": text_of(raw.get("facts")),
        "relevance": text_of(raw.get("relevance")),
        "pinpoint": text_of(raw.get("pinpoint")),
        "quote": text_of(raw.get("quote")),
        "quote_verified": raw.get("quote_verified") is True,
        "points": [
            {
                "rule": text_of(point.get("rule")),
                "quote": text_of(point.get("quote")),
                "pinpoint": text_of(point.get("pinpoint")),
                "quote_verified": point.get("quote_verified") is True,
            }
            for point in _records(raw.get("points"))
        ],
        "cited": _strings(raw.get("cited")),
        "amounts": [
            {
                "amount": _finite(amount.get("amount")),
                "currency": text_of(amount.get("currency")),
                "unit": _one_of(amount.get("unit"), _UNITS, "total"),
                "kind": _one_of(amount.get("kind"), _KINDS, None),
                "context": text_of(amount.get("context")),
                "days": _count(amount.get("days")),
                "months": _count(amount.get("months")),
                "basis": text_of(amount.get("basis")),
            }
            for amount in _records(raw.get("amounts"))
            if _finite(amount.get("amount")) is not None
        ],
        "stance": _one_of(raw.get("stance"), _STANCES, None),
        "relevance_level": _one_of(
            raw.get("relevance_level"), _CONFIDENCES, None
        ),
        "issues": _strings(raw.get("issues")),
        "leading": raw.get("leading") is True,
        "former_law": former_law,
        "former_law_note": text_of(raw.get("former_law_note"))
        if former_law
        else "",
        "cited_in_body": cited_in_body
        if isinstance(cited_in_body, bool)
        else None,
    }


def _rate(raw: Any) -> dict[str, Any] | None:
    rate = _record(raw)
    amount = _finite(rate.get("amount"))
    if amount is None:
        return None
    return {
        "amount": amount,
        "currency": text_of(rate.get("currency")),
        "unit": _one_of(rate.get("unit"), _RATE_UNITS, "per_day"),
        "citations": _strings(rate.get("citations")),
    }


def _calculation(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    # Only an explicit true counts: an undetermined figure is never shown.
    determined = raw.get("determined") is True

    def figure(value: Any) -> float | None:
        return _finite(value) if determined else None

    components = [
        {
            "label": text_of(item.get("label")),
            "basis": text_of(item.get("basis")),
            "quantity": _count(item.get("quantity")),
            "quantity_high": _count(item.get("quantity_high")),
            "unit": _one_of(item.get("unit"), _QUANTITY_UNITS, "day"),
            "rate": _rate(item.get("rate")),
            "low_rate": _rate(item.get("low_rate")),
            "low": figure(item.get("low")),
            "high": figure(item.get("high")),
            "citations": _strings(item.get("citations")),
        }
        for item in _records(raw.get("components"))
    ]
    calculation = {
        "text": text_of(raw.get("text")),
        "basis": text_of(raw.get("basis")),
        "components": [c for c in components if c["label"] or c["rate"]],
        "days": _count(raw.get("days")),
        "rate": _rate(raw.get("rate")),
        "low_rate": _rate(raw.get("low_rate")),
        "low": figure(raw.get("low")),
        "high": figure(raw.get("high")),
        "currency": text_of(raw.get("currency")),
        "interest": text_of(raw.get("interest")),
        "citations": _strings(raw.get("citations")),
        "determined": determined,
        "reason": text_of(raw.get("reason")),
        # The figure is the unreduced rate (« CHF 27'400 avant réduction »).
        "ceiling": determined and raw.get("ceiling") is True,
    }
    has_figure = (
        calculation["low"] is not None or calculation["high"] is not None
    )
    shown = (
        calculation["text"]
        or calculation["reason"]
        or calculation["components"]
        or has_figure
    )
    return calculation if shown else None


def _int_or_none(value: Any) -> int | None:
    number = _count(value)
    return None if number is None else int(number)


def _verification(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    counts = [
        _count(raw.get(key))
        for key in (
            "citations_total",
            "citations_verified",
            "quotes_total",
            "quotes_verified",
        )
    ]
    if any(value is None for value in counts):
        return None
    citations_total, citations_verified, quotes_total, quotes_verified = (
        int(value or 0) for value in counts
    )
    return {
        "citations_total": citations_total,
        "citations_verified": min(citations_verified, citations_total),
        "quotes_total": quotes_total,
        "quotes_verified": min(quotes_verified, quotes_total),
        # Older memos have no counts: unknown, not zero.
        "removed": _int_or_none(raw.get("removed")),
        "unverified": _int_or_none(raw.get("unverified")),
        "unsupported_statements": _strings(raw.get("unsupported_statements")),
        "warnings": _strings(raw.get("warnings")),
    }


def _assessment(raw: Any) -> dict[str, Any]:
    assessment = _record(raw)
    chances = _record(assessment.get("chances"))
    confidence = _record(assessment.get("confidence"))
    next_action = _record(assessment.get("next_action"))
    return {
        "scenarios": [
            scenario
            for scenario in (
                {
                    "id": text_of(item.get("id")),
                    "condition": text_of(item.get("condition")),
                    "outcome": text_of(item.get("outcome")),
                    "amount_range": text_of(item.get("amount_range")),
                    "citations": _strings(item.get("citations")),
                }
                for item in _records(assessment.get("scenarios"))
            )
            if scenario["condition"] or scenario["outcome"]
        ],
        "chances": {
            "rating": chances["rating"],
            "reason": text_of(chances.get("reason")),
        }
        if chances.get("rating") in _RATINGS
        else None,
        "confidence": {
            "level": confidence["level"],
            "reason": text_of(confidence.get("reason")),
        }
        if confidence.get("level") in _CONFIDENCES
        else None,
        "next_action": {
            "action": text_of(next_action.get("action")),
            "deadline": text_of(next_action.get("deadline")),
            "deadline_short": "",
            "trigger": "",
            "authority": "",
            "citations": _strings(next_action.get("citations")),
        }
        if text_of(next_action.get("action"))
        else None,
    }


def _search_queries(value: Any) -> list[dict[str, Any]]:
    queries = [
        {
            "language": text_of(query.get("language")),
            "query": text_of(query.get("query")),
            "kind": _one_of(query.get("kind"), _SEARCH_KINDS, None),
            "issues": _strings(query.get("issues")),
        }
        for query in _records(value)
    ]
    return [query for query in queries if query["query"]]


def _texted(value: Any, key: str = "text") -> list[dict[str, Any]]:
    return [
        {
            "text": text_of(item.get(key)),
            "citations": _strings(item.get("citations")),
        }
        for item in _records(value)
    ]


def _article_text(value: Any) -> str:
    """An article's text, its paragraphs on their own lines.

    Line breaks separate the paragraphs, so they are kept; a list holds one
    paragraph per item.
    """
    if isinstance(value, (list, tuple)):
        return "\n".join(text for text in map(text_of, value) if text)
    return text_of(value)


def normalize_memo(raw: Any) -> Memo:
    """Every memo field with an empty default of the right shape.

    The same reading as ``normalizeMemo`` in ``src/frontend/src/api/research.ts``:
    an amount that is not a number is dropped, flags count only when
    explicitly true, unknown kinds and levels fall back.
    """
    memo = _record(raw)
    facts = _record(memo.get("facts"))
    amounts = _record(memo.get("amounts"))
    arguments = _record(memo.get("arguments"))
    prep = _record(memo.get("court_preparation"))
    trace = _record(memo.get("search_trace"))
    draft = _record(memo.get("draft"))
    comparables = []
    for row in _records(amounts.get("comparables")):
        amount = _finite(row.get("amount"))
        if amount is None:
            continue
        comparables.append(
            {
                "source_id": text_of(row.get("source_id")),
                "court": text_of(row.get("court")),
                "year": _count(row.get("year")),
                "amount": amount,
                "currency": text_of(row.get("currency")),
                "unit": _one_of(row.get("unit"), _UNITS, "total"),
                "canton": text_of(row.get("canton")),
                "kind": _one_of(row.get("kind"), _KINDS, None),
                "days": _count(row.get("days")),
                "months": _count(row.get("months")),
                "daily_rate": _finite(row.get("daily_rate")),
                "basis": text_of(row.get("basis")),
                "context": text_of(row.get("context")),
            }
        )
    levels = _record(trace.get("levels"))
    return {
        "language": text_of(memo.get("language")) or "fr",
        "title": text_of(memo.get("title")),
        "short_answer": text_of(memo.get("short_answer")),
        "assessment": _assessment(memo.get("assessment")),
        "facts": {
            "established": _strings(facts.get("established")),
            "summary": text_of(facts.get("summary")),
            "assumptions": _strings(facts.get("assumptions")),
            "missing_facts": _strings(facts.get("missing_facts")),
        },
        "issues": [
            {
                "id": text_of(issue.get("id")),
                "question": text_of(issue.get("question")),
                "analysis": text_of(issue.get("analysis")),
                "conclusion": text_of(issue.get("conclusion")),
                "confidence": _one_of(
                    issue.get("confidence"), _CONFIDENCES, "medium"
                ),
                "citations": _strings(issue.get("citations")),
            }
            for issue in _records(memo.get("issues"))
        ],
        "legal_bases": [
            {
                "id": text_of(basis.get("id")),
                "label": text_of(basis.get("label")),
                "act": text_of(basis.get("act")),
                "article": text_of(basis.get("article")),
                "paragraph": text_of(basis.get("paragraph")),
                "letter": text_of(basis.get("letter")),
                "heading": text_of(basis.get("heading")),
                # Line breaks separate the paragraphs: keep them.
                "text": _article_text(basis.get("text")),
                "url": _url(basis.get("url")),
                "sr": text_of(basis.get("sr")),
                "canton": text_of(basis.get("canton")),
                "relevance": text_of(basis.get("relevance")),
            }
            for basis in _records(memo.get("legal_bases"))
        ],
        "case_law": [
            _decision(item) for item in _records(memo.get("case_law"))
        ],
        "amounts": {
            "summary": text_of(amounts.get("summary")),
            "calculation": _calculation(amounts.get("calculation")),
            "items": [
                {
                    "label": text_of(item.get("label")),
                    "value": text_of(item.get("value")),
                    "citations": _strings(item.get("citations")),
                    "days": _count(item.get("days")),
                    "basis": text_of(item.get("basis")),
                }
                for item in _records(amounts.get("items"))
            ],
            "comparables": comparables,
        },
        "arguments": {
            "for": _texted(arguments.get("for")),
            "against": _texted(arguments.get("against")),
        },
        "procedure": [
            {
                "step": text_of(step.get("step")),
                "details": text_of(step.get("details")),
                "deadline": text_of(step.get("deadline")),
                "deadline_short": text_of(step.get("deadline_short")),
                "trigger": text_of(step.get("trigger")),
                "authority": text_of(step.get("authority")),
                "citations": _strings(step.get("citations")),
            }
            for step in _records(memo.get("procedure"))
        ],
        "court_preparation": {
            key: _strings(prep.get(key))
            for key in (
                "checklist",
                "evidence",
                "client_questions",
                "pleading_outline",
            )
        },
        "next_steps": [
            {
                "action": text_of(step.get("action")),
                "deadline": text_of(step.get("deadline")),
                "deadline_short": text_of(step.get("deadline_short")),
                "trigger": text_of(step.get("trigger")),
                "authority": text_of(step.get("authority")),
                "forfeiture": step.get("forfeiture") is True,
                "citations": _strings(step.get("citations")),
            }
            for step in _records(memo.get("next_steps"))
            if text_of(step.get("action"))
        ],
        "to_complete": [
            theme
            for theme in (
                {
                    "theme": text_of(item.get("theme")),
                    "stakes": text_of(item.get("stakes")),
                    "questions": _strings(item.get("questions")),
                    "documents": _strings(item.get("documents")),
                }
                for item in _records(memo.get("to_complete"))
            )
            if theme["theme"] or theme["questions"] or theme["documents"]
        ],
        "risks": _strings(memo.get("risks")),
        "conclusions": _strings(memo.get("conclusions")),
        "draft": {
            "title": text_of(draft.get("title")),
            "outline": _strings(draft.get("outline")),
        }
        if _strings(draft.get("outline"))
        else None,
        "gaps": _strings(memo.get("gaps")),
        "follow_up_questions": _strings(memo.get("follow_up_questions")),
        "verification": _verification(memo.get("verification")),
        "search_trace": {
            "queries": _search_queries(trace.get("queries")),
            "dropped": _search_queries(trace.get("dropped")),
            "similar": _search_queries(trace.get("similar")),
            "forum_canton": text_of(trace.get("forum_canton")),
            "regime_changes": [
                {
                    "act": text_of(change.get("act")),
                    "since": text_of(change.get("since")),
                }
                for change in _records(trace.get("regime_changes"))
                if text_of(change.get("since"))
            ],
            "sources_searched": _strings(trace.get("sources_searched")),
            "sources_without_results": _strings(
                trace.get("sources_without_results")
            ),
            "levels": {
                level: {
                    key: _count(_record(levels[level]).get(key))
                    for key in ("found", "read", "retained")
                }
                for level in LEVELS
                if isinstance(levels.get(level), dict)
            },
            "decisions_considered": _count(trace.get("decisions_considered")),
            "statutes_considered": _count(trace.get("statutes_considered")),
        },
        "disclaimer": text_of(memo.get("disclaimer")),
    }


# ---------------------------------------------------------------------------
# Citations and text cleaning
# ---------------------------------------------------------------------------


def statute_label(basis: dict[str, Any]) -> str:
    """``Art. 429 al. 1 CPP``: the basis's label, else article and act."""
    if basis["label"]:
        return str(basis["label"])
    parts = [
        f"Art. {basis['article']}" if basis["article"] else "",
        basis["act"],
    ]
    return " ".join(part for part in parts if part)


def classified_number(basis: dict[str, Any], labels: dict[str, Any]) -> str:
    """``RS 312.0``, or ``rsGE E 5 10`` for a Geneva article."""
    label = "genevaNumber" if basis["canton"] == "GE" else "classifiedNumber"
    return fill(labels[label], sr=basis["sr"])


def decision_label(decision: dict[str, Any]) -> str:
    """The decision's citation, else its key or court."""
    return str(
        decision["citation"] or decision["record_key"] or decision["court"]
    )


def citation_index(memo: Memo) -> dict[str, dict[str, str]]:
    """Each statute and decision by its memo id: kind, label, article, act."""
    index: dict[str, dict[str, str]] = {}
    for basis in memo["legal_bases"]:
        if basis["id"]:
            index[basis["id"]] = {
                "kind": "statute",
                "label": statute_label(basis),
                "article": basis["article"],
                "act": basis["act"],
            }
    for decision in memo["case_law"]:
        if decision["id"]:
            index[decision["id"]] = {
                "kind": "decision",
                "label": decision_label(decision),
                "article": "",
                "act": "",
            }
    return index


def _normalize_reference(text: str) -> str:
    text = re.sub("[\u00a0\u202f]", " ", text)
    text = re.sub(r"\b(?:BGE|DTF)\b", "ATF", text)
    return re.sub(r"\s+", " ", text).lower().strip()


def citation_is_redundant(target: dict[str, str], before: str) -> bool:
    """Whether the sentence names the cited reference just before the marker."""
    window = _normalize_reference(before[-REDUNDANT_WINDOW:])
    if not window:
        return False
    if target["kind"] == "statute" and target["article"]:
        act = (
            rf"[^;]{{0,40}}?\b{re.escape(target['act'].lower())}(?!\w)"
            if target["act"]
            else ""
        )
        pattern = (
            rf"\bart\.?\s*{re.escape(target['article'].lower())}(?!\w){act}"
        )
        return re.search(pattern, window) is not None
    label = _normalize_reference(target["label"])
    return bool(label) and label in window


def citation_text(
    ids: Iterable[str], before: str, index: dict[str, dict[str, str]]
) -> str:
    """`` (Art. 429 CPP; 6B_1/2020)``: the references a marker cites.

    Unknown ids and references the sentence already names are left out.
    """
    labels: list[str] = []
    for key in ids:
        target = index.get(key)
        if target is None or citation_is_redundant(target, before):
            continue
        if target["label"] not in labels:
            labels.append(target["label"])
    if not labels:
        return ""
    space = "" if before == "" or before[-1].isspace() else " "
    return f"{space}({'; '.join(labels)})"


def marker_ids(text: str) -> list[str]:
    """Ids cited by ``[L1]`` / ``[S1]`` markers in a text."""
    return [
        key
        for match in _MARKER.finditer(text)
        for key in _MARKER_ID.findall(match.group(1))
    ]


def extra_citations(ids: Iterable[str], *texts: str) -> list[str]:
    """Citations of an item that its text does not already mark."""
    marked = {key for text in texts for key in marker_ids(text)}
    return [key for key in ids if key not in marked]


def strip_numbering(text: str) -> str:
    """Leading numbering the engine wrote itself (no « 1. 1. »)."""
    return _LEADING_NUMBER.sub("", text, count=1)


def _dedupe_key(text: str) -> str:
    text = re.sub(r"\[[^\]]*\]", "", text).lower()
    return re.sub(r"[\W_]+", " ", text).strip()


def dedupe(items: Iterable[Any], text: Any = None) -> list[Any]:
    """Items in order, those already listed (same words) left out."""
    seen: set[str] = set()
    kept: list[Any] = []
    for item in items:
        key = _dedupe_key(text(item) if text else item)
        if not key or key in seen:
            continue
        seen.add(key)
        kept.append(item)
    return kept


def source_list_note(text: str) -> tuple[str, list[str]] | None:
    """A note listing source keys (« … dans : a, b, c »): its prefix and keys."""
    match = re.match(r"^([\s\S]*?)\s*:\s*([\s\S]+?)\.?\s*$", text)
    if not match:
        return None
    tokens = [token for token in re.split(r"\s*,\s*", match.group(2)) if token]
    keys = [
        token for token in tokens if re.fullmatch(r"[a-z][a-z0-9_]*", token)
    ]
    if len(tokens) < 3 or len(keys) < len(tokens) * 0.8:
        return None
    return match.group(1), keys


def source_name(key: str) -> str:
    """A source key's court name (``chambre_penale`` → its label)."""
    info = SOURCES_BY_KEY.get(key)
    return info.label if info else key


def issue_number_map(memo: Memo) -> dict[str, int]:
    """Issue id (``I2``) → its number in the memo, as the analysis heads it."""
    numbers: dict[str, int] = {}
    for position, issue in enumerate(memo["issues"], start=1):
        if issue["id"] and issue["id"] not in numbers:
            numbers[issue["id"]] = position
    return numbers


def clean_memo_text(
    text: str, issue_numbers: dict[str, int], labels: dict[str, Any]
) -> str:
    """Text written for the engine, in a lawyer's words.

    Adjacent markers merge (``[S1] [S2]`` → ``[S1, S2]``), source keys become
    court names, issue ids « question N », doubled guillemets merge.
    """
    if not text:
        return text
    out = re.sub(r"«\s*«", "«", text)
    out = re.sub(r"»\s*»", "»", out)
    previous = None
    while previous != out:
        previous = out
        out = _ADJACENT_MARKERS.sub(r"\1, ", out)

    def source(match: re.Match[str]) -> str:
        if match.group(1) or not match.group(2):
            return match.group(0)
        info = SOURCES_BY_KEY.get(match.group(2))
        return info.label if info else match.group(0)

    out = _SOURCE_KEY.sub(source, out)
    if not issue_numbers:
        return out

    def numbered(match: re.Match[str], template: str) -> str:
        number = issue_numbers.get(match.group(match.lastindex or 0))
        if number is None:
            return match.group(0)
        return template.format(word=match.group(1), n=number)

    if str(labels["locale"]).startswith("fr"):
        out = re.sub(
            r"\bl['\u2019]issue\s+(I\d+)\b",
            lambda m: (
                f"la question {issue_numbers[m.group(1)]}"
                if m.group(1) in issue_numbers
                else m.group(0)
            ),
            out,
        )
    out = re.sub(
        r"\b(questions?|issues?|Fragen?|Rechtsfragen?|questioni|questione)\s+(I\d+)\b",
        lambda m: numbered(m, "{word} {n}"),
        out,
        flags=re.IGNORECASE,
    )
    return re.sub(
        r"\b(I\d+)\b",
        lambda m: (
            fill(labels["issueInText"], n=issue_numbers[m.group(1)])
            if m.group(1) in issue_numbers
            else m.group(0)
        ),
        out,
    )


# ---------------------------------------------------------------------------
# What each section shows (mirrors src/frontend/src/lib/research-memo.ts)
# ---------------------------------------------------------------------------


def body_texts(memo: Memo) -> list[str]:
    """Every text of the memo's body: page 1 and sections 8 to 15."""
    a = memo["assessment"]
    calc = memo["amounts"]["calculation"] or {}
    prep = memo["court_preparation"]
    draft = memo["draft"] or {"title": "", "outline": []}
    texts: list[str] = [memo["short_answer"]]
    for scenario in a["scenarios"]:
        texts += [
            scenario["condition"],
            scenario["outcome"],
            scenario["amount_range"],
        ]
    texts += [
        (a["chances"] or {}).get("reason", ""),
        (a["confidence"] or {}).get("reason", ""),
        (a["next_action"] or {}).get("action", ""),
        (a["next_action"] or {}).get("deadline", ""),
    ]
    for step in memo["next_steps"]:
        texts += [
            step["action"],
            step["deadline"],
            step["trigger"],
            step["authority"],
        ]
    texts += [calc.get("text", ""), calc.get("reason", "")]
    for component in calc.get("components", []):
        texts += [component["label"], component["basis"]]
    texts += [calc.get("interest", ""), memo["amounts"]["summary"]]
    for item in memo["amounts"]["items"]:
        texts += [item["label"], item["value"], item["basis"]]
    texts += [memo["facts"]["summary"], *memo["facts"]["assumptions"]]
    texts += memo["facts"]["established"]
    texts += memo["facts"]["missing_facts"]
    for issue in memo["issues"]:
        texts += [issue["question"], issue["analysis"], issue["conclusion"]]
    texts += [arg["text"] for arg in memo["arguments"]["for"]]
    texts += [arg["text"] for arg in memo["arguments"]["against"]]
    texts += memo["risks"]
    for step in memo["procedure"]:
        texts += [
            step["step"],
            step["details"],
            step["deadline"],
            step["trigger"],
            step["authority"],
        ]
    texts += prep["evidence"] + prep["checklist"] + prep["client_questions"]
    texts += prep["pleading_outline"] + memo["conclusions"]
    texts += [draft["title"], *draft["outline"], *memo["gaps"]]
    return [text for text in texts if text]


def calculation_citations(calc: dict[str, Any] | None) -> list[str]:
    """Every source the calculation cites: its own, its parts', its rates'."""
    if not calc:
        return []
    rates = [calc["rate"], calc["low_rate"]]
    ids = list(calc["citations"])
    for component in calc["components"]:
        ids += component["citations"]
        rates += [component["rate"], component["low_rate"]]
    return ids + [key for rate in rates if rate for key in rate["citations"]]


def body_citation_ids(memo: Memo) -> set[str]:
    """Ids the memo's body cites, by marker or in a ``citations`` list."""
    a = memo["assessment"]
    ids = {key for text in body_texts(memo) for key in marker_ids(text)}
    lists: list[list[str]] = [s["citations"] for s in a["scenarios"]]
    lists.append((a["next_action"] or {}).get("citations", []))
    lists += [s["citations"] for s in memo["next_steps"]]
    lists.append(calculation_citations(memo["amounts"]["calculation"]))
    lists += [i["citations"] for i in memo["amounts"]["items"]]
    lists += [i["citations"] for i in memo["issues"]]
    lists += [arg["citations"] for arg in memo["arguments"]["for"]]
    lists += [arg["citations"] for arg in memo["arguments"]["against"]]
    lists += [s["citations"] for s in memo["procedure"]]
    for citations in lists:
        ids.update(citations)
    return ids


def law_as_of(memo: Memo) -> str:
    """The newest statute version read (``?version=`` of Fedlex links)."""
    versions = sorted(
        match.group(1)
        for basis in memo["legal_bases"]
        if (match := _VERSION.search(basis["url"]))
    )
    if not versions:
        return ""
    latest = versions[-1]
    return f"{latest[:4]}-{latest[4:6]}-{latest[6:]}"


def header_facts(memo: Memo, created_at: datetime | None) -> list[str]:
    """Forum canton, date of the research, law in force at."""
    language = memo_language(memo["language"])
    labels = memo_labels(language)
    canton = memo["search_trace"]["forum_canton"]
    as_of = law_as_of(memo)
    facts = [
        f"{labels['forumCanton']}{labels['colon']}{canton_name(canton, language)}"
        if canton
        else "",
        fill(
            labels["researchDate"],
            date=format_date(created_at.date().isoformat(), language),
        )
        if created_at is not None
        else "",
        fill(labels["lawAsOf"], date=format_date(as_of, language))
        if as_of
        else "",
    ]
    return [fact for fact in facts if fact]


def todo_rows(memo: Memo) -> list[dict[str, Any]]:
    """« À faire »: the next steps (forfeiture first), else the next action.

    Older memos have a single next action: it comes first, followed by the
    procedure steps that carry a deadline, so a deadline that forfeits a
    right still shows on page 1.
    """
    if memo["next_steps"]:
        # Stable: the engine's order within each group.
        return sorted(memo["next_steps"], key=lambda s: not s["forfeiture"])
    next_action = memo["assessment"]["next_action"]
    rows: list[dict[str, Any]] = (
        [{**next_action, "forfeiture": False}] if next_action else []
    )
    for step in memo["procedure"]:
        if len(rows) >= ESSENTIAL_TODO:
            break
        if not step["deadline"] or not step["step"]:
            continue
        key = _dedupe_key(strip_numbering(step["step"]))
        if any(
            _dedupe_key(strip_numbering(row["action"])) == key for row in rows
        ):
            continue
        rows.append(
            {
                "action": strip_numbering(step["step"]),
                "deadline": step["deadline"],
                "deadline_short": step["deadline_short"],
                "trigger": step["trigger"],
                "authority": step["authority"],
                "forfeiture": False,
                "citations": step["citations"],
            }
        )
    return rows


def essential_amount(memo: Memo) -> tuple[str, Any] | None:
    """« Montant » on page 1: the checked calculation, else the first items."""
    calculation = memo["amounts"]["calculation"]
    if calculation:
        return "calculation", calculation
    items = [item for item in memo["amounts"]["items"] if item["value"]]
    return ("items", items[:ESSENTIAL_AMOUNT_ITEMS]) if items else None


def _message_patterns(
    group: str, language: str
) -> list[tuple[str, re.Pattern[str]]]:
    patterns: list[tuple[str, re.Pattern[str]]] = []
    for kind, messages in label_table()[group].items():
        for templates in messages.values():
            parts = re.split(r"\{\w+\}", templates[language])
            body = r"[\s\S]+?".join(re.escape(part) for part in parts)
            patterns.append((kind, re.compile(rf"^{body}$")))
    return patterns


def _count_warnings(memo: Memo, group: str) -> dict[str, int]:
    patterns = _message_patterns(group, memo_language(memo["language"]))
    counts: dict[str, int] = {}
    for warning in (memo["verification"] or {}).get("warnings", []):
        for kind, pattern in patterns:
            if pattern.match(warning.strip()):
                counts[kind] = counts.get(kind, 0) + 1
                break
    return counts


def _figure_key(before: str) -> str:
    """What a marked figure is: its last number, else its last three words."""
    text = re.sub(r"(\s*\[[^\]]*\])+\s*$", "", before)
    text = re.sub(r"[*_]", "", text).strip()
    tail = _FIGURE_TAIL.search(text)
    if tail:
        key = re.sub(r"[\s'\u2019]", "", tail.group(1)).replace("\u2013", "-")
        return re.sub(r"[.,]$", "", key)
    return " ".join(text.lower().split()[-3:])


def _count_figures(texts: Iterable[str], marker: str) -> int:
    """How many distinct figures a marker flags (older memos).

    An amount the answer, the calculation and a scenario all repeat is one
    figure to check.
    """
    keys: set[str] = set()
    for text in texts:
        at = text.find(marker)
        while at != -1:
            keys.add(_figure_key(text[max(0, at - 80) : at]))
            at = text.find(marker, at + len(marker))
    return len(keys)


def removal_counts(memo: Memo) -> dict[str, int]:
    """How many amounts, pinpoints, quotes… the verifier removed."""
    return _count_warnings(memo, "verifierRemovals")


def verification_line(memo: Memo) -> tuple[str, list[str]]:
    """Page 1's verification line: its state and its parts, in plain words.

    The state is ``verified`` only when nothing was removed and nothing is
    left to check; ``attention`` when something was; ``unavailable`` when
    the memo has no verification report.
    """
    language = memo_language(memo["language"])
    labels = memo_labels(language)
    v = memo["verification"]
    if v is None:
        return "unavailable", [labels["verificationUnavailable"]]
    if v["quotes_total"] == 0:
        quotes = labels["noQuotes"]
    elif v["quotes_verified"] >= v["quotes_total"]:
        quotes = plural(labels["quotesFound"], v["quotes_verified"], language)
    else:
        quotes = fill(
            labels["quotesPartial"],
            verified=v["quotes_verified"],
            total=v["quotes_total"],
        )
    counts = removal_counts(memo)
    removed = [
        plural(forms, counts[kind], language)
        for kind, forms in labels["removedKinds"].items()
        if counts.get(kind)
    ]
    # The engine's count (v2 memos) covers what its messages do not name.
    removed_rest = (v["removed"] or 0) - sum(counts.values())
    if removed_rest > 0:
        forms = labels["removedOther" if removed else "removedItems"]
        removed.append(plural(forms, removed_rest, language))
    to_verify_counts: dict[str, int] = {}
    if v["unverified"] is None:
        # Older memos marked unverified figures in the text itself.
        texts = body_texts(memo)
        markers = labels["unverifiedMarkers"]
        for kind in ("amount", "duration", "deadline"):
            to_verify_counts[kind] = _count_figures(texts, markers[kind])
    else:
        found = _count_warnings(memo, "verifierUnverified")
        to_verify_counts["figure"] = found.get("figure", 0)
        to_verify_counts["deadline"] = found.get("deadline", 0)
        # An undetermined calculation is said on the « Montant » line.
        rest = v["unverified"] - sum(found.values())
        if rest > 0:
            to_verify_counts["other" if found else "point"] = rest
    to_verify_counts["citation"] = max(
        0, v["citations_total"] - v["citations_verified"]
    )
    to_verify_counts["unsupported"] = len(v["unsupported_statements"])
    to_verify = [
        plural(labels["toVerifyKinds"][kind], count, language)
        for kind, count in to_verify_counts.items()
        if count > 0
    ]
    colon = labels["colon"]
    parts = [quotes]
    if removed:
        parts.append(f"{labels['removedLead']}{colon}{', '.join(removed)}")
    if to_verify:
        parts.append(f"{labels['toVerifyLead']}{colon}{', '.join(to_verify)}")
    if removed or to_verify or (v["unverified"] or 0) > 0:
        return "attention", parts
    complete = (
        v["citations_total"] > 0
        and v["citations_verified"] >= v["citations_total"]
        and v["quotes_verified"] >= v["quotes_total"]
    )
    return ("verified" if complete else "incomplete"), parts


def client_section(memo: Memo, question: str) -> dict[str, Any]:
    """« À demander au client »: the facts the question establishes, the
    questions once each, assumptions, new facts."""
    summary_words = [
        w.lower() for w in _WORD.findall(memo["facts"]["summary"])
    ]
    question_words = {w.lower() for w in _WORD.findall(question)}
    known = sum(1 for word in summary_words if word in question_words)
    adds_facts = bool(summary_words) and (
        not question or known / len(summary_words) < SUMMARY_OVERLAP
    )
    return {
        "established": memo["facts"]["established"],
        "questions": dedupe(
            memo["facts"]["missing_facts"]
            + memo["court_preparation"]["client_questions"]
        ),
        "assumptions": memo["facts"]["assumptions"],
        "facts_summary": memo["facts"]["summary"] if adds_facts else "",
    }


def court_with_canton(court: str, canton: str, language: str) -> str:
    """A court with its canton when its name does not say it."""
    if not canton or canton.upper() == "CH":
        return court
    name = canton_name(canton, language)
    if not court:
        return name
    if name in court or f"({canton.upper()})" in court:
        return court
    return f"{court}, {name}"


def annex_amounts(memo: Memo) -> list[dict[str, Any]]:
    """Every amount: the comparables, then the decisions' other amounts."""

    def key(source: str, row: dict[str, Any]) -> str:
        return f"{source}|{row['amount']}|{row['unit']}|{row['days']}"

    rows = [
        {**row, "source_id": row["source_id"]}
        for row in memo["amounts"]["comparables"]
    ]
    listed = {key(row["source_id"], row) for row in rows}
    for decision in memo["case_law"]:
        for amount in decision["amounts"]:
            identity = key(decision["id"], amount)
            if identity in listed:
                continue
            listed.add(identity)
            year = decision["decision_date"][:4]
            rows.append(
                {
                    "source_id": decision["id"],
                    "court": decision["court"],
                    "year": float(year) if year.isdigit() else None,
                    "amount": amount["amount"],
                    "currency": amount["currency"],
                    "unit": amount["unit"],
                    "kind": amount["kind"],
                    "days": amount["days"],
                    "months": amount["months"],
                    "daily_rate": amount["amount"]
                    if amount["unit"] == "per_day"
                    else None,
                    "basis": amount["basis"],
                    "context": amount["context"],
                }
            )
    return rows


# The article, paragraph and letter of a legal basis (« art. 429 al. 1
# let. c CPP », « Art. 429 Abs. 1 lit. c StPO », « art. 429 cpv. 1 lett. c
# CPP »). The act is not compared: its abbreviation depends on the language.
_BASIS_ARTICLE = re.compile(
    r"\b(?:art|article|artikel|articolo)s?\.?\s*(\d+[a-z]*)", re.IGNORECASE
)
_BASIS_PARAGRAPH = re.compile(
    r"\b(?:al|abs|cpv|para|par)\.?\s*(\d+)", re.IGNORECASE
)
_BASIS_LETTER = re.compile(r"\b(?:lett|let|lit)\.?\s*([a-z])\b", re.IGNORECASE)
# Durations within this factor of the client's are comparable (68 to 274
# days for 137), as the engine's ``COMPARABLE_DAYS_FACTOR``.
COMPARABLE_FACTOR = 2.0


def basis_parts(basis: str) -> tuple[str, str, str] | None:
    """The article, paragraph and letter (``""`` when not named) of the
    first provision ``basis`` names; ``None`` without an article."""
    article = _BASIS_ARTICLE.search(basis or "")
    if article is None:
        return None
    rest = basis[article.end() :]
    following = _BASIS_ARTICLE.search(rest)
    if following:
        rest = rest[: following.start()]
    paragraph = _BASIS_PARAGRAPH.search(rest)
    letter = _BASIS_LETTER.search(rest)
    return (
        article.group(1).lower(),
        paragraph.group(1) if paragraph else "",
        letter.group(1).lower() if letter else "",
    )


def basis_match(row: str, line: str) -> int:
    """How well an amount's basis fits a calculation line's.

    0 the same provision; 1 a basis unknown on either side, or the same
    article named less precisely; 2 another provision (another article, or
    another paragraph or letter: « let. a », the defence costs, for a line
    on « let. c », the moral damages).
    """
    mine, theirs = basis_parts(row), basis_parts(line)
    if mine is None or theirs is None:
        return 1
    if mine[0] != theirs[0] or any(
        a and b and a != b for a, b in zip(mine[1:], theirs[1:])
    ):
        return 2
    return 0 if mine == theirs else 1


def calculation_lines(memo: Memo) -> list[dict[str, Any]]:
    """The client's lines: ``{"basis", "unit", "low", "high"}`` per line of
    the calculation (``low`` and ``high`` its quantity, ``None`` unknown);
    an older memo's single line from ``days`` and ``basis``."""
    calc = memo["amounts"]["calculation"]
    if calc is None:
        return []
    lines = [
        {
            "basis": line["basis"] or calc["basis"],
            "unit": line["unit"],
            "low": line["quantity"],
            "high": line["quantity_high"] or line["quantity"],
        }
        for line in calc["components"]
    ]
    if not lines and (calc["days"] is not None or calc["basis"]):
        days = calc["days"]
        lines = [
            {"basis": calc["basis"], "unit": "day", "low": days, "high": days}
        ]
    return lines


def comparable_fit(
    row: dict[str, Any], line: dict[str, Any] | None
) -> tuple[int, int, float]:
    """``(basis, duration, distance)`` of an amount for a calculation line,
    each the lower the closer.

    ``basis`` is ``basis_match``; ``duration`` 0 when the amount's duration
    (days, or months for a line in months) is within half to twice the
    line's quantity, 1 for another, 2 for none; ``distance`` how far it is
    from the line's quantity, as a share of it.
    """
    if line is None:
        known = row["days"] is not None or row["months"] is not None
        return 1, 1 if known else 2, 0.0
    value = row["months"] if line["unit"] == "month" else row["days"]
    basis = basis_match(row["basis"], line["basis"])
    low, high = line["low"], line["high"]
    if value is None:
        return basis, 2, 0.0
    if not low or high is None:
        return basis, 1, 0.0
    inside = low / COMPARABLE_FACTOR <= value <= high * COMPARABLE_FACTOR
    distance = (
        0.0
        if low <= value <= high
        else min(abs(value - low), abs(value - high))
    )
    return basis, 0 if inside else 1, distance / low


def body_comparables(memo: Memo) -> tuple[list[dict[str, Any]], int, int]:
    """The comparables of « Chiffrage »: ``(rows, unclassified, more)``.

    Awarded amounts only — claims, costs, fees, VAT and percentages never
    are comparables — one per decision, at most five. Ranked by their fit
    to the calculation line they fit best (``comparable_fit``): the line's
    basis, then a duration comparable to the client's, then the forum
    canton, then the closest duration, then the engine's order. Older memos
    do not say which amounts were awarded: their amounts stay in the
    appendix (``unclassified``).
    """
    comparables = memo["amounts"]["comparables"]
    total = len(annex_amounts(memo))
    if not any(row["kind"] is not None for row in comparables):
        return [], total, 0
    forum = memo["search_trace"]["forum_canton"].upper()
    cantons = {d["id"]: d["canton"].upper() for d in memo["case_law"]}
    lines: list[dict[str, Any] | None] = [*calculation_lines(memo)] or [None]

    def rank(item: tuple[int, dict[str, Any]]) -> tuple[Any, ...]:
        position, row = item
        canton = (row["canton"] or cantons.get(row["source_id"], "")).upper()
        basis, duration, distance = min(
            comparable_fit(row, line) for line in lines
        )
        local = 0 if forum and canton == forum else 1
        return basis, duration, local, distance, position

    awarded = [
        (position, row)
        for position, row in enumerate(comparables)
        if row["unit"] != "percent" and row["kind"] == "awarded"
    ]
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _, row in sorted(awarded, key=rank):
        if row["source_id"] and row["source_id"] in seen:
            continue
        seen.add(row["source_id"])
        rows.append(row)
        if len(rows) == BODY_COMPARABLES:
            break
    return rows, 0, total - len(rows)


def risks_section(memo: Memo) -> list[dict[str, Any]]:
    """The other risks, then the adverse arguments, without repeats."""
    items = [{"text": text, "citations": []} for text in memo["risks"][1:]]
    return dedupe(
        items + memo["arguments"]["against"], lambda item: item["text"]
    )


def evidence_section(memo: Memo) -> list[str]:
    """Evidence, then the checklist, without repeats."""
    prep = memo["court_preparation"]
    return dedupe(prep["evidence"] + prep["checklist"])


def limits_section(memo: Memo) -> list[str]:
    """The gaps a lawyer acts on; lists of sources go to the method appendix."""
    return [gap for gap in memo["gaps"] if source_list_note(gap) is None]


def conclusions_section(
    memo: Memo,
) -> tuple[str, Any, list[str]] | None:
    """« Projet d'acte »: the conclusions (or older draft) and the pleading.

    Returns the kind (``conclusions`` or ``draft``), the numbered
    conclusions or the draft, and the pleading outline, whichever the memo
    has.
    """
    pleading = memo["court_preparation"]["pleading_outline"]
    if memo["conclusions"]:
        conclusions = [strip_numbering(item) for item in memo["conclusions"]]
        return "conclusions", conclusions, pleading
    draft = memo["draft"]
    if not draft and not pleading:
        return None
    return "draft", draft, pleading


def conclusions_title(memo: Memo, labels: dict[str, Any]) -> str:
    """« Projet de conclusions » for conclusions alone, else « Projet d'acte »."""
    alone = (
        memo["conclusions"]
        and not memo["court_preparation"]["pleading_outline"]
    )
    return str(labels["sections"]["conclusions" if alone else "draft"])


def _has_amounts(memo: Memo) -> bool:
    """Whether « Chiffrage » has a summary, a calculation, items or comparables."""
    return bool(
        memo["amounts"]["summary"]
        or memo["amounts"]["calculation"]
        or memo["amounts"]["items"]
        or body_comparables(memo)[0]
    )


def present_sections(memo: Memo, question: str) -> list[str]:
    """The full dossier's sections that have something to show, in order."""
    client = client_section(memo, question)
    has = {
        "essentials": True,
        "client": bool(
            client["established"]
            or client["questions"]
            or client["assumptions"]
            or client["facts_summary"]
        ),
        "amounts": _has_amounts(memo),
        "analysis": bool(memo["issues"] or memo["arguments"]["for"]),
        "risks": bool(risks_section(memo)),
        "procedure": bool(memo["procedure"]),
        "evidence": bool(evidence_section(memo)),
        "limits": bool(limits_section(memo)),
        "conclusions": conclusions_section(memo) is not None,
    }
    return [key for key in full_sections() if has[key]]


def case_law_annex(
    memo: Memo,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Decisions the body cites (cards) and the other decisions consulted."""
    flagged = any(d["cited_in_body"] is not None for d in memo["case_law"])
    ids = None if flagged else body_citation_ids(memo)

    def cited(decision: dict[str, Any]) -> bool:
        if ids is not None:
            return decision["id"] in ids
        return decision["cited_in_body"] is True

    return (
        [d for d in memo["case_law"] if cited(d)],
        [d for d in memo["case_law"] if not cited(d)],
    )


def statutes_annex(
    memo: Memo,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Appendix B: the articles the body cites, then those it does not.

    Older memos kept the articles the search found without citing them.
    """
    ids = body_citation_ids(memo)
    return (
        [basis for basis in memo["legal_bases"] if basis["id"] in ids],
        [basis for basis in memo["legal_bases"] if basis["id"] not in ids],
    )


def _letter_excerpt(paragraph: str, letter: str) -> str:
    markers = [
        (match.group(2), match.start() + len(match.group(1)))
        for match in re.finditer(r"(^|[\s:;])([a-z])\.\s", paragraph)
    ]
    first = next((m for m in markers if m[0] == "a"), None)
    own = next((m for m in markers if m[0] == letter), None)
    if not first or not own:
        return paragraph
    following = chr(ord(letter) + 1)
    nxt = next(
        (m for m in markers if m[1] > own[1] and m[0] == following), None
    )
    intro = paragraph[: first[1]].strip()
    body = paragraph[own[1] : nxt[1] if nxt else None].strip()
    return f"{intro} {body}" if own == first else f"{intro} […] {body}"


def statute_excerpt(basis: dict[str, Any]) -> tuple[str, bool]:
    """The cited paragraph (and letter) of an article, and whether it is partial."""
    text = basis["text"].strip()
    if not text or not basis["paragraph"]:
        return text, False
    paragraphs: list[list[str]] = []
    for line in re.split(r"\n+", text):
        line = line.strip()
        match = re.match(r"^(\d+[a-z]{0,8})\s+", line)
        if match or not paragraphs:
            paragraphs.append([match.group(1) if match else "", line])
        else:
            paragraphs[-1][1] += f"\n{line}"
    paragraph = next(
        (p for p in paragraphs if p[0] == basis["paragraph"]), None
    )
    if paragraph is None:
        return text, False
    cited = paragraph[1]
    if basis["letter"]:
        cited = _letter_excerpt(cited, basis["letter"])
    return cited, cited != text


def method_sources(memo: Memo) -> tuple[list[str], list[str]]:
    """Sources searched and those without results, as court names."""
    trace = memo["search_trace"]
    from_gaps = [
        key
        for gap in memo["gaps"]
        if (note := source_list_note(gap))
        for key in note[1]
    ]
    without = list(dict.fromkeys(trace["sources_without_results"] + from_gaps))
    return (
        [source_name(key) for key in trace["sources_searched"]],
        [source_name(key) for key in without],
    )


def present_annexes(memo: Memo, mode: str) -> list[tuple[str, str]]:
    """Appendix sections that have something to show, with their letter.

    The note has no table of all amounts (« Chiffrage » counts them) and
    no method (page 1's verification line points to the page and the full
    dossier), so its letters follow its own appendices.
    """
    trace = memo["search_trace"]
    has = {
        "caseLaw": bool(memo["case_law"]),
        "statutes": bool(memo["legal_bases"]),
        "amounts": mode == "full" and bool(annex_amounts(memo)),
        "method": mode == "full"
        and (
            memo["verification"] is not None
            or bool(trace["queries"])
            or bool(trace["similar"])
            or bool(trace["dropped"])
            or bool(trace["sources_searched"])
            or any(source_list_note(gap) for gap in memo["gaps"])
        ),
    }
    keys = [key for key in annex_sections() if has[key]]
    return [(key, chr(65 + position)) for position, key in enumerate(keys)]


def case_law_title(memo: Memo, labels: dict[str, Any]) -> str:
    """« Jurisprudence », or « … et pratique » when practice is cited."""
    if any(d["level"] in PRACTICE_LEVELS for d in memo["case_law"]):
        return str(labels["annexSections"]["caseLawAndPractice"])
    return str(labels["annexSections"]["caseLaw"])


def annex_title(
    key: str, letter: str, memo: Memo, labels: dict[str, Any]
) -> str:
    """``A. Jurisprudence``: an appendix heading with its letter."""
    title = (
        case_law_title(memo, labels)
        if key == "caseLaw"
        else labels["annexSections"][key]
    )
    return f"{letter}. {title}"


def former_law_label(decision: dict[str, Any], labels: dict[str, Any]) -> str:
    """« ancien droit : art. 429 CPP, modifié le 1.1.2024 ».

    The bare flag only for older memos, which do not name the provision.
    """
    if not decision["former_law"]:
        return ""
    if decision["former_law_note"]:
        return fill(
            labels["formerLawBecause"], note=decision["former_law_note"]
        )
    return str(labels["formerLaw"])


def other_decision_assessment(
    decision: dict[str, Any], labels: dict[str, Any]
) -> str:
    """The assessment column of the other decisions: stance, former law."""
    parts = [
        labels["stances"][decision["stance"]] if decision["stance"] else "",
        former_law_label(decision, labels),
    ]
    return " · ".join(part for part in parts if part)


def issue_numbers_label(
    ids: Iterable[str], numbers: dict[str, int], labels: dict[str, Any]
) -> str:
    """``questions 1, 3``: the memo issues a decision addresses."""
    found = sorted({numbers[key] for key in ids if key in numbers})
    if not found:
        return ""
    word = labels["issueRef"]["one" if len(found) == 1 else "other"]
    return f"{word} {', '.join(str(n) for n in found)}"


def assessment_labels(
    decision: dict[str, Any], labels: dict[str, Any], numbers: dict[str, int]
) -> list[str]:
    """The reader's assessment of a decision as short labels."""
    parts = [
        labels["stances"][decision["stance"]] if decision["stance"] else "",
        labels["relevanceLevels"][decision["relevance_level"]]
        if decision["relevance_level"]
        else "",
        issue_numbers_label(decision["issues"], numbers, labels),
        labels["leading"] if decision["leading"] else "",
        former_law_label(decision, labels),
    ]
    return [part for part in parts if part]


def group_case_law(
    decisions: list[dict[str, Any]],
) -> list[tuple[str, list[dict[str, Any]]]]:
    """Decisions by level: the courts, then practice; memo order kept."""
    groups = [
        (level, [d for d in decisions if d["level"] == level])
        for level in LEVELS
    ]
    return [(level, group) for level, group in groups if group]


def decision_date_label(decision: dict[str, Any], language: str) -> str:
    """``1 mars 2021``; nothing when the citation carries the date already.

    ECHR citations do (« …, 12.1.2021 »).
    """
    match = _ISO_DATE.match(decision["decision_date"])
    dated = match is not None and (
        f"{int(match.group(3))}.{int(match.group(2))}.{match.group(1)}"
        in decision["citation"]
    )
    return "" if dated else format_date(decision["decision_date"], language)


def decision_reference(
    decision: dict[str, Any], language: str, pinpoint: str = ""
) -> str:
    """``Tribunal fédéral, 6B_1234/2020, 1 mars 2021, consid. 2.3``."""
    parts = [
        decision["court"],
        decision["citation"],
        decision_date_label(decision, language),
        pinpoint,
    ]
    return ", ".join(part for part in parts if part)


# What ``encodeURIComponent`` leaves as it is, besides letters, digits and
# « _.-~ » (``quote`` leaves those).
_URI_COMPONENT_SAFE = "!*'()"


def decision_path(decision: dict[str, Any]) -> str:
    """The decision's page in the app: ``/decision/<source>/<record_key>/``.

    Each part encoded as ``decisionPath`` in
    ``src/frontend/src/api/research.ts`` does; ``""`` for a decision
    without a source or a record key (an older memo's).
    """
    if not decision["source"] or not decision["record_key"]:
        return ""
    source = quote(decision["source"], safe=_URI_COMPONENT_SAFE)
    key = quote(decision["record_key"], safe=_URI_COMPONENT_SAFE)
    return f"/decision/{source}/{key}/"


def verified_passage(decision: dict[str, Any]) -> tuple[str, str] | None:
    """The passage that supports a decision, verified only."""
    if decision["quote"] and decision["quote_verified"]:
        return decision["quote"], decision["pinpoint"]
    for point in decision["points"]:
        if point["quote"] and point["quote_verified"]:
            return point["quote"], point["pinpoint"] or decision["pinpoint"]
    return None


def other_points(decision: dict[str, Any]) -> list[dict[str, Any]]:
    """Every point beyond the main passage; its rule stays when it quotes it."""
    passage = verified_passage(decision)
    points = []
    for point in decision["points"]:
        quote = (
            "" if passage and point["quote"] == passage[0] else point["quote"]
        )
        if not point["rule"] and not quote:
            continue
        points.append(
            {
                **point,
                "quote": quote,
                "quote_verified": bool(quote) and point["quote_verified"],
            }
        )
    return points


def format_amount(
    row: dict[str, Any], labels: dict[str, Any], language: str
) -> str:
    """``CHF 200 par jour``, ``CHF 25'000 au total``, ``15 %``."""
    value = format_number(row["amount"], language)
    if row["unit"] == "percent":
        return f"{value} %"
    money = f"{row['currency']} {value}" if row["currency"] else value
    return f"{money} {labels['amountUnits'][row['unit']]}"


def format_range(
    low: float | None, high: float | None, currency: str, language: str
) -> str:
    """``CHF 13'700 - 27'400`` (en dash), or one figure when only one bound is known."""
    bounds = [format_number(v, language) for v in (low, high) if v is not None]
    unique = list(dict.fromkeys(bounds))
    if not unique:
        return ""
    return " ".join(
        part for part in (currency, " \u2013 ".join(unique)) if part
    )


def amount_headline(calc: dict[str, Any], language: str) -> str:
    """Page 1's figure, on its own line: the range when the calculation has
    two ends (« CHF 13'700 - 27'400 »), « CHF 27'400 avant réduction » when
    it is the rate of a short detention before its reduction (``ceiling``:
    not a ceiling the case law sets, so never « au plus »), else the
    figure; ``""`` for an undetermined calculation."""
    if not calc["determined"]:
        return ""
    figure = format_range(
        calc["low"], calc["high"], calc["currency"], language
    )
    single = calc["low"] is None or calc["low"] == calc["high"]
    if figure and calc["ceiling"] and single:
        return fill(memo_labels(language)["amountUnreduced"], amount=figure)
    return figure


def strip_markers(text: str) -> str:
    """``text`` without its ``[L1]``/``[S2]`` markers (page 1's tables)."""
    return _MARKER.sub("", text)


def words_of(*texts: str) -> set[str]:
    """The words of four letters or more of ``texts``, lowercased, their
    markers left out."""
    return {
        word.lower()
        for text in texts
        for word in _WORD.findall(strip_markers(str(text or "")))
    }


COVERED_SHARE = 0.5
COVERED_WORDS = 3


def covered_by_step(
    row: dict[str, Any], steps: Sequence[dict[str, Any]]
) -> bool:
    """Whether a procedure step already says what a next step says: at
    least half of the next step's words (action and deadline), and three
    of them or more, are among a step's (step, details and deadline). Two
    words in common (« pièces », « délai ») say little of a short step."""
    words = words_of(row["action"], row["deadline"], row["deadline_short"])
    for step in steps:
        shared = len(
            words
            & words_of(
                step["step"],
                step["details"],
                step["deadline"],
                step["deadline_short"],
            )
        )
        if shared >= COVERED_WORDS and shared >= COVERED_SHARE * len(words):
            return True
    return False


def component_formula(
    component: dict[str, Any], labels: dict[str, Any], language: str
) -> str:
    """``137 jours x CHF 100 - 200 par jour``: quantity times rate."""
    unit = labels["monthsUnit" if component["unit"] == "month" else "daysUnit"]
    quantities = list(
        dict.fromkeys(
            format_number(value, language)
            for value in (component["quantity"], component["quantity_high"])
            if value is not None
        )
    )
    quantity = f"{_EN_DASH.join(quantities)} {unit}" if quantities else ""
    rate, low_rate = component["rate"], component["low_rate"]
    if rate is None:
        rate_text = ""
    elif low_rate is not None and low_rate["amount"] != rate["amount"]:
        bounds = format_range(
            low_rate["amount"], rate["amount"], rate["currency"], language
        )
        rate_text = f"{bounds} {labels['amountUnits'][rate['unit']]}"
    else:
        rate_text = format_amount(rate, labels, language)
    return _TIMES.join(part for part in (quantity, rate_text) if part)


def _single_line_row(
    calc: dict[str, Any], labels: dict[str, Any], language: str
) -> dict[str, Any]:
    """A calculation on one line (``days`` x ``rate``, no components).

    Its formula, or its text once determined; an undetermined one says so
    and why, never with a figure.
    """
    formula = component_formula(
        {
            "quantity": calc["days"],
            "quantity_high": None,
            "unit": "day",
            "rate": calc["rate"],
            "low_rate": calc["low_rate"],
        },
        labels,
        language,
    )
    undetermined = labels["colon"].join(
        part for part in (labels["amountUndetermined"], calc["reason"]) if part
    )
    calculation = (
        formula or calc["text"]
        if calc["determined"]
        else _EM_DASH.join(part for part in (formula, undetermined) if part)
    )
    return {
        "label": labels["amount"],
        "basis": calc["basis"],
        "calculation": calculation,
        "days": None,
        "low": calc["low"],
        "high": calc["high"],
        "currency": (calc["rate"] or {}).get("currency") or calc["currency"],
        "citations": list(
            dict.fromkeys(
                calc["citations"]
                + (calc["rate"] or {}).get("citations", [])
                + (calc["low_rate"] or {}).get("citations", [])
            )
        ),
    }


def quantum_rows(
    memo: Memo, labels: dict[str, Any], language: str
) -> list[dict[str, Any]]:
    """« Chiffrage »: one row per head of claim, then the other items.

    A calculation on one line has one row.
    """
    calc = memo["amounts"]["calculation"] or {}
    components = calc.get("components", [])
    rows: list[dict[str, Any]] = (
        []
        if components or not calc
        else [_single_line_row(calc, labels, language)]
    )
    rows += [
        {
            "label": component["label"],
            "basis": component["basis"],
            "calculation": component_formula(component, labels, language),
            "days": None,
            "low": component["low"],
            "high": component["high"],
            "currency": (component["rate"] or {}).get("currency")
            or calc.get("currency", ""),
            "citations": list(
                dict.fromkeys(
                    component["citations"]
                    + (component["rate"] or {}).get("citations", [])
                    + (component["low_rate"] or {}).get("citations", [])
                )
            ),
        }
        for component in components
    ]
    covered = {_dedupe_key(component["label"]) for component in components}
    for item in memo["amounts"]["items"]:
        if _dedupe_key(item["label"]) in covered:
            continue
        rows.append(
            {
                "label": item["label"],
                "basis": item["basis"],
                "calculation": item["value"],
                "days": item["days"],
                "low": None,
                "high": None,
                "currency": "",
                "citations": item["citations"],
            }
        )
    return rows


def undetermined_reason(calc: dict[str, Any]) -> str:
    """Why there is no figure: ``reason`` only.

    The text may carry the figure the engine did not confirm, so it never
    stands in for the reason.
    """
    return "" if calc["determined"] else str(calc["reason"])


def search_query_groups(
    memo: Memo, labels: dict[str, Any]
) -> list[tuple[str, list[dict[str, Any]]]]:
    """Appendix D's searches: run, semantic, left out by the cap."""
    trace = memo["search_trace"]
    groups = [
        (labels["queries"], trace["queries"]),
        (labels["similarSearches"], trace["similar"]),
        (labels["droppedQueries"], trace["dropped"]),
    ]
    return [(label, queries) for label, queries in groups if queries]


def search_query_line(
    query: dict[str, Any], labels: dict[str, Any], numbers: dict[str, int]
) -> str:
    """``FR · Règle · indemnité détention · question 1``: one search."""
    parts = [
        query["language"].upper(),
        labels["searchKinds"][query["kind"]] if query["kind"] else "",
        query["query"],
        issue_numbers_label(query["issues"], numbers, labels),
    ]
    return " · ".join(part for part in parts if part)


def _show_count(value: float | None, language: str) -> str:
    return "—" if value is None else format_number(value, language)


def _months(value: float | None, language: str) -> str:
    return "" if value is None else format_number(value, language)


def _year(value: float | None) -> str:
    return "" if value is None else str(int(value))


# ---------------------------------------------------------------------------
# The note (« The note and the full dossier » in docs/legal-research.md):
# the same rules as src/frontend/src/lib/research-memo.ts
# ---------------------------------------------------------------------------


def item_sources(citations: Iterable[str], *texts: str) -> list[str]:
    """The sources of an item: its citations, then its texts' markers.

    Parameters
    ----------
    citations
        The item's ``citations``.
    *texts
        Its texts, whose ``[L…]`` / ``[S…]`` markers cite sources too.

    Returns
    -------
    list[str]
        Each source id once, in that order.
    """
    marked = [key for text in texts for key in marker_ids(text)]
    return list(dict.fromkeys([*citations, *marked]))


def issue_sources(issue: dict[str, Any]) -> list[str]:
    """An issue's sources: its citations, its analysis's and conclusion's markers."""
    return item_sources(
        issue["citations"], issue["analysis"], issue["conclusion"]
    )


def issue_for(
    sources: Iterable[str], issues: Sequence[Sequence[str]]
) -> int | None:
    """The issue an argument or a risk goes under.

    Parameters
    ----------
    sources
        The item's sources (``item_sources``).
    issues
        Each issue's sources, in memo order (``issue_sources``).

    Returns
    -------
    int | None
        The position of the issue that shares the most sources with the
        item, the first in memo order on a tie; ``None`` when it shares no
        source with any issue.
    """
    wanted = set(sources)
    best: int | None = None
    most = 0
    for position, candidate in enumerate(issues):
        shared = len(wanted.intersection(candidate))
        if shared > most:
            best, most = position, shared
    return best


def issue_arguments(memo: Memo) -> dict[str, Any]:
    """The arguments and risks under their issue, and those under none.

    Each of ``arguments.for``, ``arguments.against`` and the risks from the
    second on (the first is page 1's main risk) goes under the issue
    ``issue_for`` its sources names. Under an issue, « Pour » lists its
    arguments for, « Contre » its arguments against then its risks. What
    goes under no issue stays where the full dossier has it: the arguments
    for after the issues, the risks then the arguments against in « Risques
    et arguments adverses ». « Contre » and that section never repeat an
    item (same words, ``dedupe``).

    Parameters
    ----------
    memo
        The normalized memo.

    Returns
    -------
    dict[str, Any]
        ``issues``: per issue, ``{"for": [...], "against": [...]}``;
        ``for`` and ``risks``: what goes under no issue. Each item is
        ``{"text", "citations"}``.
    """
    sources = [issue_sources(issue) for issue in memo["issues"]]
    groups: list[dict[str, list[dict[str, Any]]]] = [
        {"for": [], "against": [], "risks": []} for _ in memo["issues"]
    ]
    rest: dict[str, list[dict[str, Any]]] = {
        "for": [],
        "against": [],
        "risks": [],
    }
    risks = [{"text": text, "citations": []} for text in memo["risks"][1:]]
    kinds = (
        ("for", memo["arguments"]["for"]),
        ("against", memo["arguments"]["against"]),
        ("risks", risks),
    )
    for kind, items in kinds:
        for item in items:
            position = issue_for(
                item_sources(item["citations"], item["text"]), sources
            )
            target = rest if position is None else groups[position]
            target[kind].append(item)

    def once(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return dedupe(items, lambda item: item["text"])

    return {
        "issues": [
            {
                "for": group["for"],
                "against": once(group["against"] + group["risks"]),
            }
            for group in groups
        ],
        "for": rest["for"],
        "risks": once(rest["risks"] + rest["against"]),
    }


def cited_provisions(memo: Memo) -> list[list[dict[str, Any]]]:
    """Per issue, the statutes it cites, in the order of ``legal_bases``.

    The note names them (``citedProvisions``) and never quotes them: their
    cited paragraph is in appendix B.
    """
    result = []
    for issue in memo["issues"]:
        sources = set(issue_sources(issue))
        result.append(
            [
                basis
                for basis in memo["legal_bases"]
                if basis["id"] and basis["id"] in sources
            ]
        )
    return result


def _step_key(text: str) -> str:
    """The words of a step or an action, its numbering left out."""
    return _dedupe_key(strip_numbering(text))


def note_todo(
    memo: Memo,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Page 1's « À faire » in the note, and the other actions.

    Page 1 summarizes « Procédure et délais », which holds every time
    limit, authority and starting point: its procedure steps, then under
    « Autres actions » every row of ``todo_rows``, page 1's included, but
    those whose action is a procedure step's.

    Parameters
    ----------
    memo
        The normalized memo.

    Returns
    -------
    tuple[list[dict[str, Any]], list[dict[str, Any]]]
        The first three rows of ``todo_rows`` (forfeiture first); then
        every row whose action is not a procedure step's (same words as
        ``dedupe``, list numbers removed) nor said by one
        (``covered_by_step``), in the same order.
    """
    rows = todo_rows(memo)
    steps = {_step_key(step["step"]) for step in memo["procedure"]}
    others = [
        row
        for row in rows
        if _step_key(row["action"]) not in steps
        and not covered_by_step(row, memo["procedure"])
    ]
    return rows[:NOTE_TODO], others


def step_deadline(row: dict[str, Any]) -> tuple[str, str]:
    """A step's time limit in the note: ``(lead, full)``.

    The lead is ``deadline_short``, else ``deadline``; ``full`` is the
    deadline as written when the lead is the short one and differs from
    it (its basis, starting point and caveats: « 30 jours dès la
    notification de l'expédition complète »), else ``""``. Page 1 shows
    the lead; « Procédure et délais » the lead in bold and ``full`` under
    it, as the page's ``Deadline`` does.
    """
    short = str(row.get("deadline_short") or "")
    deadline = str(row["deadline"])
    if not short:
        return deadline, ""
    return short, deadline if deadline != short else ""


def has_procedure_section(memo: Memo) -> bool:
    """Whether the note has « Procédure et délais »: procedure or next steps.

    Page 1 then points to it (``allDeadlinesIn``).
    """
    return bool(memo["procedure"]) or bool(memo["next_steps"])


def to_complete_section(memo: Memo, question: str) -> dict[str, Any]:
    """« Faits : établi et à démontrer »: what the question establishes,
    what the lawyer must still obtain, then the assumptions.

    A lawyer's review of the G1 dossier asked to keep what the file
    establishes apart from what remains to be proven. First the facts the
    question states (``facts.established``); then by theme, each with the
    claim it decides, when the memo has ``to_complete``; otherwise the
    questions of « À demander au client » and the documents of « Pièces à
    réunir ». Then the assumptions, and the facts summary when it adds to
    the question (``client_section``).

    Parameters
    ----------
    memo
        The normalized memo.
    question
        The lawyer's question.

    Returns
    -------
    dict[str, Any]
        ``established``, ``themes`` (``{"theme", "stakes", "questions",
        "documents"}``), ``questions`` and ``documents`` (empty when there
        are themes), ``assumptions`` and ``facts_summary``.
    """
    client = client_section(memo, question)
    themes = memo["to_complete"]
    return {
        "established": client["established"],
        "themes": themes,
        "questions": [] if themes else client["questions"],
        "documents": [] if themes else evidence_section(memo),
        "assumptions": client["assumptions"],
        "facts_summary": client["facts_summary"],
    }


def note_sections(memo: Memo, question: str) -> list[str]:
    """The note's sections that have something to show, in order.

    « Chiffrage » is there for the count of the amounts the decisions give
    even without a calculation; « Procédure et délais » for the next steps
    even without procedure steps.
    """
    complete = to_complete_section(memo, question)
    has = {
        "essentials": True,
        "analysis": bool(memo["issues"] or memo["arguments"]["for"]),
        "amounts": _has_amounts(memo) or bool(annex_amounts(memo)),
        "risks": bool(issue_arguments(memo)["risks"]),
        "procedure": has_procedure_section(memo),
        "toComplete": any(bool(value) for value in complete.values()),
        "limits": bool(limits_section(memo)),
        "conclusions": conclusions_section(memo) is not None,
    }
    return [key for key in memo_sections() if has[key]]


def search_count(memo: Memo) -> int:
    """How many searches the full dossier lists: run, semantic, left out."""
    trace = memo["search_trace"]
    return (
        len(trace["queries"]) + len(trace["similar"]) + len(trace["dropped"])
    )


# ---------------------------------------------------------------------------
# Writing the document
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Linked:
    """A table cell opening with ``text`` linked to ``url``.

    ``text`` is plain (bold with ``bold``); no link when ``url`` is empty.
    ``rest`` (Markdown, already resolved) follows on the lines under it.
    """

    text: str
    url: str
    rest: str = ""
    bold: bool = False

    def __bool__(self) -> bool:
        return bool(self.text or self.rest)


def _set_widths(table: Any, shares: Sequence[float]) -> None:
    """Share a table's width between its columns (``shares`` of the whole)."""
    total = sum(column.width or 0 for column in table.columns)
    weight = sum(shares)
    if not total or not weight:
        return
    for column, share in zip(table.columns, shares):
        width = int(total * share / weight)
        column.width = width
        for cell in column.cells:
            cell.width = width


class _Writer:
    """Writes the memo into a python-docx document, section by section."""

    def __init__(
        self,
        memo: Memo,
        document: Any,
        color: Any,
        *,
        compact: bool,
        annex_letters: dict[str, str],
        app_url: str = "",
    ) -> None:
        self.memo = memo
        self.document = document
        self.color = color
        # The note (``compact``) or the full dossier.
        self.compact = compact
        self.annex_letters = annex_letters
        # Where the app answers (``https://host``): the decisions link to
        # their page in it. No links without.
        self.app_url = app_url.rstrip("/")
        self.decisions = {d["id"]: d for d in memo["case_law"] if d["id"]}
        self.language = memo_language(memo["language"])
        self.labels = memo_labels(self.language)
        self.index = citation_index(memo)
        self.issue_numbers = issue_number_map(memo)

    # -- text ---------------------------------------------------------------

    def clean(self, text: str) -> str:
        return clean_memo_text(text, self.issue_numbers, self.labels)

    def resolve(self, text: str) -> str:
        """Markers become the references they cite, line by line."""
        lines = []
        for line in self.clean(text).split("\n"):
            out = ""
            position = 0
            for match in _MARKER.finditer(line):
                out += line[position : match.start()]
                out += citation_text(
                    _MARKER_ID.findall(match.group(1)), out, self.index
                )
                position = match.end()
            out += line[position:]
            # A marker left out leaves its space before the punctuation;
            # French keeps a space before « : » and « ; ».
            punctuation = (
                r"[ \t]+([.,])" if self.language == "fr" else r"[ \t]+([.,;:])"
            )
            out = re.sub(punctuation, r"\1", out)
            lines.append(re.sub(r"(?<=\S) {2,}(?=\S)", " ", out))
        return "\n".join(lines)

    def refs(self, ids: Iterable[str], *texts: str) -> str:
        """`` (…)`` for an item's citations its texts do not already mark."""
        found = citation_text(extra_citations(ids, *texts), " ", self.index)
        return f" {found}" if found else ""

    def plain(self, text: str) -> str:
        """Markdown flattened to one line (for table cells and lines)."""
        resolved = self.resolve(text)
        resolved = _CODE.sub(r"\1", _LINK.sub(r"\1 (\2)", resolved))
        resolved = re.sub(
            r"\*\*([^*]+?)\*\*|\*([^*\s][^*]*?)\*", r"\1\2", resolved
        )
        return re.sub(r"\s*\n\s*", " ", resolved).strip()

    def bare(self, text: str) -> str:
        """``text`` resolved without its sources (page 1's tables)."""
        return self.resolve(strip_markers(text)).strip()

    # -- paragraphs ---------------------------------------------------------

    def inline(self, paragraph: Any, text: str) -> None:
        """Add ``text`` (already resolved) keeping **bold** and *italic*."""
        text = _CODE.sub(r"\1", _LINK.sub(r"\1 (\2)", text))
        for part in _EMPHASIS.split(text):
            if not part:
                continue
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                paragraph.add_run(part[2:-2]).bold = True
            elif part.startswith("*") and part.endswith("*") and len(part) > 2:
                paragraph.add_run(part[1:-1]).italic = True
            else:
                paragraph.add_run(part)

    def paragraph(self, text: str = "", style: str | None = None) -> Any:
        paragraph = self.document.add_paragraph(style=style)
        if text:
            self.inline(paragraph, text)
        return paragraph

    def numbered(self, number: int, text: str) -> Any:
        """A numbered item with an explicit ``1.`` (Word's counter is global)."""
        paragraph = self.document.add_paragraph(style="List")
        paragraph.add_run(f"{number}. ")
        self.inline(paragraph, text)
        return paragraph

    def markdown(self, text: str, extra: Iterable[str] = ()) -> None:
        """A Markdown field: paragraphs, lists, emphasis, then extra citations."""
        lines: list[str] = []
        written: list[Any] = []

        def flush() -> None:
            if lines:
                written.append(self.paragraph(" ".join(lines)))
                lines.clear()

        for raw in self.resolve(text).splitlines():
            if not raw.strip():
                flush()
                continue
            bullet = _BULLET.match(raw)
            number = _NUMBERED.match(raw)
            heading = _HEADING.match(raw)
            if bullet:
                flush()
                written.append(
                    self.paragraph(bullet.group(1).strip(), "List Bullet")
                )
            elif number:
                flush()
                written.append(
                    self.numbered(
                        int(number.group(1)), number.group(2).strip()
                    )
                )
            elif heading:
                flush()
                para = self.document.add_paragraph()
                para.add_run(heading.group(1).strip()).bold = True
                written.append(para)
            else:
                lines.append(raw.strip())
        flush()
        refs = self.refs(extra, text)
        if refs and written:
            written[-1].add_run(refs)

    def labelled(
        self, label: str, text: str, extra: Iterable[str] = ()
    ) -> Any:
        """``Label : text`` with the label in bold."""
        paragraph = self.document.add_paragraph()
        paragraph.add_run(f"{label}{self.labels['colon']}").bold = True
        self.inline(paragraph, self.resolve(text) + self.refs(extra, text))
        return paragraph

    def field_label(self, label: str) -> None:
        self.document.add_paragraph().add_run(label).bold = True

    def bullets(self, items: Iterable[str]) -> None:
        for item in items:
            self.paragraph(self.resolve(item), "List Bullet")

    def heading(self, text: str, level: int) -> None:
        heading = self.document.add_heading(text, level=level)
        for run in heading.runs:
            run.font.color.rgb = self.color

    def note(self, text: str) -> Any:
        paragraph = self.document.add_paragraph()
        paragraph.add_run(text).italic = True
        return paragraph

    def table(
        self,
        columns: Sequence[tuple[str, Any]],
        rows: Sequence[Any],
        shares: Sequence[float] = (),
    ) -> None:
        """A table of ``rows``; columns that no row fills are left out.

        Each column is ``(header, cell)`` where ``cell(row)`` returns the
        cell's text (already resolved), or a ``Linked`` cell. ``shares``
        gives each column its share of the width (equal widths without).
        """
        cells = [[cell(row) for _, cell in columns] for row in rows]
        shown = [i for i in range(len(columns)) if any(r[i] for r in cells)]
        if not rows or not shown:
            return
        table = self.document.add_table(rows=1, cols=len(shown))
        table.style = _TABLE_STYLE
        for position, column in enumerate(shown):
            table.rows[0].cells[position].text = columns[column][0]
        for row in cells:
            out = table.add_row().cells
            for position, column in enumerate(shown):
                self.cell(out[position].paragraphs[0], row[column])
        if shares:
            _set_widths(table, [shares[column] for column in shown])
        self.document.add_paragraph()

    def cell(self, paragraph: Any, value: str | Linked) -> None:
        """A table cell's content: text, or a ``Linked`` cell."""
        if not isinstance(value, Linked):
            self.inline(paragraph, value)
            return
        self.link(paragraph, value.text, value.url, bold=value.bold)
        if value.rest:
            paragraph.add_run("\n")
            self.inline(paragraph, value.rest)

    def link(
        self, paragraph: Any, text: str, url: str, *, bold: bool = False
    ) -> Any:
        """Add ``text`` to ``paragraph`` as a hyperlink to ``url``.

        Underlined in the memo's blue, so it reads as a link in Word and in
        the PDF LibreOffice makes of it; plain text when ``url`` is empty.
        """
        run = paragraph.add_run(text)
        if bold:
            run.bold = True
        if not url:
            return run
        from docx.opc.constants import RELATIONSHIP_TYPE
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        run.underline = True
        run.font.color.rgb = self.color
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(
            qn("r:id"),
            paragraph.part.relate_to(
                url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True
            ),
        )
        run._r.addprevious(hyperlink)
        hyperlink.append(run._r)
        return run

    def decision_url(self, decision: dict[str, Any] | None) -> str:
        """The decision's page in the app, absolute; ``""`` without one."""
        path = decision_path(decision) if decision else ""
        return f"{self.app_url}{path}" if path and self.app_url else ""

    def source_cell(
        self, row: dict[str, Any], *, bold: bool = False
    ) -> Linked:
        """An amount's decision (``source_id``), linked to its page."""
        label = self.index.get(row["source_id"], {}).get("label", "")
        return Linked(
            label or row["court"],
            self.decision_url(self.decisions.get(row["source_id"])),
            bold=bold,
        )

    def page_break(self) -> None:
        from docx.enum.text import WD_BREAK

        self.document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # -- page 1 -------------------------------------------------------------

    def essentials(self) -> None:
        """Page 1: the answer, the amount, the scenarios, what to do, the
        main risk, the chances, the reliability and the verification line.
        Its tables show no sources: the answer and the body cite them."""
        memo, labels = self.memo, self.labels
        a = memo["assessment"]
        self.heading(labels["sections"]["essentials"], 1)
        self.field_label(labels["answer"])
        self.markdown(memo["short_answer"] or "—")
        amount = essential_amount(memo)
        if amount and amount[0] == "calculation":
            self.amount_line(amount[1])
        elif amount:
            self.field_label(labels["amount"])
            for item in amount[1]:
                paragraph = self.document.add_paragraph(style="List Bullet")
                paragraph.add_run(
                    f"{self.plain(item['label'])}{labels['colon']}"
                ).bold = True
                sources = self.refs(
                    item["citations"], item["label"], item["value"]
                ).strip()[1:-1]
                support = "; ".join(
                    part
                    for part in (self.plain(item["basis"]), sources)
                    if part
                )
                self.inline(
                    paragraph,
                    self.resolve(item["value"])
                    + (f" ({support})" if support else ""),
                )
        if a["scenarios"]:
            self.field_label(labels["scenarios"])
            self.table(
                [
                    (
                        labels["columnScenario"],
                        lambda s: " ".join(
                            part
                            for part in (
                                f"**{s['id']}.**" if s["id"] else "",
                                self.bare(s["condition"]),
                            )
                            if part
                        ),
                    ),
                    (
                        labels["columnResult"],
                        lambda s: self.bare(s["outcome"]),
                    ),
                    (
                        labels["columnRange"],
                        lambda s: self.bare(s["amount_range"]),
                    ),
                ],
                a["scenarios"],
            )
        todo = todo_rows(memo)
        if self.compact:
            self.essential_todo()
        elif todo:
            self.field_label(labels["todo"])
            self.todo_table(todo)
        if memo["risks"]:
            self.labelled(labels["mainRisk"], memo["risks"][0])
        if a["chances"]:
            paragraph = self.labelled(
                labels["chances"],
                f"**{labels['chancesRatings'][a['chances']['rating']]}** — "
                f"{a['chances']['reason']}",
            )
            paragraph.add_run(f" ({labels['chancesNote']})").italic = True
        if a["confidence"]:
            self.labelled(
                labels["reliability"],
                f"**{labels['reliabilityLevels'][a['confidence']['level']]}** — "
                f"{a['confidence']['reason']}",
            )
        state, parts = verification_line(memo)
        line = " · ".join(parts)
        if state != "unavailable":
            # The note has no method appendix: the page and the full
            # dossier give the details.
            details = (
                "verificationElsewhere"
                if self.compact
                else "verificationDetails"
            )
            # A quote found verbatim is not a legal review of its reading.
            line = f"{labels['verificationLead']} {line} · {labels[details]}"
        self.note(line)

    def essential_todo(self) -> None:
        """Page 1's « À faire » in the note: three rows, then the pointer."""
        labels = self.labels
        rows = note_todo(self.memo)[0]
        if rows:
            self.field_label(labels["todo"])
            self.todo_table(rows, short=True, brief=True, sourced=False)
        if has_procedure_section(self.memo):
            self.note(
                fill(
                    labels["allDeadlinesIn"],
                    section=labels["sections"]["procedure"],
                )
            )

    def amount_line(self, calc: dict[str, Any]) -> None:
        """« Montant »: the figure on its own line, larger and in bold
        (``amount_headline``), then the calculation's text with its sources
        and the interest; an undetermined calculation gives its reason."""
        labels = self.labels
        sources = calc["citations"] + (calc["rate"] or {}).get("citations", [])
        if not calc["determined"]:
            # Only an explicitly determined calculation shows a figure;
            # otherwise its reason, never its text (which may carry the
            # figure the engine did not confirm).
            reason = undetermined_reason(calc)
            undetermined = f"**{labels['amountUndetermined']}**"
            text = (
                f"{undetermined}{labels['colon']}{reason}"
                if reason
                else undetermined
            )
            self.labelled(labels["amount"], text, sources)
        else:
            from docx.shared import Pt

            self.field_label(labels["amount"])
            headline = amount_headline(calc, self.language)
            if headline:
                run = self.document.add_paragraph().add_run(headline)
                run.bold = True
                run.font.size = Pt(16)
            if calc["text"] or sources:
                self.paragraph(
                    self.resolve(calc["text"])
                    + self.refs(sources, calc["text"])
                )
        if calc["interest"]:
            self.labelled(labels["interest"], calc["interest"])

    def deadline_texts(
        self, row: dict[str, Any], short: bool, brief: bool
    ) -> list[str]:
        """The deadline texts a cell shows (``deadline_cell``)."""
        if not short:
            return [str(row["deadline"])]
        lead, full = step_deadline(row)
        return [lead] if brief or not full else [lead, full]

    def deadline_cell(
        self,
        row: dict[str, Any],
        *,
        short: bool,
        brief: bool = False,
        forfeiture: bool = False,
    ) -> str:
        """A step's time limit as a cell, ``forfeiture`` flagged after it.

        The full dossier shows the deadline as written. The note leads with
        ``deadline_short``: alone on page 1 (``brief``); elsewhere in bold,
        the deadline in full on the line under it, so no starting point or
        caveat is lost (``step_deadline``).
        """
        texts = [
            self.resolve(text)
            for text in self.deadline_texts(row, short, brief)
        ]
        lead = texts[0]
        if len(texts) > 1 and lead and "*" not in lead:
            lead = f"**{lead}**"
        flag = f"**{self.labels['forfeiture']}**" if forfeiture else ""
        first = " — ".join(part for part in (lead, flag) if part)
        return "\n".join(part for part in (first, *texts[1:]) if part)

    def todo_table(
        self,
        rows: list[dict[str, Any]],
        *,
        short: bool = False,
        brief: bool = False,
        sourced: bool = True,
    ) -> None:
        """What to do: action, deadline, trigger, authority and basis.

        ``short`` (the note) leads with ``deadline_short`` when there is
        one, the deadline in full under it (``step_deadline``); ``brief``
        (the note's page 1) shows the lead alone and leaves out the trigger
        and the authority; without ``sourced`` (page 1), no basis column
        and no markers.
        """
        labels = self.labels

        def shown(row: dict[str, Any]) -> list[str]:
            texts = [row["action"], *self.deadline_texts(row, short, brief)]
            return (
                texts if brief else [*texts, row["trigger"], row["authority"]]
            )

        def action(row: dict[str, Any]) -> str:
            text = strip_numbering(row["action"])
            return (
                f"**{self.plain(text if sourced else strip_markers(text))}**"
            )

        def deadline(row: dict[str, Any]) -> str:
            texts = (
                row
                if sourced
                else {
                    **row,
                    "deadline": strip_markers(str(row["deadline"])),
                    "deadline_short": strip_markers(
                        str(row["deadline_short"] or "")
                    ),
                }
            )
            return self.deadline_cell(
                texts, short=short, brief=brief, forfeiture=row["forfeiture"]
            )

        columns: list[tuple[str, Any]] = [
            (labels["columnAction"], action),
            (labels["columnDeadline"], deadline),
        ]
        if not brief:
            columns += [
                (
                    labels["columnTrigger"],
                    lambda r: self.resolve(r["trigger"]),
                ),
                (
                    labels["columnAuthority"],
                    lambda r: self.resolve(r["authority"]),
                ),
            ]
        if sourced:
            columns.append(
                (
                    labels["columnBasis"],
                    lambda r: self.refs(r["citations"], *shown(r)).strip()[
                        1:-1
                    ],
                )
            )
        self.table(columns, rows)

    # -- body ---------------------------------------------------------------

    def client(self, question: str) -> None:
        section = client_section(self.memo, question)
        self.heading(self.labels["sections"]["client"], 1)
        if section["established"]:
            self.field_label(self.labels["established"])
            self.bullets(section["established"])
        self.bullets(section["questions"])
        if section["assumptions"]:
            self.labelled(
                self.labels["assumptions"],
                _join_sentences(section["assumptions"]),
            )
        if section["facts_summary"]:
            self.labelled(
                self.labels["factsSummary"], section["facts_summary"]
            )

    def amounts(self) -> None:
        memo, labels, language = self.memo, self.labels, self.language
        self.heading(labels["sections"]["amounts"], 1)
        if memo["amounts"]["summary"]:
            self.markdown(memo["amounts"]["summary"])
        self.table(
            [
                (
                    labels["columnItem"],
                    lambda i: f"**{self.plain(i['label'])}**",
                ),
                (labels["columnBasis"], lambda i: self.plain(i["basis"])),
                (
                    labels["columnCalculation"],
                    lambda i: (
                        self.resolve(i["calculation"])
                        + (
                            f" ({_year(i['days'])} {labels['daysUnit']})"
                            if i["days"] is not None
                            else ""
                        )
                    ),
                ),
                # One column: « Bas » and « Haut » both at CHF 27'400 read
                # as a range where there is one figure.
                (
                    labels["amount"],
                    lambda i: format_range(
                        i["low"], i["high"], i["currency"], language
                    ),
                ),
                (
                    labels["sources"],
                    lambda i: self.refs(
                        i["citations"], i["label"], i["calculation"]
                    ).strip()[1:-1],
                ),
            ],
            quantum_rows(memo, labels, language),
        )
        rows, unclassified, more = body_comparables(memo)
        cantons = {d["id"]: d["canton"] for d in memo["case_law"]}
        if rows:
            self.field_label(labels["comparables"])
            self.table(
                [
                    (labels["columnDecision"], self.source_cell),
                    (
                        labels["columnCourt"],
                        lambda r: court_with_canton(
                            r["court"],
                            r["canton"] or cantons.get(r["source_id"], ""),
                            language,
                        ),
                    ),
                    (labels["columnYear"], lambda r: _year(r["year"])),
                    (
                        labels["columnAwarded"],
                        lambda r: format_amount(r, labels, language),
                    ),
                    (labels["columnDays"], lambda r: _year(r["days"])),
                    (
                        labels["columnMonths"],
                        lambda r: _months(r["months"], language),
                    ),
                    (
                        labels["columnDailyRate"],
                        lambda r: (
                            format_amount(
                                {
                                    "amount": r["daily_rate"],
                                    "currency": r["currency"],
                                    "unit": "per_day",
                                },
                                labels,
                                language,
                            )
                            if r["daily_rate"] is not None
                            else ""
                        ),
                    ),
                    (labels["columnBasis"], lambda r: r["basis"]),
                ],
                rows,
            )
        if self.compact:
            # The table of every amount is in the full dossier only.
            count = len(annex_amounts(memo))
            if count:
                self.note(plural(labels["amountsInFull"], count, language))
            return
        if more:
            self.note(plural(labels["moreAmountsInAnnex"], more, language))
        if unclassified:
            self.note(
                plural(labels["comparablesInAnnex"], unclassified, language)
            )

    def analysis(self) -> None:
        if self.compact:
            self.analysis_note()
            return
        memo, labels = self.memo, self.labels
        self.heading(labels["sections"]["analysis"], 1)
        provisions = cited_provisions(memo)
        for position, issue in enumerate(memo["issues"]):
            question = self.plain(strip_numbering(issue["question"]))
            self.heading(f"{position + 1}. {question}", 2)
            # The provisions' text is in appendix B, once.
            self.issue_body(issue, provisions[position])
        if memo["arguments"]["for"]:
            self.field_label(labels["argumentsFor"])
            self.items(memo["arguments"]["for"])

    def analysis_note(self) -> None:
        """The analysis by issue, as the note has it.

        Each issue keeps its whole analysis, names the statutes it cites
        (their paragraph is in appendix B) and ends with its arguments for
        and against. An issue about procedure too: its reasoning is rarely
        in « Procédure et délais », whose table holds the steps only.
        """
        memo, labels = self.memo, self.labels
        self.heading(labels["sections"]["analysis"], 1)
        arguments = issue_arguments(memo)
        provisions = cited_provisions(memo)
        for position, issue in enumerate(memo["issues"]):
            question = self.plain(strip_numbering(issue["question"]))
            self.heading(f"{position + 1}. {question}", 2)
            self.issue_body(issue, provisions[position])
            group = arguments["issues"][position]
            if group["for"]:
                self.field_label(labels["issueFor"])
                self.items(group["for"])
            if group["against"]:
                self.field_label(labels["issueAgainst"])
                self.items(group["against"])
        if arguments["for"]:
            self.field_label(labels["argumentsFor"])
            self.items(arguments["for"])

    def issue_body(
        self, issue: dict[str, Any], provisions: list[dict[str, Any]]
    ) -> None:
        """An issue's conclusion first, then its confidence, analysis and
        cited provisions: the answer, then its reasons."""
        labels = self.labels
        if issue["conclusion"]:
            self.labelled(labels["conclusion"], issue["conclusion"])
        self.labelled(
            labels["confidence"],
            labels["confidenceLevels"][issue["confidence"]],
        )
        if issue["analysis"]:
            self.markdown(issue["analysis"])
        if provisions:
            names = " · ".join(statute_label(basis) for basis in provisions)
            # The note's appendix B gives no text: no pointer to it.
            letter = (
                None if self.compact else self.annex_letters.get("statutes")
            )
            if letter:
                names += (
                    f" ({fill(labels['provisionsInAnnex'], letter=letter)})"
                )
            self.labelled(labels["citedProvisions"], names)
        # The statutes are named above: the other sources only.
        named = {basis["id"] for basis in provisions}
        extra = [
            key
            for key in extra_citations(
                issue["citations"], issue["analysis"], issue["conclusion"]
            )
            if key not in named
        ]
        sources = self.refs(extra, " ").strip()[1:-1]
        if sources:
            self.labelled(labels["sources"], sources)

    def risks(self) -> None:
        self.heading(self.labels["sections"]["risks"], 1)
        risks = (
            issue_arguments(self.memo)["risks"]
            if self.compact
            else risks_section(self.memo)
        )
        self.items(risks)

    def items(self, items: list[dict[str, Any]]) -> None:
        """Arguments or risks as bullets, each with its references."""
        for item in items:
            self.paragraph(
                self.resolve(item["text"])
                + self.refs(item["citations"], item["text"]),
                "List Bullet",
            )

    def procedure(self) -> None:
        labels = self.labels
        self.heading(labels["sections"]["procedure"], 1)

        def step(row: dict[str, Any]) -> str:
            text = f"**{self.plain(strip_numbering(row['step']))}**"
            return (
                f"{text} — {self.plain(row['details'])}"
                if row["details"]
                else text
            )

        self.table(
            [
                (labels["columnStep"], step),
                (
                    labels["columnDeadline"],
                    lambda r: self.deadline_cell(r, short=self.compact),
                ),
                (
                    labels["columnTrigger"],
                    lambda r: self.resolve(r["trigger"]),
                ),
                (
                    labels["columnAuthority"],
                    lambda r: self.resolve(r["authority"]),
                ),
                (
                    labels["columnBasis"],
                    lambda r: self.refs(
                        r["citations"],
                        r["step"],
                        r["details"],
                        *self.deadline_texts(r, self.compact, False),
                        r["trigger"],
                        r["authority"],
                    ).strip()[1:-1],
                ),
            ],
            self.memo["procedure"],
        )
        others = note_todo(self.memo)[1] if self.compact else []
        if others:
            self.field_label(labels["otherActions"])
            self.todo_table(others, short=True)

    def to_complete(self, question: str) -> None:
        """« Faits : établi et à démontrer »: the established facts, then
        what to prove by theme, or the client questions and documents."""
        labels = self.labels
        section = to_complete_section(self.memo, question)
        self.heading(labels["sections"]["toComplete"], 1)
        if section["established"]:
            self.heading(labels["established"], 2)
            self.bullets(section["established"])
            if section["themes"] or section["questions"]:
                self.heading(labels["toProve"], 2)
        for theme in section["themes"]:
            if theme["theme"]:
                self.field_label(self.plain(theme["theme"]))
            if theme["stakes"]:
                self.labelled(labels["stakes"], theme["stakes"])
            self.bullets(theme["questions"])
            if theme["documents"]:
                self.labelled(
                    labels["documentsLabel"],
                    _join_sentences(theme["documents"]),
                )
        if section["questions"]:
            self.field_label(labels["questionsLabel"])
            self.bullets(section["questions"])
        if section["documents"]:
            self.field_label(labels["documentsLabel"])
            for item in section["documents"]:
                self.paragraph(f"☐ {self.resolve(item)}")
        if section["assumptions"]:
            self.labelled(
                labels["assumptions"], _join_sentences(section["assumptions"])
            )
        if section["facts_summary"]:
            self.labelled(labels["factsSummary"], section["facts_summary"])

    def evidence(self) -> None:
        self.heading(self.labels["sections"]["evidence"], 1)
        for item in evidence_section(self.memo):
            self.paragraph(f"☐ {self.resolve(item)}")

    def limits(self) -> None:
        self.heading(self.labels["sections"]["limits"], 1)
        self.bullets(limits_section(self.memo))

    def conclusions(self) -> None:
        labels = self.labels
        section = conclusions_section(self.memo)
        if section is None:
            return
        kind, content, pleading = section
        self.heading(conclusions_title(self.memo, labels), 1)
        if kind == "conclusions":
            if pleading:
                self.field_label(labels["sections"]["conclusions"])
            for number, item in enumerate(content, start=1):
                self.numbered(number, self.resolve(item))
        elif content:
            if content["title"]:
                self.field_label(self.plain(content["title"]))
            for number, part in enumerate(content["outline"], start=1):
                self.numbered(number, self.resolve(strip_numbering(part)))
        if pleading:
            self.field_label(labels["pleadingOutline"])
            self.bullets(pleading)

    # -- dispatch -----------------------------------------------------------

    def section(self, name: str, question: str) -> None:
        """Write the body section ``name`` (a key of ``sections``)."""
        writers: dict[str, Any] = {
            "essentials": self.essentials,
            "client": lambda: self.client(question),
            "amounts": self.amounts,
            "analysis": self.analysis,
            "risks": self.risks,
            "procedure": self.procedure,
            "evidence": self.evidence,
            "toComplete": lambda: self.to_complete(question),
            "limits": self.limits,
            "conclusions": self.conclusions,
        }
        writers[name]()

    def annex(self, key: str, title: str) -> None:
        """Write the appendix ``key`` (a key of ``annexSections``)."""
        writers: dict[str, Any] = {
            "caseLaw": self.case_law_note if self.compact else self.case_law,
            "statutes": self.statutes_note if self.compact else self.statutes,
            "amounts": self.amounts_annex,
            "method": self.method,
        }
        writers[key](title)

    # -- appendix -----------------------------------------------------------

    def case_law(self, title: str) -> None:
        labels, language = self.labels, self.language
        cited, others = case_law_annex(self.memo)
        self.heading(title, 1)
        if cited:
            self.field_label(labels["citedDecisions"])
            for level, decisions in group_case_law(cited):
                self.heading(labels["levels"][level], 3)
                for decision in decisions:
                    self.decision_card(decision)
        if others:
            self.field_label(labels["otherDecisions"])
            ordered = [d for _, group in group_case_law(others) for d in group]
            self.table(
                [
                    (
                        labels["columnDecision"],
                        lambda d: Linked(
                            decision_label(d), self.decision_url(d), bold=True
                        ),
                    ),
                    (
                        labels["columnCourt"],
                        lambda d: court_with_canton(
                            d["court"], d["canton"], language
                        ),
                    ),
                    (
                        labels["columnDate"],
                        lambda d: format_date(d["decision_date"], language),
                    ),
                    (labels["outcome"], lambda d: self.plain(d["outcome"])),
                    (labels["columnHolding"], self.other_holding),
                    (
                        labels["columnAssessment"],
                        lambda d: other_decision_assessment(d, labels),
                    ),
                ],
                ordered,
            )
            if any(d["source"] == ECHR_SOURCE for d in others):
                self.note(ECHR_CREDIT)

    def case_law_note(self, title: str) -> None:
        """Appendix A of the note: a table row per decision the body cites.

        The decision (citation, court, date, outcome, the issues it
        addresses) and what it brings (its holding); grouped by level,
        practice under its own heading. No facts, quotes nor other
        passages, and the others are counted in one line: the page and the
        full dossier give them.
        """
        labels, language = self.labels, self.language
        cited, others = case_law_annex(self.memo)
        self.heading(title, 1)
        for level, decisions in group_case_law(cited):
            self.heading(labels["levels"][level], 3)
            self.table(
                [
                    (labels["columnDecision"], self.decision_cell),
                    (
                        labels["columnHolding"],
                        lambda d: self.plain(d["holding"]),
                    ),
                ],
                decisions,
                shares=(1, 2),
            )
        if any(d["source"] == ECHR_SOURCE for d in cited):
            self.note(ECHR_CREDIT)
        if others:
            self.note(
                plural(labels["otherDecisionsCount"], len(others), language)
            )

    def decision_cell(self, decision: dict[str, Any]) -> Linked:
        """Citation (linked to its page), court and date, outcome,
        « questions 1, 3 »."""
        court = court_with_canton(
            decision["court"], decision["canton"], self.language
        )
        when = ", ".join(
            part
            for part in (court, decision_date_label(decision, self.language))
            if part
        )
        lines = [
            when,
            self.plain(decision["outcome"]),
            issue_numbers_label(
                decision["issues"], self.issue_numbers, self.labels
            ),
        ]
        return Linked(
            decision_label(decision),
            self.decision_url(decision),
            "\n".join(line for line in lines if line),
            bold=True,
        )

    def quoted(self, quote: str, pinpoint: str = "") -> str:
        """``« quote » (pinpoint) — Extrait vérifié``, the quote in italics."""
        # In italics, unless an asterisk of its own would break them.
        text = f"« {quote} »" if "*" in quote else f"*« {quote} »*"
        where = f" ({pinpoint})" if pinpoint else ""
        return f"{text}{where} — {self.labels['quoteVerified']}"

    def other_holding(self, decision: dict[str, Any]) -> str:
        """The holding, whole, and the facts of a decision in the table."""
        holding = self.plain(decision["holding"])
        facts = self.plain(decision["facts"])
        if not facts:
            return holding
        line = f"*{self.labels['decisionFacts']}{self.labels['colon']}{facts}*"
        return f"{holding}\n{line}" if holding else line

    def decision_card(self, decision: dict[str, Any]) -> None:
        labels = self.labels
        passage = verified_passage(decision)
        self.link(
            self.document.add_paragraph(),
            decision_reference(decision, self.language, decision["pinpoint"]),
            self.decision_url(decision),
            bold=True,
        )
        if decision["outcome"]:
            self.labelled(labels["outcome"], decision["outcome"])
        if decision["facts"]:
            self.labelled(labels["decisionFacts"], decision["facts"])
        if decision["holding"]:
            self.labelled(labels["holding"], decision["holding"])
        if passage:
            quote, pinpoint = passage
            para = self.document.add_paragraph()
            para.add_run(f"« {quote} »").italic = True
            if pinpoint:
                para.add_run(f" ({pinpoint})")
        points = other_points(decision)
        if points:
            # Every point the reader recorded, as the page shows it.
            self.field_label(labels["otherPassages"])
            for point in points:
                para = self.document.add_paragraph(style="List Bullet")
                if point["rule"]:
                    self.inline(para, self.resolve(point["rule"]))
                if point["pinpoint"]:
                    para.add_run(
                        f" ({point['pinpoint']})"
                        if point["rule"]
                        else f"({point['pinpoint']})"
                    )
                if point["quote"]:
                    status = labels[
                        "quoteVerified"
                        if point["quote_verified"]
                        else "quoteUnverified"
                    ]
                    para.add_run().add_break()
                    para.add_run(f"« {point['quote']} »").italic = True
                    para.add_run(f" — {status}")
        flags = assessment_labels(decision, labels, self.issue_numbers)
        if flags:
            self.labelled(labels["assessment"], " · ".join(flags))
        if decision["relevance"]:
            self.labelled(labels["relevance"], decision["relevance"])
        if decision["cited"]:
            self.labelled(labels["cited"], " ; ".join(decision["cited"]))
        if decision["url"]:
            self.document.add_paragraph(decision["url"])
        if decision["source"] == ECHR_SOURCE:
            self.note(ECHR_CREDIT)

    def statutes(self, title: str) -> None:
        labels = self.labels
        self.heading(title, 1)
        cited_bases, uncited = statutes_annex(self.memo)
        for basis in cited_bases:
            paragraph = self.document.add_paragraph()
            heading = statute_label(basis)
            if basis["sr"]:
                heading = f"{heading} · {classified_number(basis, labels)}"
            if basis["heading"]:
                heading = f"{heading} — {basis['heading']}"
            paragraph.add_run(heading).bold = True
            cited, partial = statute_excerpt(basis)
            for line in cited.split("\n"):
                if line.strip():
                    self.document.add_paragraph(line.strip())
            if partial:
                # The whole article, as the printed page has it.
                self.field_label(labels["fullArticle"])
                for line in basis["text"].split("\n"):
                    if line.strip():
                        self.document.add_paragraph(line.strip())
            if basis["relevance"]:
                self.labelled(labels["relevance"], basis["relevance"])
            if basis["url"]:
                self.document.add_paragraph(basis["url"])
        if uncited:
            self.field_label(labels["uncitedStatutes"])
            self.bullets(
                _EM_DASH.join(
                    part
                    for part in (
                        statute_label(basis),
                        basis["heading"],
                        basis["relevance"],
                    )
                    if part
                )
                for basis in uncited
            )

    def statutes_note(self, title: str) -> None:
        """Appendix B of the note: one line per cited article.

        The article (linked to Fedlex), its SR number and its heading, no
        text; the provisions found and not cited are counted in one line:
        the page and the full dossier give their text.
        """
        labels = self.labels
        self.heading(title, 1)
        cited_bases, uncited = statutes_annex(self.memo)
        for basis in cited_bases:
            paragraph = self.document.add_paragraph(style="List Bullet")
            self.link(paragraph, statute_label(basis), basis["url"], bold=True)
            rest = []
            if basis["sr"]:
                rest.append(classified_number(basis, labels))
            if basis["heading"]:
                rest.append(basis["heading"])
            if rest:
                paragraph.add_run(" — " + " · ".join(rest))
        if uncited:
            self.note(
                plural(
                    labels["uncitedStatutesCount"], len(uncited), self.language
                )
            )

    def amounts_annex(self, title: str) -> None:
        labels, language = self.labels, self.language
        self.heading(title, 1)
        self.table(
            [
                (labels["columnDecision"], self.source_cell),
                (labels["columnYear"], lambda r: _year(r["year"])),
                (
                    labels["amount"],
                    lambda r: format_amount(r, labels, language),
                ),
                (
                    labels["columnKind"],
                    lambda r: labels["amountKinds"][r["kind"] or "unknown"],
                ),
                (labels["columnDays"], lambda r: _year(r["days"])),
                (
                    labels["columnMonths"],
                    lambda r: _months(r["months"], language),
                ),
                (labels["columnBasis"], lambda r: r["basis"]),
                (labels["columnContext"], lambda r: self.plain(r["context"])),
            ],
            annex_amounts(self.memo),
        )

    def method(self, title: str) -> None:
        memo, labels, language = self.memo, self.labels, self.language
        trace = memo["search_trace"]
        colon = labels["colon"]
        self.heading(title, 1)
        facts = [
            f"{labels['decisionsConsidered']}{colon}{_show_count(trace['decisions_considered'], language)}"
            if trace["decisions_considered"] is not None
            else "",
            f"{labels['statutesConsidered']}{colon}{_show_count(trace['statutes_considered'], language)}"
            if trace["statutes_considered"] is not None
            else "",
            f"{labels['forumCanton']}{colon}{canton_name(trace['forum_canton'], language)}"
            if trace["forum_canton"]
            else "",
            *(
                f"{labels['regimeChanges']} {format_date(change['since'], language)}{colon}{change['act']}"
                for change in trace["regime_changes"]
            ),
        ]
        facts = [fact for fact in facts if fact]
        if facts:
            self.document.add_paragraph(" · ".join(facts))
        levels = [level for level in LEVELS if level in trace["levels"]]
        if levels:
            self.table(
                [
                    (
                        labels["coverage"],
                        lambda level: labels["levels"][level],
                    ),
                    (
                        labels["coverageFound"],
                        lambda level: _show_count(
                            trace["levels"][level]["found"], language
                        ),
                    ),
                    (
                        labels["coverageRead"],
                        lambda level: _show_count(
                            trace["levels"][level]["read"], language
                        ),
                    ),
                    (
                        labels["coverageRetained"],
                        lambda level: _show_count(
                            trace["levels"][level]["retained"], language
                        ),
                    ),
                ],
                levels,
            )
        searched, without = method_sources(memo)
        if self.compact and searched:
            # The full dossier names them: over a hundred courts.
            self.note(
                fill(
                    plural(labels["sourcesInFull"], len(searched), language),
                    empty=len(without),
                )
            )
        else:
            if searched:
                self.labelled(labels["sourcesSearched"], ", ".join(searched))
            if without:
                self.labelled(labels["noResultsFrom"], ", ".join(without))
        v = memo["verification"]
        if v is None:
            self.note(labels["verificationUnavailable"])
        else:
            self.verification(v)
        if self.compact:
            # The full dossier lists the searches.
            count = search_count(memo)
            if count:
                self.note(plural(labels["searchesInFull"], count, language))
            return
        # The searches, one line each: the printed page lists them too.
        for label, queries in search_query_groups(memo, labels):
            self.field_label(f"{label} ({len(queries)})")
            for query in queries:
                self.paragraph(
                    search_query_line(query, labels, self.issue_numbers),
                    "List Bullet",
                ).paragraph_format.space_after = 0

    def verification(self, v: dict[str, Any]) -> None:
        labels = self.labels
        self.document.add_paragraph(
            fill(
                labels["citationsChecked"],
                verified=v["citations_verified"],
                total=v["citations_total"],
            )
        )
        self.document.add_paragraph(
            fill(
                labels["quotesChecked"],
                verified=v["quotes_verified"],
                total=v["quotes_total"],
            )
        )
        self.note(labels["verificationExplain"])
        if v["unsupported_statements"]:
            self.field_label(labels["unsupportedStatements"])
            self.bullets(v["unsupported_statements"])
        if v["warnings"]:
            self.field_label(labels["warnings"])
            for warning in v["warnings"]:
                self.paragraph(self.clean(warning), "List Bullet")


def _join_sentences(items: list[str]) -> str:
    """Sentences on one line: « A. B. », or « a; b » when they are fragments."""
    if all(re.search(r"[.!?…»]$", item.strip()) for item in items):
        return " ".join(items)
    return "; ".join(re.sub(r"[;.]\s*$", "", item) for item in items)


def build_research_docx(
    memo: dict[str, Any],
    *,
    question: str = "",
    facts: Iterable[dict[str, str]] = (),
    created_at: datetime | None = None,
    mode: str = "note",
    app_url: str = "",
) -> bytes:
    """Render ``memo`` into a ``.docx`` file and return its bytes.

    Parameters
    ----------
    memo
        The memo JSON (``LegalResearch.result``).
    question
        The lawyer's question, shown under the title.
    facts
        The lawyer's answers to the key questions (``LegalResearch.facts``),
        listed under the question; the sections that compare the memo's
        facts with the question read them too.
    created_at
        When the research was run, shown under the title.
    mode
        ``note`` (the default), which says each thing once, or ``full``,
        the full dossier (« The note and the full dossier » in
        docs/legal-research.md).
    app_url
        Where the app answers (``https://host/``): each decision links to
        its page there (``decision_path``). No links when empty.

    Returns
    -------
    bytes
        The ``.docx`` file.

    Raises
    ------
    ValueError
        For a ``mode`` other than those of ``MODES``.
    """
    if mode not in MODES:
        raise ValueError("The memo export mode must be 'note' or 'full'.")
    compact = mode == "note"
    # Every string written below derives from these two values: clean them
    # once so no control character can reach python-docx.
    raw = clean_json(memo) if isinstance(memo, dict) else {}
    question = clean_text(question or "").strip()
    given = [
        (clean_text(str(fact.get("question") or "")).strip(), answer)
        for fact in facts
        if (answer := clean_text(str(fact.get("answer") or "")).strip())
    ]
    normalized = normalize_memo(raw)
    labels = memo_labels(normalized["language"])
    title = normalized["title"] or question or str(labels["app"])
    document, color = new_memo_document(title)
    annexes = present_annexes(normalized, mode)
    writer = _Writer(
        normalized,
        document,
        color,
        compact=compact,
        annex_letters={key: letter for key, letter in annexes},
        app_url=app_url,
    )

    subtitle = labels["exportNote" if compact else "exportFull"]
    document.add_paragraph(str(subtitle), style="Subtitle")
    document.add_paragraph().add_run(str(labels["app"])).italic = True
    header = header_facts(normalized, created_at)
    if header:
        document.add_paragraph(" · ".join(header))
    if question and question != title:
        writer.labelled(str(labels["question"]), question)
    if given:
        writer.field_label(str(labels["factsGiven"]))
        writer.bullets(
            f"{asked} — {answer}" if asked else answer
            for asked, answer in given
        )
    # What the lawyer said: the question and the answers.
    known = " ".join([question, *(f"{a} {b}" for a, b in given)]).strip()

    sections = (
        note_sections(normalized, known)
        if compact
        else present_sections(normalized, known)
    )
    for name in sections:
        writer.section(name, known)
        if name == "essentials" and len(sections) > 1:
            writer.page_break()

    if annexes:
        writer.page_break()
        writer.heading(str(labels["sections"]["annex"]), 1)
    for key, letter in annexes:
        writer.annex(key, annex_title(key, letter, normalized, labels))

    if normalized["follow_up_questions"]:
        writer.heading(str(labels["sections"]["followUp"]), 1)
        writer.bullets(normalized["follow_up_questions"])

    disclaimer = normalized["disclaimer"] or str(labels["disclaimer"])
    writer.note(writer.plain(disclaimer))
    return document_bytes(document)


def _slug(text: str) -> str:
    ascii_text = (
        unicodedata.normalize("NFKD", text or "")
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")


def report_filename(
    title: str,
    *,
    mode: str = "note",
    language: Any = "fr",
    extension: str = "docx",
) -> str:
    """A safe ASCII file name derived from the memo title.

    Parameters
    ----------
    title
        The memo's title (or the question).
    mode
        ``note`` or ``full``: the full dossier's name adds the slug of
        ``exportFull`` in the memo's language (``…-dossier-complet.docx``).
    language
        The memo's language.
    extension
        ``docx`` or ``pdf``.

    Returns
    -------
    str
        ``indemnisation-pour-detention.docx``.
    """
    slug = _slug(title)[:60].rstrip("-") or "literev-research"
    if mode == "full":
        slug = f"{slug}-{_slug(str(memo_labels(language)['exportFull']))}"
    return f"{slug}.{extension}"
