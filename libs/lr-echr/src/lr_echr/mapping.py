"""Map a HUDOC record and its text to the app's case-law document schema.

The document shape is the one every case-law index shares (see
``docs/legal-research.md``, "Case-law indexes"): the fields read by
``lr_search.collectors`` plus the optional ``court``, ``canton``,
``citation``, ``url`` and ``title``. ECHR documents add a few fields of their
own (``ecli``, ``importance``, ``grand_chamber``, ``articles``,
``application_numbers``, ``respondents``, ``ocr``, ``truncated``,
``extracts``, ``unofficial_translation``, ``credit``). ``respondents``,
``importance`` and ``grand_chamber`` let the research search rank the cases
against Switzerland and the Court's leading cases first.

Field lengths respect the ``Document`` model columns the project workflow
copies them into (``decision_type``, ``procedure_type`` and ``result`` hold at
most 256 characters); ``standards`` is kept to 512 characters so the list of
provisions stays readable.
"""

from __future__ import annotations

import dataclasses
import re

from typing import Any, Iterable

from lr_echr.citation import (
    COMMISSION_NAMES,
    COURT_NAMES,
    article_label,
    case_name,
    format_citation,
    is_extracts,
    most_specific_articles,
)
from lr_echr.query import OFFICIAL_LANGUAGES
from lr_echr.records import HudocRecord
from lr_echr.text import detect_language, ends_mid_sentence

SOURCE_KEY = "echr"
# Credit required by the ECHR when its documents are reproduced.
CREDIT = "© ECHR-CEDH"
HUDOC_DOCUMENT_URL = "https://hudoc.echr.coe.int/{path}?i={itemid}"

_SHORT_FIELD = 256
_STANDARDS_FIELD = 512
_TITLE_LENGTH = 300

