"""Verifying stage: deterministic checks on the written memo.

* Every ``[Lx]`` / ``[Sx]`` marker and every ``citations`` entry must name a
  retrieved source; anything else is removed and reported.
* Issues for which no decision was found carry an explicit statement saying
  so, and the short answer says so when no decision was found at all.
* Sentences of the short answer and the issue analyses, and arguments, that
  cite nothing are listed as unsupported statements; so are time limits that
  cite no statute.
* CHF / EUR amounts and day counts that appear in no retrieved source (and
  are not an explicit product of figures in the same sentence) are flagged.
* Passages the memo puts between quotation marks must be found in the cited
  sources.
"""

from __future__ import annotations

import re

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from .i18n import t
from .text import (
    NUMBER_PATTERN,
    contains_passage,
    extract_numbers,
    normalize,
    number_values,
    split_sentences,
)

MARKER_RE = re.compile(
    r"\[\s*([LS]\s*\d{1,3}"
    r"(?:\s*(?:[,;/]|\bet\b|\band\b|\bund\b|\be\b)\s*[LS]\s*\d{1,3})*)\s*\]",
    re.IGNORECASE,
)
_ID_TOKEN_RE = re.compile(r"[LS]\s*\d{1,3}", re.IGNORECASE)
_VALID_ID_RE = re.compile(r"^[LS]\d{1,3}$")
_SENTINEL = "\x00"

_MONEY_RE = re.compile(
    r"(?:\b(?:CHF|SFr\.?|Fr\.|fr\.|EUR|euros?|francs?)|€)\s*"
    rf"(?P<a>{NUMBER_PATTERN})"
    rf"|(?P<b>{NUMBER_PATTERN})\s*(?:\.[-\u2013—]{{1,2}}\s*)?"
    r"(?:CHF|francs?\b|Franken\b|franchi\b|fr\.|Fr\.|EUR\b|euros?\b|€)"
)
_DAYS_RE = re.compile(
    rf"(?P<n>{NUMBER_PATTERN})\s*(?:jours?|Tagen?|giorni|giorno|days?)\b",
    re.IGNORECASE,
)
_CALENDAR = {7.0, 12.0, 14.0, 28.0, 29.0, 30.0, 31.0, 52.0, 360.0, 365.0}
_QUOTED_RE = re.compile(r"«\s*([^«»]{40,}?)\s*»|“([^“”]{40,}?)”")
_MARKDOWN_RE = re.compile(r"[*_`]+")
QUOTED_PASSAGE_MIN = 90.0
MIN_STATEMENT_WORDS = 6


@dataclass(slots=True)
class CitationTally:
    """Citation counts made while cleaning the markers."""

    total: int = 0
    verified: int = 0
    dropped: list[str] = field(default_factory=list)


def clean_markers(
    text: str, known: set[str], dropped: list[str]
) -> tuple[str, list[str]]:
    """Remove unknown ids from the citation markers of ``text``.

    Parameters
    ----------
    text
        Markdown text with ``[L1]`` / ``[S2, S3]`` markers.
    known
        Ids of the retrieved sources.
    dropped
        Collects the unknown ids (each once).

    Returns
    -------
    tuple[str, list[str]]
        The cleaned text (lists such as ``[S1, S2]`` become ``[S1] [S2]``)
        and every id the text cited, known or not.
    """
    cited: list[str] = []

    def replace(match: re.Match[str]) -> str:
        valid: list[str] = []
        for token in _ID_TOKEN_RE.findall(match.group(1)):
            source_id = re.sub(r"\s+", "", token).upper()
            if source_id not in cited:
                cited.append(source_id)
            if source_id in known:
                if source_id not in valid:
                    valid.append(source_id)
            elif source_id not in dropped:
                dropped.append(source_id)
        return " ".join(f"[{i}]" for i in valid) if valid else _SENTINEL

    cleaned = MARKER_RE.sub(replace, text)
    if _SENTINEL in cleaned:
        cleaned = re.sub(
            rf"[ \t]*{_SENTINEL}[ \t]*(?=[.,;:!?)\]]|$)",
            "",
            cleaned,
            flags=re.MULTILINE,
        )
        cleaned = re.sub(rf"[ \t]*{_SENTINEL}[ \t]*", " ", cleaned).strip()
    return cleaned, cited


def cited_ids(text: str) -> list[str]:
    """Return the ids cited by the markers of ``text``."""
    ids: list[str] = []
    for match in MARKER_RE.finditer(text or ""):
        for token in _ID_TOKEN_RE.findall(match.group(1)):
            source_id = re.sub(r"\s+", "", token).upper()
            if source_id not in ids:
                ids.append(source_id)
    return ids


@dataclass(slots=True)
class _Unit:
    """One citable unit of the memo: text fields plus a citations list."""

    container: dict[str, Any]
    fields: tuple[str, ...]
    has_citations: bool