# (fr, en, de, it) labels of the document type.
_PROCEDURE_TYPES: dict[tuple[str, str], tuple[str, str, str, str]] = {
    ("judgment", "GRANDCHAMBER"): (
        "Arrêt (Grande Chambre)",
        "Judgment (Grand Chamber)",
        "Urteil (Große Kammer)",
        "Sentenza (Grande Camera)",
    ),
    ("judgment", "CHAMBER"): (
        "Arrêt (Chambre)",
        "Judgment (Chamber)",
        "Urteil (Kammer)",
        "Sentenza (Camera)",
    ),
    ("judgment", "COMMITTEE"): (
        "Arrêt (Comité)",
        "Judgment (Committee)",
        "Urteil (Ausschuss)",
        "Sentenza (Comitato)",
    ),
    ("decision", "GRANDCHAMBER"): (
        "Décision (Grande Chambre)",
        "Decision (Grand Chamber)",
        "Entscheidung (Große Kammer)",
        "Decisione (Grande Camera)",
    ),
    ("decision", "ADMISSIBILITY"): (
        "Décision (Chambre)",
        "Decision (Chamber)",
        "Entscheidung (Kammer)",
        "Decisione (Camera)",
    ),
    ("decision", "ADMISSIBILITYCOM"): (
        "Décision (Comité)",
        "Decision (Committee)",
        "Entscheidung (Ausschuss)",
        "Decisione (Comitato)",
    ),
    ("decision", "SCREENINGPANEL"): (
        "Décision du comité de filtrage",
        "Screening panel decision",
        "Entscheidung des Prüfungsausschusses",
        "Decisione del comitato di filtro",
    ),
}
_GENERIC_PROCEDURE_TYPES: dict[str, tuple[str, str, str, str]] = {
    "judgment": ("Arrêt", "Judgment", "Urteil", "Sentenza"),
    "decision": ("Décision", "Decision", "Entscheidung", "Decisione"),
    "report": (
        "Rapport de la Commission",
        "Commission report",
        "Bericht der Kommission",
        "Rapporto della Commissione",
    ),
}
_COMMISSION_PROCEDURE_TYPE = (
    "Décision de la Commission",
    "Commission decision",
    "Entscheidung der Kommission",
    "Decisione della Commissione",
)
_LANGUAGE_INDEX = {"fr": 0, "en": 1, "de": 2, "it": 3}
# Credit for third-party translations: label, and the word for a summary.
_TRANSLATION_LABELS = {
    "fr": ("Traduction non officielle", "résumé"),
    "en": ("Unofficial translation", "summary"),
    "de": ("Nichtamtliche Übersetzung", "Zusammenfassung"),
    "it": ("Traduzione non ufficiale", "sintesi"),
}
# "- [Traduction française] par O. Bleicker", "- [German Translation]
# summary by the Austrian Institute for Human Rights (ÖIM)".
_TRANSLATION_NOTE_RE = re.compile(r"\[[^\]]*\](?P<rest>.*)$")
_TRANSLATOR_RE = re.compile(r"\b(?:by|par|von|da)\s+(?:the\s+)?(?P<who>.+)$")
# The application number in the header of a decision or report.
_HEADER_APPNO_RE = re.compile(
    r"(?:application|requête|beschwerde|ricorso)\s+"
    r"(?:no\.?|n[°o]\.?|nr\.?|n\.)\s*(?P<number>\d{1,6}/\d{2})\b",
    re.IGNORECASE,
)
# Headings followed by a paragraph that says what the case is about, by
# priority: the case summary of recent judgments and decisions, the
# complaints section of decisions, the summary page of 1990s judgments.
_SUBJECT_HEADINGS: tuple[frozenset[str], ...] = (
    frozenset(
        {"subject matter of the case", "introduction", "objet de l'affaire"}
    ),
    frozenset({"complaint", "complaints", "grief", "griefs"}),
    frozenset({"summary", "résumé", "sommaire"}),
)
# Boilerplate lines between a summary heading and the summary itself.
_SUMMARY_BOILERPLATE = ("judgment delivered", "arrêt rendu", "arrêt prononcé")
_FOOTNOTE_RE = re.compile(r"\[\d+\]")
_KEYWORD_SEGMENT_RE = re.compile(
    r"^(?:article|art\.?)\s+(?:p\d+-)?\d+[\w-]*\s+-\s+(?P<keyword>.+)$",
    re.IGNORECASE,
)
_ARTICLE_TITLE_RE = re.compile(
    r"(?:article|art\.?)\s+(?:p\d+-)?\d+[\w-]*\s+-\s+(?P<title>[^(]+)",
    re.IGNORECASE,
)
# Candidate end of a sentence: a full stop, an optional closing quote, spaces
# and an opening quote or letter. ``first_sentence`` then rejects initials,
# abbreviations and a lower-case continuation.
_SENTENCE_END_RE = re.compile(
    r"[.!?](?P<close>\s?[\"\u00bb\u201d)])?\s+(?=[\"\u00ab\u201c(]?\s?(?P<next>[^\W\d_]))"
)
_ABBREVIATIONS = frozenset(
    {
        "al",
        "art",
        "arts",
        "cf",
        "ch",
        "consid",
        "dr",
        "e.g",
        "i.e",
        "ibid",
        "let",
        "lit",
        "m",
        "me",
        "mm",
        "mme",
        "mmes",
        "mr",
        "mrs",
        "ms",
        "no",
        "nos",
        "p",
        "para",
        "paras",
        "pp",
        "prof",
        "st",
        "vol",
    }
)
_INITIALS_RE = re.compile(r"(?:[^\W\d_]\.)*[^\W\d_]?")
# HUDOC thesaurus qualifiers glued to article titles: "Freedom of expression
# -{General}", "Liberté d'expression-{général}".
_THESAURUS_SUFFIX_RE = re.compile(r"\s*-\s*\{[^{}]*\}")
# "12. " or, in OCR text, "12 ".
_PARAGRAPH_NUMBER_RE = re.compile(r"^\d{1,3}\.?\s+")


# -- helpers ----------------------------------------------------------------


def _unique(values: Iterable[str]) -> list[str]:
    """Return ``values`` cleaned of spacing, without case-folded repeats."""
    unique: list[str] = []
    seen: set[str] = set()
    for value in values:
        value = " ".join(value.split()).strip(" ;,-")
        if value and value.casefold() not in seen:
            seen.add(value.casefold())
            unique.append(value)
    return unique


def fit_items(items: Iterable[str], limit: int, separator: str = "; ") -> str:
    """Join ``items`` without exceeding ``limit`` characters.

    Items that do not fit are replaced by an ellipsis; a single item longer
    than ``limit`` is cut at a word boundary.

    Parameters
    ----------
    items
        Values to join, in order.
    limit
        Maximum length of the result.
    separator
        Text placed between two items.

    Returns
    -------
    str
        The joined text, at most ``limit`` characters long.
    """
    values = [item for item in items if item]
    joined = separator.join(values)
    if len(joined) <= limit:
        return joined
    kept: list[str] = []
    for value in values:
        candidate = separator.join([*kept, value, "\u2026"])
        if len(candidate) > limit:
            break
        kept.append(value)
    if kept:
        return separator.join([*kept, "\u2026"])
    return _shorten(values[0], limit)


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: max(0, limit - 1)].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut}\u2026"


# -- conclusion -------------------------------------------------------------


def split_conclusion(conclusion: str) -> list[str]:
    """Split a HUDOC conclusion into its outcome items.

    HUDOC separates items with ``;`` but also uses ``;`` inside the
    bracketed keyword lists, so only top-level separators split. An item that
    starts with a bracket continues the previous one.

    Parameters
    ----------
    conclusion
        The HUDOC ``conclusion`` column.

    Returns
    -------
    list[str]
        One string per outcome, with ``; `` spacing inside brackets.
    """
    items: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in conclusion:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        if char == ";" and depth == 0:
            items.append("".join(buffer))
            buffer = []
            continue
        buffer.append(char)
    items.append("".join(buffer))
    merged: list[str] = []
    for item in items:
        item = _THESAURUS_SUFFIX_RE.sub("", item)
        item = " ".join(re.sub(r"\s*;\s*", "; ", item).split())
        if not item:
            continue
        if item.startswith("(") and merged:
            merged[-1] = f"{merged[-1]} {item}"
        else:
            merged.append(item[0].upper() + item[1:])
    return merged


def _bracket_groups(item: str) -> list[str]:
    """Return the contents of the top-level brackets of ``item``."""
    groups: list[str] = []
    depth = 0
    start = 0
    for index, char in enumerate(item):
        if char == "(":
            if depth == 0:
                start = index + 1
            depth += 1
        elif char == ")" and depth:
            depth -= 1
            if depth == 0:
                groups.append(item[start:index])
    return groups


def conclusion_outcomes(items: Iterable[str]) -> list[str]:
    """Return each outcome without its bracketed details, de-duplicated.

    ``Violation de l'article 3 - Interdiction de la torture (Article 3 -
    Traitement dégradant) (Volet matériel)`` becomes ``Violation de
    l'article 3 - Interdiction de la torture``.
    """
    outcomes = []
    for item in items:
        head = item.split("(", 1)[0].strip()
        if not head:
            # The whole item is bracketed: keep its words.
            head = item.replace("(", " ").replace(")", " ")
        outcomes.append(head)
    return _unique(outcomes)


def conclusion_keywords(items: Iterable[str]) -> list[str]:
    """Return the Convention rights and keywords named in the conclusion.

    ``Violation of Article 11 - Freedom of assembly and association (Article
    11-1 - Freedom of association;Freedom of peaceful assembly)`` yields
    ``Freedom of assembly and association``, ``Freedom of association`` and
    ``Freedom of peaceful assembly``.
    """
    keywords: list[str] = []
    for item in items:
        head = item.split("(", 1)[0]
        title = _ARTICLE_TITLE_RE.search(head)
        if title:
            keywords.append(title.group("title"))
        for group in _bracket_groups(item):
            in_keywords = False
            for segment in group.split(";"):
                segment = segment.strip()
                match = _KEYWORD_SEGMENT_RE.match(segment)
                if match:
                    keywords.append(match.group("keyword"))
                    in_keywords = True
                elif in_keywords and segment:
                    keywords.append(segment)
    return _unique(keywords)