def _units(memo: dict[str, Any]) -> Iterator[_Unit]:
    yield _Unit(memo, ("title", "short_answer"), False)
    yield _Unit(memo["facts"], ("summary",), False)
    for issue in memo["issues"]:
        yield _Unit(issue, ("question", "analysis", "conclusion"), True)
    yield _Unit(memo["amounts"], ("summary",), False)
    for item in memo["amounts"]["items"]:
        yield _Unit(item, ("label", "value"), True)
    for side in ("for", "against"):
        for argument in memo["arguments"][side]:
            yield _Unit(argument, ("text",), True)
    for step in memo["procedure"]:
        yield _Unit(step, ("step", "details", "deadline"), True)


def _string_lists(memo: dict[str, Any]) -> Iterator[list[str]]:
    yield memo["facts"]["assumptions"]
    yield memo["facts"]["missing_facts"]
    for key in (
        "checklist",
        "evidence",
        "client_questions",
        "pleading_outline",
    ):
        yield memo["court_preparation"][key]
    yield memo["risks"]
    yield memo["follow_up_questions"]


def clean_citations(memo: dict[str, Any], known: set[str]) -> CitationTally:
    """Clean every marker and ``citations`` list of the written memo.

    Each unit (an issue, an argument, a procedure step, an amount item, a
    list entry, the short answer) counts the distinct ids it cites; the ids
    that name a retrieved source are verified, the others removed.
    ``citations`` lists end up holding the valid ids cited inline too.
    """
    tally = CitationTally()
    for unit in _units(memo):
        ids: list[str] = []
        for name in unit.fields:
            text, cited = clean_markers(
                unit.container.get(name, ""), known, tally.dropped
            )
            unit.container[name] = text
            ids += [i for i in cited if i not in ids]
        if unit.has_citations:
            listed = [
                source_id
                for source_id in unit.container.get("citations", [])
                if _VALID_ID_RE.match(source_id)
            ]
            for source_id in listed:
                if source_id not in ids:
                    ids.append(source_id)
                if source_id not in known and source_id not in tally.dropped:
                    tally.dropped.append(source_id)
            unit.container["citations"] = [i for i in ids if i in known]
        tally.total += len(ids)
        tally.verified += sum(1 for i in ids if i in known)
    for entries in _string_lists(memo):
        for index, entry in enumerate(entries):
            text, cited = clean_markers(entry, known, tally.dropped)
            entries[index] = text
            tally.total += len(cited)
            tally.verified += sum(1 for i in cited if i in known)
    return tally


def ensure_statement(text: str, statement: str) -> str:
    """Prefix ``text`` with ``statement`` unless it already contains it."""
    if normalize(statement) in normalize(text):
        return text
    return f"{statement}\n\n{text}".strip()


def _plain(sentence: str) -> str:
    return _MARKDOWN_RE.sub("", sentence).strip()


def unsupported_statements(
    memo: dict[str, Any], statements: list[str]
) -> list[str]:
    """List the memo's assertions that cite no source.

    Parameters
    ----------
    memo
        The memo after :func:`clean_citations`.
    statements
        The engine's own statements (never reported).

    Returns
    -------
    list[str]
        Sentences of the short answer and issue analyses without a marker
        (short sentences, headings, questions and sentences ending with a
        colon are ignored), and arguments without any citation.
    """
    ignored = {normalize(statement) for statement in statements}
    found: list[str] = []

    def add(text: str) -> None:
        if text and text not in found:
            found.append(text)

    texts = [memo["short_answer"]] + [i["analysis"] for i in memo["issues"]]
    for text in texts:
        for sentence in split_sentences(text):
            if MARKER_RE.search(sentence):
                continue
            plain = _plain(sentence)
            if (
                plain.endswith((":", "?"))
                or len(plain.split()) < MIN_STATEMENT_WORDS
                or normalize(plain) in ignored
            ):
                continue
            add(plain)
    for side in ("for", "against"):
        for argument in memo["arguments"][side]:
            if not argument["citations"] and not MARKER_RE.search(
                argument["text"]
            ):
                add(_plain(argument["text"]))
    return found


def unsourced_deadlines(memo: dict[str, Any]) -> list[str]:
    """Procedure steps giving a time limit without citing a statute."""
    steps: list[str] = []
    for step in memo["procedure"]:
        deadline = step.get("deadline", "")
        if not re.search(r"\d", deadline):
            continue
        if any(source_id.startswith("L") for source_id in step["citations"]):
            continue
        steps.append(_plain(step.get("step") or deadline))
    return steps


def _texts(memo: dict[str, Any]) -> Iterator[str]:
    for unit in _units(memo):
        for name in unit.fields:
            yield unit.container.get(name, "")
    for entries in _string_lists(memo):
        yield from entries
    for decision in memo["case_law"]:
        yield decision["holding"]
        yield decision["relevance"]


def _grounded(values: set[float], corpus: set[float]) -> bool:
    return any(value in corpus for value in values)


def _is_product(value: float, sentence_values: set[float]) -> bool:
    numbers = [v for v in sentence_values if v > 0 and v != value]
    tolerance = max(0.5, 0.01 * value)
    return any(
        abs(a * b - value) <= tolerance for a in numbers for b in numbers
    )


def _is_months_in_days(value: float, corpus: set[float]) -> bool:
    return any(
        0 < months <= 120 and 29.5 <= value / months <= 31.5
        for months in corpus
    )