# -- title ------------------------------------------------------------------


def first_sentence(paragraph: str, limit: int = _TITLE_LENGTH) -> str:
    """Return the first sentence of ``paragraph``, at most ``limit`` long."""
    paragraph = " ".join(paragraph.split())
    sentence = paragraph
    for match in _SENTENCE_END_RE.finditer(paragraph):
        if not match.group("next").isupper():
            continue
        word = paragraph[: match.start()].rsplit(" ", 1)[-1]
        word = word.lstrip('(\u00ab"\u201c').casefold()
        if _INITIALS_RE.fullmatch(word) or word in _ABBREVIATIONS:
            continue  # Initials ("X.", "A.B.") or an abbreviation ("no.").
        sentence = paragraph[: match.start() + 1] + (
            match.group("close") or ""
        )
        break
    return _shorten(sentence.strip(), limit)


def _heading(block: str) -> str:
    text = _FOOTNOTE_RE.sub("", " ".join(block.split()))
    return text.replace("\u2019", "'").strip(" .:").casefold()


def subject_line(text: str) -> str:
    """Return the first sentence of the paragraph that says what the case is.

    Recent judgments and decisions open with a heading (``SUBJECT MATTER OF
    THE CASE``, ``INTRODUCTION``, ``OBJET DE L'AFFAIRE``) followed by one
    paragraph that states what the case is about. Decisions without it state
    the applicant's complaints under ``COMPLAINTS`` / ``GRIEFS``, and 1990s
    judgments open with a ``SUMMARY`` page.

    Parameters
    ----------
    text
        Plain text from :func:`lr_echr.text.html_to_text`.

    Returns
    -------
    str
        The first sentence of that paragraph, or ``""``.
    """
    blocks = text.split("\n\n")
    headings = [_heading(block) if len(block) < 80 else "" for block in blocks]
    for candidates in _SUBJECT_HEADINGS:
        for index, heading in enumerate(headings):
            if heading not in candidates:
                continue
            for block in blocks[index + 1 : index + 4]:
                paragraph = _PARAGRAPH_NUMBER_RE.sub("", block).strip()
                if paragraph.casefold().startswith(_SUMMARY_BOILERPLATE):
                    continue
                if paragraph:
                    return first_sentence(paragraph)
    return ""


# -- document ---------------------------------------------------------------


def procedure_type(record: HudocRecord) -> str:
    """Return the type of document in the record's language."""
    index = _LANGUAGE_INDEX.get(record.language, 1)
    if record.kind == "report":
        return _GENERIC_PROCEDURE_TYPES["report"][index]
    if record.is_commission:
        return _COMMISSION_PROCEDURE_TYPE[index]
    labels = _PROCEDURE_TYPES.get(
        (record.kind, record.branch), _GENERIC_PROCEDURE_TYPES[record.kind]
    )
    return labels[index]


def document_url(record: HudocRecord) -> str:
    """Return the public HUDOC link to the document."""
    path = "fre" if record.language == "fr" else "eng"
    return HUDOC_DOCUMENT_URL.format(path=path, itemid=record.itemid)


def credit(record: HudocRecord) -> str:
    """Return the attribution to display with the document.

    The Court's own texts carry " © ECHR-CEDH ". Third-party translations
    and summaries name their author instead (``Unofficial translation
    (summary): Austrian Institute for Human Rights (ÖIM)``), so they are not
    presented as the Court's text.

    Parameters
    ----------
    record
        The HUDOC record.

    Returns
    -------
    str
        The credit line.
    """
    if not record.unofficial_translation:
        return CREDIT
    label, summary_word = _TRANSLATION_LABELS.get(
        record.language, _TRANSLATION_LABELS["en"]
    )
    note = _TRANSLATION_NOTE_RE.search(record.docname)
    rest = note.group("rest").strip() if note else ""
    if re.search(r"\b(?:summary|résumé)\b", rest, re.IGNORECASE):
        label = f"{label} ({summary_word})"
    translator = _TRANSLATOR_RE.search(rest)
    if translator:
        return f"{label}: {translator.group('who').strip()}"
    return label


def application_numbers(record: HudocRecord, text: str) -> tuple[str, ...]:
    """Return the record's application numbers, recovered when HUDOC has none.

    A few old decisions lack ``appno``; their number is then read from the
    document header (``sur la requête N° 23549/94``), or taken as the first
    number HUDOC extracted from the text.

    Parameters
    ----------
    record
        The HUDOC record.
    text
        Plain text of the document.

    Returns
    -------
    tuple[str, ...]
        The application numbers (possibly empty).
    """
    if record.application_numbers:
        return record.application_numbers
    # Only the header: further down the text cites other applications.
    match = _HEADER_APPNO_RE.search(text[:600])
    if match:
        return (match.group("number"),)
    return record.extracted_application_numbers[:1]


def map_record(
    record: HudocRecord,
    text: str,
    *,
    collector_name: str = SOURCE_KEY,
    ocr: bool = False,
) -> dict[str, Any] | None:
    """Return the Elasticsearch document for ``record``.

    Parameters
    ----------
    record
        The HUDOC record.
    text
        Its plain text (see :func:`lr_echr.text.html_to_text` and
        :func:`lr_echr.text.pdf_to_text`).
    collector_name
        Source key written to ``collector_name`` (the index name).
    ocr
        Whether ``text`` is the OCR layer of a scanned document; stored in
        the ``ocr`` field so readers know it may contain recognition errors.

    Returns
    -------
    dict[str, Any] | None
        The document, or ``None`` when ``text`` is empty: a document without
        text is never indexed.

    Notes
    -----
    When the text is clearly in another language than HUDOC's label (some
    scans of the bilingual Decisions and Reports are filed under both
    languages), the detected language is used for the document and its
    citation. Scans that stop mid-sentence are flagged ``truncated``.
    """
    if not text.strip():
        return None
    detected = detect_language(text)
    if (
        detected in OFFICIAL_LANGUAGES
        and record.language in OFFICIAL_LANGUAGES
        and detected != record.language
    ):
        record = dataclasses.replace(record, language=detected)
    numbers = application_numbers(record, text)
    if numbers != record.application_numbers:
        record = dataclasses.replace(record, application_numbers=numbers)
    language = record.language
    name = case_name(record, text)
    items = split_conclusion(record.conclusion)
    outcomes = conclusion_outcomes(items)
    result = fit_items(outcomes, _SHORT_FIELD)
    court = (
        COMMISSION_NAMES[language]
        if record.is_commission
        else COURT_NAMES[language]
    )
    return {
        "record_key": record.itemid,
        "document_text": text,
        "document": "",
        "collector_name": collector_name,
        "decision_date": (
            record.decision_date.isoformat() if record.decision_date else None
        ),
        "decision_type": fit_items(
            record.application_numbers, _SHORT_FIELD, ", "
        ),
        "procedure_type": procedure_type(record),
        "descriptors": "; ".join(conclusion_keywords(items)),
        "standards": fit_items(
            (
                article_label(code, language)
                for code in most_specific_articles(record.articles)
            ),
            _STANDARDS_FIELD,
        ),
        "result": result,
        "summary": "; ".join(items),
        "language": language,
        "court": court,
        "canton": "",
        "citation": format_citation(record, name),
        "url": document_url(record),
        "title": subject_line(text)
        or result
        or name.render(language, numbers[0] if numbers else ""),
        "ecli": record.ecli,
        "importance": record.importance,
        "grand_chamber": record.is_grand_chamber,
        "articles": list(record.articles),
        "application_numbers": list(numbers),
        "respondents": list(record.respondents),
        "ocr": ocr,
        "truncated": ocr and ends_mid_sentence(text),
        "extracts": is_extracts(record),
        "unofficial_translation": record.unofficial_translation,
        "credit": credit(record),
    }