def unsourced_numbers(memo: dict[str, Any], corpus: set[float]) -> list[str]:
    """CHF / EUR amounts and day counts the sources do not contain.

    Parameters
    ----------
    memo
        The memo.
    corpus
        Every number in the question and the retrieved sources.

    Returns
    -------
    list[str]
        The figures as written in the memo (for example ``CHF 300``), each
        once. A figure is accepted when it is in ``corpus``, when it is the
        product of two other figures of the same sentence (an explicit
        computation), or — for day counts — when it is a calendar constant
        or a number of months from the sources expressed in days.
    """
    flagged: list[str] = []
    for text in _texts(memo):
        for sentence in split_sentences(text):
            sentence_values = extract_numbers(MARKER_RE.sub(" ", sentence))
            for match in _MONEY_RE.finditer(sentence):
                token = match.group("a") or match.group("b")
                values = number_values(token)
                if _grounded(values, corpus) or any(
                    _is_product(v, sentence_values) for v in values
                ):
                    continue
                label = match.group(0).strip()
                if label not in flagged:
                    flagged.append(label)
            for match in _DAYS_RE.finditer(sentence):
                values = number_values(match.group("n"))
                if (
                    _grounded(values, corpus)
                    or values & _CALENDAR
                    or any(_is_product(v, sentence_values) for v in values)
                    or any(_is_months_in_days(v, corpus) for v in values)
                ):
                    continue
                label = match.group(0).strip()
                if label not in flagged:
                    flagged.append(label)
    return flagged


def unsourced_quotations(
    memo: dict[str, Any], sources: dict[str, str]
) -> list[str]:
    """Passages in quotation marks not found in the sources they cite.

    A quoted passage of 40 characters or more is looked up in the texts of
    the sources cited in the same paragraph, or in every source when the
    paragraph cites none.
    """
    flagged: list[str] = []
    everything = [text for text in sources.values() if text]
    for text in _texts(memo):
        for paragraph in re.split(r"\n\s*\n", text):
            quoted = [a or b for a, b in _QUOTED_RE.findall(paragraph)]
            if not quoted:
                continue
            ids = [i for i in cited_ids(paragraph) if i in sources]
            texts = [sources[i] for i in ids] or everything
            for passage in quoted:
                if not contains_passage(passage, texts, QUOTED_PASSAGE_MIN):
                    excerpt = passage.strip()
                    if len(excerpt) > 120:
                        excerpt = excerpt[:117].rsplit(" ", 1)[0] + "…"
                    if excerpt not in flagged:
                        flagged.append(excerpt)
    return flagged


@dataclass(frozen=True, slots=True)
class VerificationInput:
    """What the verifying stage checks the memo against."""

    language: str
    known_ids: set[str]
    issue_decisions: dict[str, list[str]]
    source_texts: dict[str, str]
    number_corpus: set[float]
    has_statutes: bool
    warnings: list[str]


def verify_memo(memo: dict[str, Any], data: VerificationInput) -> None:
    """Run every check and fill ``memo["verification"]`` in place.

    Parameters
    ----------
    memo
        The assembled memo; text fields are cleaned in place.
    data
        Retrieved ids, sources and the warnings of the earlier stages.
    """
    language = data.language
    tally = clean_citations(memo, data.known_ids)

    no_decision = t("statement.no_decision_issue", language)
    statements = [no_decision]
    for issue in memo["issues"]:
        cites_decision = any(i.startswith("S") for i in issue["citations"])
        if not data.issue_decisions.get(issue["id"]) and not cites_decision:
            issue["analysis"] = ensure_statement(
                issue["analysis"], no_decision
            )
            if issue["confidence"] == "high":
                issue["confidence"] = "medium"
        if not issue["citations"]:
            issue["confidence"] = "low"
    if not memo["case_law"]:
        key = (
            "statement.no_decision_memo"
            if data.has_statutes
            else "statement.no_sources"
        )
        statement = t(key, language)
        statements.append(statement)
        memo["short_answer"] = ensure_statement(
            memo["short_answer"], statement
        )

    warnings = list(data.warnings)
    warnings += [
        t("warn.citation_dropped", language, id=source_id)
        for source_id in tally.dropped
    ]
    unsupported = unsupported_statements(memo, statements)
    for step in unsourced_deadlines(memo):
        warnings.append(t("warn.deadline_unsourced", language, step=step))
    warnings += [
        t("warn.number_unsourced", language, value=value)
        for value in unsourced_numbers(memo, data.number_corpus)
    ]
    warnings += [
        t("warn.quoted_text_unsourced", language, excerpt=excerpt)
        for excerpt in unsourced_quotations(memo, data.source_texts)
    ]
    quotes = [d for d in memo["case_law"] if d["quote"]]
    memo["verification"] = {
        "citations_total": tally.total,
        "citations_verified": tally.verified,
        "quotes_total": len(quotes),
        "quotes_verified": sum(1 for d in quotes if d["quote_verified"]),
        "unsupported_statements": unsupported,
        "warnings": list(dict.fromkeys(warnings)),
    }
