"""Text helpers: normalization, quote matching, sentences, numbers, excerpts.

Everything here is deterministic. Quote matching is what lets the engine
promise that a quotation shown to a lawyer really is in the decision: the
quote is normalized (case, whitespace, typographic quotes and dashes, line-end
hyphenation) and located in the normalized decision text with rapidfuzz; when
it is found, the exact source characters are returned in place of the model's
copy.
"""

from __future__ import annotations

import re
import unicodedata

from array import array
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from statistics import median

from rapidfuzz import fuzz

_QUOTE_MAP = {
    "«": '"',
    "»": '"',
    "“": '"',
    "”": '"',
    "„": '"',
    "‟": '"',
    "\u2039": "'",
    "\u203a": "'",
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "`": "'",
    "\u00b4": "'",
    "\u2013": "-",
    "—": "-",
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2212": "-",
}
_INVISIBLE = {"\u00ad", "\u200b", "\u200c", "\u200d", "\ufeff"}


def normalize_with_map(text: str) -> tuple[str, list[int], str]:
    """Normalize ``text`` for matching and keep a map back to the source.

    Parameters
    ----------
    text
        Any text.

    Returns
    -------
    tuple[str, list[int], str]
        The normalized text, for each of its characters the index of the
        source character in the NFC form of ``text``, and that NFC form.
    """
    base = unicodedata.normalize("NFC", text or "")
    out: list[str] = []
    index: list[int] = []
    pending_space = False
    i = 0
    length = len(base)
    while i < length:
        ch = base[i]
        if ch in "-\u00ad" and out and out[-1].isalpha():
            # Line-end hyphenation: "indem-\n nité" -> "indemnité".
            j = i + 1
            while j < length and base[j].isspace():
                j += 1
            if j < length and "\n" in base[i + 1 : j] and base[j].islower():
                i = j
                continue
        if ch in _INVISIBLE:
            i += 1
            continue
        if ch.isspace():
            pending_space = bool(out)
            i += 1
            continue
        if pending_space:
            out.append(" ")
            index.append(i)
            pending_space = False
        for folded in _QUOTE_MAP.get(ch, ch).casefold():
            out.append(folded)
            index.append(i)
        i += 1
    return "".join(out), index, base


def normalize(text: str) -> str:
    """Return the normalized form of ``text`` used for matching."""
    return normalize_with_map(text)[0]


_SOURCE_CACHE_SIZE = 8


@lru_cache(maxsize=_SOURCE_CACHE_SIZE)
def _normalized_source(text: str) -> tuple[str, array[int], str]:
    """Cached :func:`normalize_with_map` for long source texts."""
    normalized, index, base = normalize_with_map(text)
    return normalized, array("I", index), base


def clear_caches() -> None:
    """Free the normalized-source cache; called at the end of each run."""
    _normalized_source.cache_clear()


@dataclass(frozen=True, slots=True)
class QuoteMatch:
    """Where a quotation was found in a source text.

    Parameters
    ----------
    score
        0 to 100 similarity of the worst-matching segment (100 = exact).
    text
        The source characters that matched, segments joined by ``" […] "``;
        empty when nothing was found.
    start
        Where the match begins in the NFC form of the source, or ``-1``.
    """

    score: float
    text: str
    start: int = -1


_ELLIPSIS_RE = re.compile(
    r"\s*(?:\[\s*(?:…|\.\.\.)\s*\]|\(\s*(?:…|\.\.\.)\s*\)|…|\.\.\.)\s*"
)
_EDGE_QUOTES = (
    "\"'«»“”„\N{SINGLE LEFT-POINTING ANGLE QUOTATION MARK}"
    "\N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK}"
    "\N{LEFT SINGLE QUOTATION MARK}\N{RIGHT SINGLE QUOTATION MARK} \n\t"
)
# Each part of a quotation (between omissions) must have this many words.
MIN_SEGMENT_WORDS = 4
# Characters allowed between two parts of an elided quotation.
MAX_SEGMENT_GAP = 300


def _align(
    segment: str, text: str, low: int, high: int
) -> tuple[float, int, int] | None:
    alignment = fuzz.partial_ratio_alignment(segment, text[low:high])
    if alignment is None:
        return None
    return (
        alignment.score,
        low + alignment.dest_start,
        low + alignment.dest_end,
    )


def _locate(
    segment: str, text: str, start: int, limit: int
) -> tuple[float, int, int] | None:
    """Find normalized ``segment`` in normalized ``text[start:limit]``."""
    position = text.find(segment, start, limit)
    if position >= 0:
        return 100.0, position, position + len(segment)
    if limit - start <= 3 * len(segment) + 400:
        return _align(segment, text, start, limit)
    words = segment.split(" ")
    candidates: set[int] = set()
    for first in range(0, max(1, len(words) - 3), 2):
        shingle = " ".join(words[first : first + 4])
        offset = len(" ".join(words[:first])) + (1 if first else 0)
        found = text.find(shingle, start, limit)
        hits = 0
        while found >= 0 and hits < 5:
            candidates.add(max(start, found - offset))
            found = text.find(shingle, found + 1, limit)
            hits += 1
        if len(candidates) > 40:
            break
    best: tuple[float, int, int] | None = None
    for candidate in sorted(candidates):
        found_span = _align(
            segment,
            text,
            max(start, candidate - 40),
            min(limit, candidate + len(segment) + 40),
        )
        if found_span is not None and (
            best is None or found_span[0] > best[0]
        ):
            best = found_span
    return best


def _expand_to_words(text: str, start: int, end: int) -> tuple[int, int]:
    while start > 0 and text[start - 1] != " ":
        start -= 1
    while end < len(text) and text[end] != " ":
        end += 1
    return start, end


def _tidy(span: str) -> str:
    """Undo line-end hyphenation and layout line breaks in a source span."""
    span = re.sub(
        r"(\w)[-\N{SOFT HYPHEN}][ \t]*\n\s*(?=[a-zà-ÿ])", r"\1", span
    )
    return re.sub(r"\s+", " ", span).strip()


def quote_segments(quote: str) -> list[str] | None:
    """Split a quotation at its omission marks.

    Returns the normalized parts, or ``None`` when a part is shorter than
    ``MIN_SEGMENT_WORDS`` words (a mosaic of fragments cannot be vouched for).
    """
    parts = [
        normalize(part.strip(_EDGE_QUOTES))
        for part in _ELLIPSIS_RE.split((quote or "").strip(_EDGE_QUOTES))
    ]
    while parts and not parts[0]:
        parts.pop(0)
    while parts and not parts[-1]:
        parts.pop()
    if not parts or any(
        len(part.split()) < MIN_SEGMENT_WORDS for part in parts
    ):
        return None
    return parts


def match_quote(quote: str, source: str) -> QuoteMatch:
    """Locate a (possibly elided) quotation in a source text.

    The parts between omission marks (``[…]``, ``(...)``, ``…``) must each
    have at least ``MIN_SEGMENT_WORDS`` words, appear in the source in the
    order quoted, and follow each other within ``MAX_SEGMENT_GAP``
    characters; otherwise the quotation is not found (score 0).

    Parameters
    ----------
    quote
        The quotation as written.
    source
        The full text the quotation should come from.

    Returns
    -------
    QuoteMatch
        Score of the worst part and the matching source characters.
    """
    segments = quote_segments(quote)
    norm_source, index, base = _normalized_source(source or "")
    if segments is None or not norm_source:
        return QuoteMatch(0.0, "")
    scores: list[float] = []
    pieces: list[str] = []
    first = -1
    start, limit = 0, len(norm_source)
    for segment in segments:
        found = _locate(segment, norm_source, start, limit)
        if found is None:
            return QuoteMatch(0.0, "")
        score, begin, end = found
        if score < 100.0:
            begin, end = _expand_to_words(norm_source, begin, end)
        if begin >= end:
            return QuoteMatch(0.0, "")
        scores.append(score)
        pieces.append(_tidy(base[index[begin] : index[end - 1] + 1]))
        if first < 0:
            first = index[begin]
        start = end
        limit = min(len(norm_source), end + MAX_SEGMENT_GAP + len(segment) * 2)
    return QuoteMatch(min(scores), " […] ".join(pieces), first)


# Similarity from which a quotation counts as found in a source.
QUOTE_MIN_SCORE = 90.0


def contains_normalized(fragment: str, source: str) -> bool:
    """Whether ``fragment`` occurs in ``source`` once both are normalized."""
    needle = normalize(fragment).strip()
    return bool(needle) and needle in _normalized_source(source or "")[0]


def best_quote_match(quote: str, sources: list[str]) -> QuoteMatch:
    """The best :func:`match_quote` result over several sources."""
    best = QuoteMatch(0.0, "")
    for source in sources:
        match = match_quote(quote, source)
        if match.score > best.score:
            best = match
    return best


# Sentences -----------------------------------------------------------------

_ABBREVIATIONS = frozenset(
    "art arts artt al let lit lett litt ch consid cons cf p pp ex abs erw "
    "bst ziff par para n no nr s ss f ff vgl z bzw etc fr sfr cst cpv op "
    "cit éd vol réf resp c seq dr me mme m mm st rz rn not prof ca env "
    "resp spéc spec sog ggf lett cfr cpv ecc pag e".split()
)
_BOUNDARY_RE = re.compile(
    r"[.!?…]+[»\"”)]*(?:\s*\[[^\]\n]{1,40}\])*\s+(?=[A-ZÀ-Ý«\"“„(])"
)
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+•]|\d{1,2}[.)])\s+")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s*")
_EMPTY_LINE_RE = re.compile(r"\s*(?:[-*+•]|\d{1,2}[.)]|#{1,6})?\s*")


_ELISION_RE = re.compile(r"^\w{1,5}['\N{RIGHT SINGLE QUOTATION MARK}]")


def _is_abbreviation(before: str) -> bool:
    words = before.rsplit(None, 1)
    word = (words[-1] if words else "").strip('([«"*_').lower()
    # "l'art.", "dell'art.": the elided article does not change the word.
    word = _ELISION_RE.sub("", word)
    return word in _ABBREVIATIONS or (len(word) == 1 and word.isalpha())


def sentence_spans(text: str) -> list[tuple[int, int]]:
    """Return the ``(start, end)`` span of every sentence of ``text``.

    Lines and list items are split first (list markers and heading marks
    are left out of the span); inside a line, a period followed by an
    upper-case letter ends a sentence unless it closes a legal abbreviation
    (``art.``, ``al.``, ``consid.``, ``E.``). Citation markers after the
    period stay with the sentence they close.
    """
    spans: list[tuple[int, int]] = []
    offset = 0
    for line in (text or "").splitlines(keepends=True):
        body = line.rstrip("\r\n")
        lead_match = _LIST_MARKER_RE.match(body) or _HEADING_RE.match(body)
        lead = lead_match.end() if lead_match else 0
        while lead < len(body) and body[lead] in " \t":
            lead += 1
        begin = lead
        for match in _BOUNDARY_RE.finditer(body, lead):
            if _is_abbreviation(body[begin : match.start()]):
                continue
            end = match.end()
            while end > begin and body[end - 1].isspace():
                end -= 1
            spans.append((offset + begin, offset + end))
            begin = match.end()
        tail = len(body.rstrip())
        if body[begin:tail].strip():
            spans.append((offset + begin, offset + tail))
        offset += len(line)
    return spans


def apply_edits(text: str, edits: list[tuple[int, int, str]]) -> str:
    """Apply ``(start, end, replacement)`` edits to ``text`` and tidy it.

    Overlapping edits keep the first (outermost) one. Lines left holding
    only a list marker or heading mark disappear, runs of spaces and spaces
    before a period or comma are repaired, and blank lines are collapsed.
    """
    if not edits:
        return text
    chosen: list[tuple[int, int, str]] = []
    for edit in sorted(edits, key=lambda e: (e[0], -(e[1] - e[0]))):
        if chosen and edit[0] < chosen[-1][1]:
            continue
        chosen.append(edit)
    for start, end, replacement in reversed(chosen):
        text = text[:start] + replacement + text[end:]
    lines: list[str] = []
    for line in text.split("\n"):
        lead_match = _LIST_MARKER_RE.match(line) or _HEADING_RE.match(line)
        lead = lead_match.end() if lead_match else 0
        body = re.sub(r" {2,}", " ", line[lead:].lstrip(" "))
        body = re.sub(r"(?<=\S) +(?=[.,](?:\s|$))", "", body).rstrip()
        if not body and line.strip():
            if _EMPTY_LINE_RE.fullmatch(line):
                continue
        lines.append(line[:lead] + body)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# Considérant headings --------------------------------------------------------

_PINPOINT_NUMBER_RE = re.compile(r"\d+(?:\.\d+)*[a-z]?")


def pinpoint_numbers(pinpoint: str) -> list[str]:
    """The numbers of a pinpoint: ``consid. 3.1 et 3.2`` -> ``3.1, 3.2``."""
    return _PINPOINT_NUMBER_RE.findall(pinpoint or "")


def _rstrip_blanks(text: str) -> str:
    """``text`` without the blanks that end it: spaces, tabs and the
    no-break spaces some courts indent their headings with (Ticino), never
    a line break."""
    end = len(text)
    while end and text[end - 1] != "\n" and text[end - 1].isspace():
        end -= 1
    return text[:end]


_LEADING_NUMBER_RE = re.compile(r"\d+(?:\.\d+)*")


def _heads_here(text: str, start: int) -> bool:
    """Whether a number at ``start`` of ``text`` opens a line or sentence.

    Blanks include no-break spaces. A number right after its own parent
    heading opens a line too: Geneva writes a considérant's first part on
    the parent's line (« 3.   3.1. À teneur … », « 2. 2.1.1. »).
    """
    stripped = _rstrip_blanks(text[:start])
    if stripped.endswith("§"):
        stripped = _rstrip_blanks(stripped[:-1])
    if not stripped or stripped.endswith("\n"):
        return True
    if stripped[-1] in ".:;!?»)]" and not _is_abbreviation(stripped[:-1]):
        previous = stripped[:-1].rsplit(None, 1)
        word = previous[-1] if previous else ""
        if not re.fullmatch(r"[\dIVXLC]+", word):
            return True
        parent = len(stripped) - 1 - len(word)
        number = _LEADING_NUMBER_RE.match(text, start)
        return (
            stripped[-1] == "."
            and word.isdigit()
            and text[parent : parent + len(word)] == word
            and number is not None
            and number.group(0).startswith(f"{word}.")
            and _heads_here(text, parent)
        )
    return False


_HEADING_NUMBER_RE = re.compile(
    r"(?<![\w.])(\d{1,3}(?:\.\d{1,2})*[a-z]?)"
    r"(?:\.\s?[-\N{EN DASH}\N{EM DASH}]{1,2}|\.|\))?(?=\s)"
)
# The running number of a published leading decision in its volume, which
# opens the decision's header: "28. Extrait de l'arrêt de la Cour de droit
# pénal dans la cause X. contre …" (BGE 139 IV 206), "6. Auszug aus dem
# Urteil der Strafrechtlichen Abteilung i.S. A. gegen …". It is not a
# considérant: a quote from the facts or the regeste must not be pinned to it.
_PUBLICATION_NUMBER_RE = re.compile(
    r"[ \t]*(?:Extrait|Auszug|Estratto|Urteil|Arr[eê]t|Sentenza|Entscheid"
    r"|D[ée]cision|Decisione|Beschluss)\b[^\n]{0,200}?"
    r"(?:\bdans la cause\b|\ben la cause\b|\bi\.\s?S\.|\bin Sachen\b"
    r"|\bnella causa\b)",
    re.IGNORECASE,
)


def _is_publication_number(text: str, match: re.Match[str]) -> bool:
    """Whether ``match`` is the header number of a published decision."""
    return bool(_PUBLICATION_NUMBER_RE.match(text, match.end()))


# A month after a number at a line start: a date wrapped onto a new line
# (« kündigte am\n15. Mai 2024 »), not a considérant.
_MONTH_AFTER_RE = re.compile(
    r"\s*(?:janv|f[eé]vr|mars|avril|mai|juin|juil|ao[uû]t|sept|oct|nov|d[eé]c"
    r"|januar|februar|m[aä]rz|april|juni|juli|august|oktober|dezember"
    r"|gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre"
    r"|ottobre|novembre|dicembre|january|february|march|june|july"
    r"|october|december)",
    re.IGNORECASE,
)
# A line that goes on with a lower-case word (« la cifra\n3. del
# contratto », « remplies :\nb) une atteinte grave »).
_LOWER_WORD_RE = re.compile(r"[^\S\n]*[a-zà-ÿ]")
# A sub-letter heading after a letter heading (« c) aa) Pour clarifier »,
# ATF 121 III 156): no lower-case word.
_SUB_LETTER_RE = re.compile(r"[^\S\n]*([a-z])\1\)(?=\s)")
_DASH_RE = re.compile(r"[-\N{EN DASH}\N{EM DASH}]")


def _line_before(text: str, start: int) -> str:
    """The line just above the one ``start`` is on, or ``""`` when a blank
    line or the start of the text is above it."""
    line_start = text.rfind("\n", 0, start)
    if line_start < 0:
        return ""
    previous = text.rfind("\n", 0, line_start)
    return text[previous + 1 : line_start].strip()


def _rest_of_line(text: str, end: int) -> str:
    newline = text.find("\n", end)
    return text[end : newline if newline >= 0 else len(text)]


def _expected(number: str, last: str) -> bool:
    """Whether heading ``number`` may follow heading ``last``: the next
    considérant (``4`` or ``4.1`` after ``3.2``), the next part of the
    current one (``3.3`` after ``3.2``) or its first part (``3.2.1``)."""
    parts = [int(p) for p in re.findall(r"\d+", number)]
    previous = [int(p) for p in re.findall(r"\d+", last)]
    if not previous:
        return True
    for depth, value in enumerate(previous):
        following = [*previous[:depth], value + 1]
        if parts[: len(following)] == following and all(
            p == 1 for p in parts[len(following) :]
        ):
            return True
    return (
        parts[: len(previous)] == previous
        and all(p == 1 for p in parts[len(previous) :])
        and len(parts) > len(previous)
    )


def heading_before(text: str, position: int, *, paragraphs: bool) -> str:
    """The number of the last considérant heading before ``position``.

    Parameters
    ----------
    text
        The decision's text (NFC form, as used by :func:`match_quote`).
    position
        Where the passage of interest starts.
    paragraphs
        ``True`` for judgments numbered by paragraph (ECtHR ``§ 45``),
        where headings may go up to 999; considérants otherwise go up to 99.

    Returns
    -------
    str
        For example ``"3.1"``, or ``""`` when no heading precedes.

    Notes
    -----
    A considérant number must look like one: a whole number is followed by
    ``.``, ``)`` or, in older decisions, ``.-`` (``3.``, ``3)``, ``3.-``),
    never bare, so a page number or the number of a wrapped line (``70``,
    ``45 giorni``) is not taken. Nor is a number that opens a line but goes
    on with a month (a wrapped date, « am\n15. Mai 2024 ») or with a
    lower-case word under a line without final punctuation (« la
    cifra\n3. del contratto »). Within a considérant already divided
    (``4.1``), a whole number that is not the next one (« 12. », « 13. »
    of a contract quoted under 4.1) is a list item, unless it stands alone
    on its line, closes with ``.-`` or a ``12.1`` follows (an extract that
    skips considérants: ``4.1`` then ``11.``). A number after a sentence on
    the same line (« … 70 jours. 10. Le tribunal ») must be the expected
    next heading. A heading never falls back to an earlier one: the nearest
    number that looks like a heading is taken.
    """
    found = ""
    divided = False
    for match in _HEADING_NUMBER_RE.finditer(text, 0, max(0, position)):
        number = match.group(1)
        closed = len(match.group(0)) > len(number)
        if paragraphs:
            # "45. The Court" or "§ 45": a bare number opening a wrapped line
            # ("paragraphs 1, 2,\n3 or 4") is not a paragraph number.
            before = _rstrip_blanks(text[: match.start()])
            if not closed and not before.endswith("§"):
                continue
        else:
            top = int(re.split(r"\D", number, maxsplit=1)[0])
            whole = re.fullmatch(r"\d+", number) is not None
            if top > 99 or (whole and not closed):
                continue
        if not _heads_here(text, match.start()) or _is_publication_number(
            text, match
        ):
            continue
        if not paragraphs and not _plausible_heading(
            text, match, found, divided
        ):
            continue
        found = number
        divided = "." in number
    return found


def _plausible_heading(
    text: str, match: re.Match[str], last: str, divided: bool
) -> bool:
    """Whether a considérant number that opens a line or a sentence is a
    heading after the heading ``last`` (see :func:`heading_before`);
    ``divided`` when ``last`` is a part of a considérant (``4.1``)."""
    number = match.group(1)
    if _MONTH_AFTER_RE.match(text, match.end()):
        return False
    before = _rstrip_blanks(text[: match.start()])
    if before and not before.endswith("\n"):
        # After a sentence on the same line: only the expected next one.
        return not last or _expected(number, last)
    previous = _line_before(text, match.start())
    if (
        previous
        and previous[-1] not in ".:;!?»)]"
        and _LOWER_WORD_RE.match(text, match.end())
    ):
        return False
    if not (last and divided) or "." in number or _expected(number, last):
        return True
    return (
        not _rest_of_line(text, match.end()).strip()
        or _DASH_RE.search(match.group(0)) is not None
        or any(
            True
            for start in _heading_positions(f"{number}.1", text)
            if start > match.start()
        )
    )


def heading_found(number: str, text: str) -> bool:
    """Whether ``number`` heads a considérant or paragraph of ``text``.

    The number must open a line, or follow the end of a sentence that is not
    an abbreviation, so ``ATF 143 IV 339 consid. 3.1`` quoted inside another
    considérant does not count. ``§ 45`` and ``45.`` both head paragraph 45.
    The running number of a published decision (``28. Extrait de l'arrêt
    … dans la cause …``) is not a considérant either. A considérant whose
    own heading is not written but whose parts are (``4.6`` when the text
    heads ``4.6.1`` and ``4.6.2``) is found too.
    """
    text = text or ""
    if any(True for _ in _heading_positions(number, text)):
        return True
    if _CONSIDERANT_NUMBER_RE.fullmatch(number) and any(
        True for _ in _heading_positions(number, text, parts=True)
    ):
        return True
    return _letter_heading_found(number, text)


_CONSIDERANT_NUMBER_RE = re.compile(r"\d{1,3}(?:\.\d{1,2})*")


def _heading_positions(
    number: str, text: str, *, parts: bool = False
) -> Iterator[int]:
    """Where ``number`` heads a considérant of ``text``: ``3.1``, ``3.1.``,
    ``3)`` or, in older decisions, ``2.-``; with ``parts``, where one of its
    parts does (``3.1.2`` for ``3.1``)."""
    part = r"(?:\.\d{1,2})+" if parts else ""
    pattern = re.compile(
        rf"(?<![\w.]){re.escape(number)}{part}"
        r"(?:\.\s?[-\N{EN DASH}\N{EM DASH}]{1,2}|\.|\))?(?=\s|$)",
        re.IGNORECASE,
    )
    for match in pattern.finditer(text):
        if _heads_here(text, match.start()) and not _is_publication_number(
            text, match
        ):
            yield match.start()


# The next numbered heading of an older decision (« 3.- », « 3. »).
_NEXT_HEADING_RE = re.compile(
    r"(?<![\w.])\d{1,2}(?:\.\s?[-\N{EN DASH}\N{EM DASH}]{1,2}|\.)(?=\s)"
)


def _letter_heading_found(number: str, text: str) -> bool:
    """Whether ``2b`` is the sub-heading ``b)`` under heading ``2``.

    Older decisions (ATF before about 2000) number their considérants
    ``2.-`` and split them into ``a)``, ``b)``…; their pinpoints read
    ``consid. 2b`` or ``E. 3c``. The letter must follow the heading itself
    (``2.- a)``), or open a line, before the next heading. A list is not a
    heading: inside a sentence (« les conditions suivantes : a) …; b) … »),
    or line by line under a line ending « : », « ; » or « , », or going on
    in lower case (« remplies :\na) une détention injustifiée ;\nb) une
    atteinte grave »). A considérant divided the modern way (``2.1``) has
    no letter headings.
    """
    match = re.fullmatch(r"(\d{1,2}(?:\.\d{1,2})*)([a-z])", number.lower())
    if not match:
        return False
    digits, letter = match.groups()
    if any(True for _ in _heading_positions(f"{digits}.1", text)):
        return False
    letter_re = re.compile(rf"(?<![\w.]){letter}\)(?=\s)")
    opening = re.compile(
        rf"{re.escape(digits)}\.?\s?[-\N{{EN DASH}}\N{{EM DASH}}]*"
    )
    for start in _heading_positions(digits, text):
        stop = len(text)
        for following in _NEXT_HEADING_RE.finditer(text, start + len(digits)):
            if _heads_here(text, following.start()):
                stop = following.start()
                break
        for found in letter_re.finditer(text, start, stop):
            before = text[start : found.start()].rstrip()
            if opening.fullmatch(before):
                return True
            line_start = _rstrip_blanks(text[: found.start()])
            if line_start and not line_start.endswith("\n"):
                continue
            # A list under a line ending « : » or « ; » (« les conditions
            # suivantes :\na) une détention »), or going on in lower case,
            # is no sub-heading; a sub-letter (« c) aa) ») is no word.
            if _line_before(text, found.start()).endswith((":", ";", ",")) or (
                _LOWER_WORD_RE.match(text, found.end())
                and not _SUB_LETTER_RE.match(text, found.end())
            ):
                continue
            return True
    return False


def pinpoint_found(pinpoint: str, text: str) -> bool:
    """Whether every number of ``pinpoint`` heads a considérant of ``text``.

    A pinpoint without numbers (``dispositif``) cannot be checked and passes.
    """
    return all(heading_found(n, text) for n in pinpoint_numbers(pinpoint))


# Numbers -------------------------------------------------------------------

NUMBER_PATTERN = (
    r"\d{1,3}(?:['\u2019\u00a0\u202f\u2009 ]\d{3})+(?:[.,]\d+)?"
    r"|\d+(?:[.,]\d+)?"
)
_NUMBER_RE = re.compile(rf"(?<![\d.,'\u2019])(?:{NUMBER_PATTERN})")


def number_values(token: str) -> set[float]:
    """Return every value a written number can stand for.

    ``1'000`` is 1000; ``4,5`` is 4.5; ``1.000`` may be 1000 or 1.0, so both
    are returned.

    Parameters
    ----------
    token
        A number as written.

    Returns
    -------
    set[float]
        The candidate values, rounded to two decimals.
    """
    compact = re.sub(r"['\u2019\u00a0\u202f\u2009 ]", "", token)
    match = re.fullmatch(r"(\d+)(?:([.,])(\d+))?", compact)
    if not match:
        return set()
    whole, sep, fraction = match.groups()
    values = {float(whole)} if not sep else set()
    if sep:
        values.add(float(f"{whole}.{fraction}"))
        if len(fraction) == 3:
            values.add(float(whole + fraction))
    return {round(value, 2) for value in values}


def extract_numbers(text: str) -> set[float]:
    """Return every value of every number written in ``text``.

    Numbers grouped with spaces (``4 500``) also contribute their parts, so
    a source never looks poorer in figures than it is.
    """
    values: set[float] = set()
    for match in _NUMBER_RE.finditer(text or ""):
        token = match.group(0)
        values |= number_values(token)
        if re.search(r"[\u00a0\u202f\u2009 ]", token):
            for part in re.split(r"[\u00a0\u202f\u2009 ]", token):
                values |= number_values(part)
    return values


_NUMBER_WORDS: dict[str, float] = {
    # French
    "deux": 2,
    "trois": 3,
    "quatre": 4,
    "cinq": 5,
    "six": 6,
    "sept": 7,
    "huit": 8,
    "neuf": 9,
    "dix": 10,
    "onze": 11,
    "douze": 12,
    "treize": 13,
    "quatorze": 14,
    "quinze": 15,
    "seize": 16,
    "vingt": 20,
    "trente": 30,
    "quarante": 40,
    "cinquante": 50,
    "soixante": 60,
    "septante": 70,
    "huitante": 80,
    "nonante": 90,
    "cent": 100,
    # German
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "funf": 5,
    "sechs": 6,
    "sieben": 7,
    "acht": 8,
    "neun": 9,
    "zehn": 10,
    "elf": 11,
    "zwolf": 12,
    "funfzehn": 15,
    "zwanzig": 20,
    "dreissig": 30,
    "vierzig": 40,
    "sechzig": 60,
    "neunzig": 90,
    "hundert": 100,
    # Italian
    "due": 2,
    "tre": 3,
    "quattro": 4,
    "cinque": 5,
    "sette": 7,
    "otto": 8,
    "nove": 9,
    "dieci": 10,
    "undici": 11,
    "dodici": 12,
    "quindici": 15,
    "venti": 20,
    "trenta": 30,
    "quaranta": 40,
    "sessanta": 60,
    "novanta": 90,
    "cento": 100,
    # English
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "sixty": 60,
    "ninety": 90,
    "hundred": 100,
}


@dataclass(frozen=True, slots=True)
class Figure:
    """A sum of money or a number of days written in a text.

    ``values`` holds, for each end of the figure (one, or two for a range),
    the values the written number can stand for; ``spans`` where each end's
    number (with its multiplier) is written, or nothing when the figure
    cannot be rewritten number by number (centimes after « fr. »).
    """

    label: str
    values: tuple[frozenset[float], ...]
    start: int
    end: int
    spans: tuple[tuple[int, int], ...] = ()


_CURRENCY_BEFORE = (
    r"(?:\bCHF|\bSFr\.?|\bFrs?\.|\bfrs?\.|\bEUR\b|€|\beuros?\b|\bfrancs?\b)"
)
_CURRENCY_AFTER = (
    r"(?:CHF\b|francs?\b|Franken\b|franchi\b|frs?\.|Frs?\.|EUR\b|euros?\b|€)"
)
_MULTIPLIER = (
    r"(?:\s*(?P<{name}>millions?|milliards?|Millionen|Million|Milliarden?"
    r"|Mio\.?|Mia\.?|Mrd\.?|milion[ei]|miliard[oi]|mln\.?|bn|billion"
    r"|mille|[Tt]ausend|mila|thousand|k)\b(?:(?<!k)\.)?)?"
)
_RANGE_WORDS = r"(?:[-\N{EN DASH}\N{EM DASH}]|\bà\b|\ba\b|\bbis\b|\bto\b|\bet\b|\bund\b|\be\b|\band\b)"
_DASH_SUFFIX = r"(?:\s*\.[-\N{EN DASH}\N{EM DASH}]{1,2})?"
_OF = r"(?:\s*(?:de|d'|di)\s*)?"
# The centimes older decisions write after « fr. »: « 12'021 fr. 40 » is
# 12'021.40 (two digits that are not a number of days or a percentage).
_CENTIMES = (
    r"(?:(?<=[fF]r\.)\s?(?P<c>\d{2})(?![\d'\N{RIGHT SINGLE QUOTATION MARK}]"
    r"|[.,]\d|[ \N{NO-BREAK SPACE}\N{NARROW NO-BREAK SPACE}]\d"
    r"|\s*(?:%|jours?\b|tagen?\b|giorn[io]\b|days?\b|mois\b|monat"
    r"|mes[ei]\b|ans?\b|jahr|ann[io]\b|semaines?\b|wochen?\b"
    r"|janv|f[ée]vr|mars\b|avr|mai\b|juin|juil|ao[uû]t|sept|oct|nov|d[ée]c"
    r"|jan|feb|m[äa]rz|apr|jun|jul|aug|dez|genn|febb|marzo|apri|magg"
    r"|giug|lugl|agos|sett|otto|dice)))?"
)


# The second end of a range is not a number of days, months or a
# percentage, nor a date (« CHF 5'600 bis 31. Mai »).
_NOT_MONEY_AFTER = (
    r"(?![.,]?\s*(?i:%|jours?\b|tag|giorn|days?\b|mois\b|monat|mes[ei]\b"
    r"|months?\b|ans?\b|jahr|ann[io]\b|years?\b|semaines?\b|wochen?\b"
    r"|settiman|weeks?\b|heures?\b|stunden?\b|ore\b|hours?\b|janv|f[ée]vr"
    r"|mars\b|avr|mai\b|juin|juil|ao[uû]t|sept|oct|nov|d[ée]c|m[äa]rz|apr"
    r"|jun|jul|aug|dez|genn|febb|marzo|magg|giug|lugl|agos|sett|otto|dice))"
)


def _money_re() -> re.Pattern[str]:
    number = rf"(?:{NUMBER_PATTERN})"
    range_after = (
        rf"(?P<lo>{number}){_MULTIPLIER.format(name='m1')}\s*{_RANGE_WORDS}\s*"
        rf"(?P<hi>{number}){_MULTIPLIER.format(name='m2')}{_DASH_SUFFIX}"
        rf"\s*{_OF}{_CURRENCY_AFTER}"
    )
    range_before = (
        rf"{_CURRENCY_BEFORE}\s*(?P<lo2>{number}){_MULTIPLIER.format(name='m3')}"
        rf"\s*(?:[-\N{{EN DASH}}\N{{EM DASH}}]|\bà\b|\bbis\b|\bto\b)\s*"
        rf"(?P<hi2>{number})(?![\d'])"
        rf"{_MULTIPLIER.format(name='m4')}{_NOT_MONEY_AFTER}"
    )
    before = (
        rf"{_CURRENCY_BEFORE}\s*(?P<a>{number}){_MULTIPLIER.format(name='m5')}"
    )
    after = (
        rf"(?P<b>{number}){_MULTIPLIER.format(name='m6')}{_DASH_SUFFIX}\s*"
        rf"{_OF}{_CURRENCY_AFTER}{_CENTIMES}"
    )
    # « 30 000.- », « 30'000.-- »: the dash alone writes Swiss francs (a
    # hundred or more: « 1.- » numbers a list).
    bare = (
        r"(?P<d>\d{1,3}(?:['\u2019\u00a0\u202f\u2009 ]\d{3})+|\d{3,})"
        r"(?=\.[-\N{EN DASH}\N{EM DASH}]{1,2}"
        r"(?![-\N{EN DASH}\N{EM DASH}\w]))"
    )
    # « 30k »: thousands, written without a space.
    thousands = r"(?P<k>\d{1,3}(?:[.,]\d)?)k\b"
    return re.compile(
        rf"(?<![\d.,'\N{{RIGHT SINGLE QUOTATION MARK}}])(?:{range_after})"
        rf"|{range_before}|{before}"
        rf"|(?<![\d.,'\N{{RIGHT SINGLE QUOTATION MARK}}])(?:{after})"
        rf"|(?<![\d.,'\N{{RIGHT SINGLE QUOTATION MARK}}])"
        rf"(?:{bare}|{thousands})"
    )


_MONEY_RE = _money_re()
_MILLIONS = re.compile(r"^(?:million|mio|milion|mln)", re.IGNORECASE)
_THOUSANDS = re.compile(r"^(?:mille|tausend|mila|thousand|k$)", re.IGNORECASE)
# « art. 30k » is an article, not a sum.
_ARTICLE_BEFORE_RE = re.compile(r"(?:\bart(?:\.|ikel)?|§)\s*$", re.IGNORECASE)


def _scaled(token: str, multiplier: str | None) -> frozenset[float]:
    values = number_values(token)
    if multiplier:
        factor = (
            1e3
            if _THOUSANDS.match(multiplier)
            else 1e6
            if _MILLIONS.match(multiplier)
            else 1e9
        )
        values = {round(value * factor, 2) for value in values}
    return frozenset(values)


def find_money(text: str) -> list[Figure]:
    """Find the CHF / EUR amounts written in ``text``, ranges included.

    ``CHF 200``, ``200 fr.``, ``Fr. 200.--``, ``1,5 million de francs``,
    ``de 100 à 200 fr.``, ``CHF 100-200``: a range gives both ends. A sum
    written with the Swiss dash alone (``30 000.-``) or in thousands
    (``30k``, ``CHF 30k``) is in francs.
    """
    figures: list[Figure] = []
    for match in _MONEY_RE.finditer(text or ""):
        groups = match.groupdict()

        def span(number: str, multiplier: str) -> tuple[int, int]:
            end = match.end(multiplier) if groups[multiplier] else -1
            return match.start(number), max(end, match.end(number))

        ends: tuple[frozenset[float], ...]
        spans: tuple[tuple[int, int], ...] = ()
        if groups["lo"] is not None:
            ends = (
                _scaled(groups["lo"], groups["m1"] or groups["m2"]),
                _scaled(groups["hi"], groups["m2"]),
            )
            spans = (span("lo", "m1"), span("hi", "m2"))
        elif groups["lo2"] is not None:
            ends = (
                _scaled(groups["lo2"], groups["m3"] or groups["m4"]),
                _scaled(groups["hi2"], groups["m4"]),
            )
            spans = (span("lo2", "m3"), span("hi2", "m4"))
            if max(ends[1], default=0) < min(ends[0], default=0):
                # « CHF 5'600 bis 31 »: not a range, the sum alone.
                ends = (_scaled(groups["lo2"], groups["m3"]),)
                spans = (span("lo2", "m3"),)
                figures.append(
                    Figure(
                        text[match.start() : spans[0][1]].strip(),
                        ends,
                        match.start(),
                        spans[0][1],
                        spans,
                    )
                )
                continue
        elif groups["a"] is not None:
            ends = (_scaled(groups["a"], groups["m5"]),)
            spans = (span("a", "m5"),)
        elif groups["d"] is not None:
            ends = (_scaled(groups["d"], None),)
            spans = (match.span("d"),)
        elif groups["k"] is not None:
            if _ARTICLE_BEFORE_RE.search(text, 0, match.start()):
                continue
            ends = (_scaled(groups["k"], "k"),)
            spans = ((match.start("k"), match.end()),)
        elif groups["c"] is not None:
            # The francs alone stay a candidate: « CHF 12'021 » rounds it.
            cents = int(groups["c"]) / 100
            whole = number_values(groups["b"])
            ends = (frozenset(whole | {round(v + cents, 2) for v in whole}),)
        else:
            ends = (_scaled(groups["b"], groups["m6"]),)
            spans = (span("b", "m6"),)
        figures.append(
            Figure(
                match.group(0).strip(),
                ends,
                match.start(),
                match.end(),
                spans,
            )
        )
    return figures


# A range written with one currency (« entre CHF 20'000 et 30'000 », « CHF
# 20'000 à 30'000 », « zwischen CHF 20'000 und 30'000 »): its second end has
# no currency of its own.
_PAIR_WORDS = r"(?:und|et|e|and)"
_RANGE_TAIL_RE = re.compile(
    r"\s*(?P<word>[-\N{EN DASH}\N{EM DASH}]|\b(?:à|a|bis|to|und|et|e|and)\b)"
    rf"\s*(?:{_CURRENCY_BEFORE}\s*)?(?P<n>{NUMBER_PATTERN})(?![\d'])"
    rf"{_MULTIPLIER.format(name='m')}{_NOT_MONEY_AFTER}"
    rf"(?:{_DASH_SUFFIX}\s*{_OF}{_CURRENCY_AFTER})?"
)
_RANGE_HEAD_RE = re.compile(
    r"\b(?:entre|zwischen|tra|fra|between|de|du|von|da|dal|from)\s+"
    rf"(?P<n>{NUMBER_PATTERN}){_MULTIPLIER.format(name='m')}\s*"
    r"(?:[-\N{EN DASH}\N{EM DASH}]|\b(?:à|a|bis|to|und|et|e|and)\b)\s*$",
    re.IGNORECASE,
)
# The word opening a range: « entre », « zwischen », « de … à ».
_RANGE_OPEN_RE = re.compile(
    r"\b(?:entre|zwischen|tra|fra|between|de|du|von|da|dal|from)\s*$",
    re.IGNORECASE,
)
_PAIR_OPEN_RE = re.compile(
    r"\b(?:entre|zwischen|tra|fra|between)\s*$", re.IGNORECASE
)


def money_ranges(text: str) -> list[Figure]:
    """The sums of money of ``text`` (:func:`find_money`), with a range
    whose second end has no currency read as one figure (« entre CHF
    20'000 et 30'000 », « zwischen 20'000 und CHF 30'000 »).

    The second end must not be smaller than the first, nor be a number of
    days, months or a percentage; « et », « und », « e » and « and » join
    two ends only after « entre », « zwischen », « tra » or « between ».
    """
    text = text or ""
    figures: list[Figure] = []
    for figure in find_money(text):
        if figures and figure.start < figures[-1].end:
            continue
        if len(figure.values) == 1 and figure.spans:
            figure = (
                _with_tail(text, figure) or _with_head(text, figure) or figure
            )
        figures.append(figure)
    return figures


def _with_tail(text: str, figure: Figure) -> Figure | None:
    tail = _RANGE_TAIL_RE.match(text, figure.end)
    if not tail:
        return None
    if re.fullmatch(_PAIR_WORDS, tail.group("word")) and not (
        _PAIR_OPEN_RE.search(text, 0, figure.start)
    ):
        return None
    high = _scaled(tail.group("n"), tail.group("m"))
    if not high or max(high) < min(figure.values[0], default=0):
        return None
    end = tail.end("m") if tail.group("m") else tail.end("n")
    return Figure(
        text[figure.start : tail.end()].strip(),
        (figure.values[0], high),
        figure.start,
        tail.end(),
        (figure.spans[0], (tail.start("n"), end)),
    )


def _with_head(text: str, figure: Figure) -> Figure | None:
    head = _RANGE_HEAD_RE.search(text, 0, figure.start)
    if not head:
        return None
    word = re.search(r"\S+\s*$", text[: figure.start])
    if (
        word
        and re.fullmatch(_PAIR_WORDS + r"\s*", word.group(0))
        and not (
            re.match(
                r"(?:entre|zwischen|tra|fra|between)\b", head.group(0), re.I
            )
        )
    ):
        return None
    low = _scaled(head.group("n"), head.group("m"))
    if not low or min(low) > max(figure.values[0], default=0):
        return None
    end = head.end("m") if head.group("m") else head.end("n")
    return Figure(
        text[head.start("n") : figure.end].strip(),
        (low, figure.values[0]),
        head.start("n"),
        figure.end,
        ((head.start("n"), end), figure.spans[0]),
    )


def range_opening(text: str, figure: Figure) -> int:
    """Where a range figure begins with its opening word (« entre CHF
    20'000 et 30'000 »), or the figure's start."""
    if len(figure.values) < 2:
        return figure.start
    found = _RANGE_OPEN_RE.search(text, 0, figure.start)
    return found.start() if found else figure.start


def money_values(text: str) -> set[float]:
    """Every value of every sum of money written in ``text``, in figures
    or in words (:func:`spelled_money_values`)."""
    values: set[float] = spelled_money_values(text)
    for figure in find_money(text):
        for end in figure.values:
            values |= end
    return values


# An apostrophe before the number groups thousands (« 1'000 »), unless a
# letter precedes it: Italian elides (« all'80% », « dell'80 % »).
_PERCENT_RE = re.compile(
    rf"(?:(?<![\d.,'])|(?<=[^\W\d_]'))(?P<n>{NUMBER_PATTERN})\s*"
    r"(?:%|pour\s*cent|pourcent|prozent|per\s*cento|percent)",
    re.IGNORECASE,
)
_FRACTIONS = {
    "moitie": 50.0,
    "halfte": 50.0,
    "meta": 50.0,
    "half": 50.0,
    "tiers": 33.33,
    "drittel": 33.33,
    "terzo": 33.33,
    "third": 33.33,
    "quart": 25.0,
    "viertel": 25.0,
    "quarto": 25.0,
    "quarter": 25.0,
}


def percent_values(text: str) -> set[float]:
    """Rates written in ``text``: ``50 %``, ``50 Prozent``, ``de moitié``."""
    values: set[float] = set()
    for match in _PERCENT_RE.finditer(text or ""):
        values |= number_values(match.group("n"))
    for word in re.findall(r"[a-z]+", fold(text or "")):
        if word in _FRACTIONS:
            values.add(_FRACTIONS[word])
    return values


def _word_alternation() -> str:
    words = sorted(_NUMBER_WORDS, key=len, reverse=True)
    return "|".join(re.escape(word) for word in words)


_FOLDED_NUMBER = rf"(?:{NUMBER_PATTERN}|\b(?:{_word_alternation()})\b)"

# Sums of money written in words: « trente mille francs », « vingt-cinq
# mille francs », « dreissigtausend Franken », « trentamila franchi »,
# « thirty thousand francs », « un million de francs ».
_MONEY_WORDS: dict[str, float] = {
    **_NUMBER_WORDS,
    "un": 1,
    "une": 1,
    "ein": 1,
    "eine": 1,
    "einen": 1,
    "uno": 1,
    "one": 1,
    "sei": 6,
    "cinquanta": 50,
    "settanta": 70,
    "ottanta": 80,
    "funfzig": 50,
    "siebzig": 70,
    "achtzig": 80,
    "eleven": 11,
    "forty": 40,
    "fifty": 50,
    "seventy": 70,
    "eighty": 80,
    "cents": 100,
    "mille": 1e3,
    "tausend": 1e3,
    "mila": 1e3,
    "thousand": 1e3,
    "million": 1e6,
    "millions": 1e6,
    "millionen": 1e6,
    "milione": 1e6,
    "milioni": 1e6,
}
_MONEY_WORD = "|".join(
    re.escape(word) for word in sorted(_MONEY_WORDS, key=len, reverse=True)
)
_SPELLED_MONEY_RE = re.compile(
    rf"\b(?P<words>(?:(?:{_MONEY_WORD})(?:\s+et\s+|und|[\s-]*))+?)"
    r"\s*(?:de\s+|d')?(?:francs?|franken|franchi|chf)\b"
)
_MONEY_WORD_RE = re.compile(rf"und|{_MONEY_WORD}")


def spelled_money_values(text: str) -> set[float]:
    """The sums of francs ``text`` writes in words: « trente mille francs »
    is 30'000, « dreissigtausend Franken » 30'000, « duecentomila franchi »
    200'000."""
    values: set[float] = set()
    for match in _SPELLED_MONEY_RE.finditer(fold(text or "")):
        total = current = 0.0
        for word in _MONEY_WORD_RE.findall(match.group("words")):
            value = _MONEY_WORDS.get(word, 0.0)
            if value == 100:
                current = (current or 1) * 100
            elif value >= 1000:
                total += (current or 1) * value
                current = 0
            else:
                current += value
        if total + current:
            values.add(total + current)
    return values


_DAY_UNIT = r"(?:jours?|(?:arbeits|werk)?tag(?:en?)?|giorni|giorno|days?)\b"
# « deux ou trois jours », « zwei oder drei Tage »: a span of days too.
_DAY_RANGE_WORDS = rf"(?:{_RANGE_WORDS}|\bou\b|\boder\b|\bo\b|\bor\b)"
# One day too: « CHF 200 pour un jour » (ATF 143 IV 339), « d'un jour »,
# « einen Tag », « un giorno »; not « eines Tages » (some day).
_DAYS_RE = re.compile(
    rf"(?P<lo>(?<![\d.,']){_FOLDED_NUMBER}|\b(?:une?|einen|ein|uno)\b)\s*"
    rf"(?:{_DAY_RANGE_WORDS}\s*(?P<hi>{_FOLDED_NUMBER})\s*)?{_DAY_UNIT}"
)
# « deux à trois mois de salaire », « zwei bis drei Monatslöhne »: both
# ends of a range of durations count.
# « einem Monat », « un mois », « un mese », « one month »: one.
_ONE_WORDS = (
    "eines",
    "einem",
    "einen",
    "eine",
    "ein",
    "une",
    "uno",
    "una",
    "un",
    "one",
)
# A half after a number (« 4½ mois », « 4 1/2 Monate », « viereinhalb
# Monate », « four and a half months ») or after the unit (« quatre mois et
# demi », « 4 mois ½ », « quattro mesi e mezzo », « a month and a half »);
# a half alone (« anderthalb Jahre », « ein halbes Jahr », « un demi-mois »,
# « mezzo mese », « half a year »).
_HALF_AFTER_NUMBER = r"(?:\s*½|\s+1/2(?!\d)|\s*einhalb\b|\s+and\s+a\s+half\b)"
_HALF_AFTER_UNIT = (
    r"(?:\s+(?:et|e|und|and)\s+(?:demie?\b|mezz[oa]\b|½|1/2(?!\d)"
    r"|a\s+half\b)|\s*½|\s+1/2(?!\d))"
)
_HALF_ALONE = (
    r"\banderthalb\b|\b(?:ein(?:en|em|es|er|e)?\s+)?halbe[nmrs]?(?=\s)"
    r"|\b(?:une?\s+)?demi-"
    r"|\bmezz(?:[oa](?=\s)|['\N{RIGHT SINGLE QUOTATION MARK}])"
    r"|\bhalf\s+an?\b"
)
# A number word may run into « einhalb » (« viereinhalb »).
_WORD_THEN_HALF = r"(?:\b|(?=einhalb\b))"
# German number words declined: « während dreier Monate » (art. 209 al. 3
# CPC), « zweier Jahre », « innert einer Woche ».
_DECLINED_WORDS: dict[str, float] = {
    "einer": 1,
    "zweier": 2,
    "dreier": 3,
    "zweien": 2,
    "dreien": 3,
}
_ONES = frozenset(_ONE_WORDS) | {
    word for word, value in _DECLINED_WORDS.items() if value == 1
}
_DECLINED = "|".join(_DECLINED_WORDS)
_DURATION_NUMBER = (
    rf"(?:{NUMBER_PATTERN}|\b(?:{_word_alternation()}|{_DECLINED}"
    rf"|{'|'.join(_ONE_WORDS)}){_WORD_THEN_HALF}|{_HALF_ALONE})"
)
_DURATION_HIGH = (
    rf"(?:{NUMBER_PATTERN}|\b(?:{_word_alternation()}|{_DECLINED})"
    rf"{_WORD_THEN_HALF})"
)
_DURATION_RE = re.compile(
    rf"(?<![\d.,/])(?<!\d['\N{{RIGHT SINGLE QUOTATION MARK}}])"
    rf"(?P<n>{_DURATION_NUMBER})(?P<half>{_HALF_AFTER_NUMBER})?\s*"
    rf"(?:{_DAY_RANGE_WORDS}\s*(?P<hi>{_DURATION_HIGH})"
    rf"(?P<hi_half>{_HALF_AFTER_NUMBER})?\s*)?"
    r"(?:de\s+|di\s+)?"
    r"(?P<unit>jours?|(?:arbeits|werk)?tag(?:en?|es)?|giorni|giorno|days?"
    r"|semaines?|wochen?"
    r"|settiman[ae]|weeks?|mois|monatsl(?:o|oe)hne?n?|monatsgehalt(?:er|e)?"
    r"|monat(?:en?|s)?|mensilita|mesi|mese|months?|ans?|annees?"
    r"|jahr(?:en?|es)?|anni|anno|years?)\b"
    rf"(?P<unit_half>{_HALF_AFTER_UNIT})?"
)
_HALF_ALONE_RE = re.compile(_HALF_ALONE)
# A time limit named by its length in one word: « binnen Monatsfrist »,
# « innert Jahresfrist », « die Dreimonatsfrist », « die 3-Monatsfrist ».
_FRIST_RE = re.compile(
    r"(?:(?<![\d.,])(?P<digits>\d{1,3})\s?-\s?)?"
    r"\b(?P<word>ein|zwei|drei|vier|funf|sechs|sieben|acht|neun|zehn|elf"
    r"|zwolf|zwanzig|dreissig)?(?P<unit>wochen|monats|jahres)frist(?:en)?\b"
)
# A sum of money before a number is no duration: « CHF 5'600 Monatslohn ».
_CURRENCY_END_RE = re.compile(
    r"(?:\bchf|\bsfr\.?|\bfrs?\.|\bfrancs?|\bfranken|\bfranchi|\beur"
    r"|€|\beuros?)\s*$"
)
_GROUPED_RE = re.compile(r"\d['\N{RIGHT SINGLE QUOTATION MARK}\s]\d{3}")
# « auf das Ende eines Monats », « pour la fin d'un mois », « per la fine
# di un mese »: a point in time, not a duration of one month.
_POINT_IN_TIME_RE = re.compile(
    r"\b(?:ende|anfang|mitte|fin|debut|milieu|fine|inizio|meta|end"
    r"|beginning|middle)\s*(?:d['\N{RIGHT SINGLE QUOTATION MARK}]|de\s|di\s"
    r"|of\s)?\s*$"
)
# A monthly wage followed by its sum is the salary, not a duration: « einen
# Monatslohn von CHF 5'600 ».
_WAGE_UNIT_RE = re.compile(r"monatsl|monatsgehalt")
_WAGE_SUM_AFTER_RE = re.compile(
    r"\s*(?:von|de|di|of)?\s*:?\s*(?:chf|sfr\.?|frs?\.|fr\b|eur|€)?\s*\d"
)
_UNIT_FAMILIES = (
    ("day", ("jour", "tag", "giorn", "day")),
    ("week", ("semaine", "woche", "settiman", "week")),
    ("month", ("mois", "monat", "mensil", "mes", "month")),
    ("year", ("an", "annee", "jahr", "ann", "year")),
)


def _unit_family(unit: str) -> str:
    unit = re.sub(r"^(?:arbeits|werk)", "", unit)
    for family, prefixes in _UNIT_FAMILIES:
        if unit.startswith(prefixes):
            return family
    return "day"


def _folded_values(token: str) -> frozenset[float]:
    if token in _NUMBER_WORDS:
        return frozenset({float(_NUMBER_WORDS[token])})
    if token in _DECLINED_WORDS:
        return frozenset({float(_DECLINED_WORDS[token])})
    if token in _ONE_WORDS:
        return frozenset({1.0})
    return frozenset(number_values(token))


def _duration_values(token: str, half: bool) -> frozenset[float]:
    """The values of a duration's number, plus a half when ``half``."""
    if token == "anderthalb":
        return frozenset({1.5})
    if _HALF_ALONE_RE.match(f"{token} "):
        return frozenset({0.5})
    values = _folded_values(token)
    return frozenset(value + 0.5 for value in values) if half else values


_NUMBER_WORD_RE = re.compile(rf"\b(?:{_word_alternation()})\b")


def number_word_values(text: str) -> set[float]:
    """The numbers written in words in ``text``: « zwei Monatslöhne » -> 2."""
    return {
        float(_NUMBER_WORDS[word])
        for word in _NUMBER_WORD_RE.findall(fold(text or ""))
    }


def find_days(text: str) -> list[Figure]:
    """Find the numbers of days written in ``text`` (digits or words)."""
    folded = fold(text or "")
    figures: list[Figure] = []
    for match in _DAYS_RE.finditer(folded):
        ends = [_folded_values(match.group("lo"))]
        if match.group("hi"):
            ends.append(_folded_values(match.group("hi")))
        figures.append(
            Figure(
                text[match.start() : match.end()].strip(),
                tuple(ends),
                match.start(),
                match.end(),
            )
        )
    return figures


def day_values(text: str) -> set[float]:
    """Every number of days written in ``text``."""
    values: set[float] = set()
    for figure in find_days(text):
        for end in figure.values:
            values |= end
    return values


@dataclass(frozen=True, slots=True)
class Duration:
    """A duration written in a text: its unit (``day``, ``week``,
    ``month``, ``year``), the values of both ends (« deux à trois mois »:
    2 and 3) and where it is written."""

    unit: str
    values: frozenset[float]
    start: int
    end: int


def find_durations(text: str) -> list[Duration]:
    """The durations written in ``text``: « 4,5 mois », « zwei bis drei
    Monatslöhne », « einem Monat », « un mese ». A half counts (« quatre
    mois et demi », « 4½ mois », « viereinhalb Monate », « quattro mesi e
    mezzo », « four and a half months »: 4.5 months); written after the
    unit, it goes to the last end (« deux à trois mois et demi »: 2 and
    3.5).

    A sum of money is no duration (« CHF 5'600 Monatslohn »), nor is a
    number grouped in thousands of anything but days (« 5'600
    Monatslöhne »), nor a monthly wage followed by its sum (« einen
    Monatslohn von CHF 5'600 »), nor the end of a month (« auf das Ende
    eines Monats », « pour la fin d'un mois »).

    German declines its number words (« während dreier Monate », « innert
    einer Woche ») and names a time limit by its length (« binnen
    Monatsfrist »: one month, « Jahresfrist », « Dreimonatsfrist »).
    """
    folded = fold(text or "")
    found: list[Duration] = []
    for match in _DURATION_RE.finditer(folded):
        family = _unit_family(match.group("unit"))
        if _CURRENCY_END_RE.search(folded, 0, match.start()):
            continue
        if match.group("n") in _ONES and _POINT_IN_TIME_RE.search(
            folded, 0, match.start()
        ):
            continue
        if family != "day" and _GROUPED_RE.search(match.group("n")):
            continue
        if _WAGE_UNIT_RE.match(match.group("unit")) and (
            _WAGE_SUM_AFTER_RE.match(folded, match.end())
        ):
            continue
        after_unit = bool(match.group("unit_half"))
        high = match.group("hi")
        values = _duration_values(
            match.group("n"),
            bool(match.group("half")) or (after_unit and not high),
        )
        if high:
            values |= _duration_values(
                high, bool(match.group("hi_half")) or after_unit
            )
        found.append(Duration(family, values, match.start(), match.end()))
    for match in _FRIST_RE.finditer(folded):
        if any(d.start < match.end() and match.start() < d.end for d in found):
            continue
        count = match.group("digits") or match.group("word")
        found.append(
            Duration(
                _unit_family(match.group("unit")),
                _folded_values(count) if count else frozenset({1.0}),
                match.start(),
                match.end(),
            )
        )
    return sorted(found, key=lambda duration: duration.start)


def durations_by_unit(text: str) -> dict[str, set[float]]:
    """Durations written in ``text`` grouped by unit (day/week/month/year)."""
    found: dict[str, set[float]] = {}
    for duration in find_durations(text):
        found.setdefault(duration.unit, set()).update(duration.values)
    return found


# What joins months to the days or weeks that follow them (« 4 mois et 15
# jours », « vier Monate und zwei Wochen »).
_DURATION_JOIN_RE = re.compile(r"\s*(?:,|\bet\b|\bund\b|\be\b|\band\b)?\s*")


def _month_days(months: float) -> set[float]:
    """The whole numbers of days ``months`` months may be: 28 to 31 days a
    month, a half month counted the same way (4.5 months: 126 to 140)."""
    low, high = int(months * 28), int(months * 31 + 0.999)
    return {float(n) for n in range(low, high + 1)}


def durations_in_days(text: str) -> set[float]:
    """Durations stated in ``text`` (days, weeks, months) expressed in days.

    A month counts as any whole number of days from 28 to 31 times the
    number of months, a half month too, so ``4,5 mois`` and ``quatre mois
    et demi`` ground 126 to 140 days; months followed by days or weeks add
    them (« 4 mois et 15 jours »: 127 to 139 days).
    """
    days: set[float] = set()
    found = find_durations(text)
    for duration in found:
        family = duration.unit
        for value in duration.values:
            if family == "day":
                days.add(value)
            elif family == "week":
                days.add(round(value * 7, 2))
            elif family == "month":
                days |= _month_days(value)
    folded = fold(text or "")
    for months, rest in pairwise(found):
        if months.unit != "month" or rest.unit not in ("day", "week"):
            continue
        if not _DURATION_JOIN_RE.fullmatch(folded, months.end, rest.start):
            continue
        extra = {v * 7 if rest.unit == "week" else v for v in rest.values}
        days |= {
            round(n + more, 2)
            for value in months.values
            for n in _month_days(value)
            for more in extra
        }
    return days


def summarize_values(values: list[float]) -> tuple[float, float, float]:
    """Return ``(min, max, median)`` of a non-empty list."""
    return min(values), max(values), float(median(values))


def format_number(value: float) -> str:
    """Format a number the Swiss way: ``27'000``, ``4.5``."""
    if float(value).is_integer():
        return f"{int(value):,}".replace(",", "'")
    return f"{value:,.2f}".replace(",", "'").rstrip("0").rstrip(".")


# Excerpts ------------------------------------------------------------------


@lru_cache(maxsize=4096)
def _fold_char(ch: str) -> str:
    decomposed = unicodedata.normalize("NFD", ch)
    lowered = decomposed[:1].lower()
    return lowered[:1] if lowered else ch


def fold(text: str) -> str:
    """Lower-case and strip accents, one output character per input one."""
    return "".join(_fold_char(ch) for ch in text)


_TERM_STOPWORDS = frozenset(
    "dans pour avec sans sont être leur cette entre selon contre "
    "nach oder über unter einer eines werden wurde durch gegen "
    "della delle degli dello sono essere loro questa contro sulla "
    "with from that this have been under against".split()
)


def query_terms(queries: list[str]) -> list[str]:
    """Return the folded search terms of ``queries`` worth locating.

    Words of four letters or more and numbers of three digits or more
    (article numbers) are kept, stop words dropped, order preserved.
    """
    terms: list[str] = []
    for query in queries:
        for word in re.findall(r"[\wÀ-ÿ]+", fold(query)):
            keep = (len(word) >= 4 and not word.isdigit()) or (
                word.isdigit() and len(word) >= 3
            )
            if keep and word not in _TERM_STOPWORDS and word not in terms:
                terms.append(word)
    return terms


def _densest(positions: list[tuple[int, str]], half: int) -> int:
    """Return the position with the most distinct terms within ``half``."""
    counts: dict[str, int] = {}
    best_score, best_center = -1, positions[0][0]
    left = right = 0
    for center, _ in positions:
        while right < len(positions) and positions[right][0] <= center + half:
            term = positions[right][1]
            counts[term] = counts.get(term, 0) + 1
            right += 1
        while positions[left][0] < center - half:
            term = positions[left][1]
            counts[term] -= 1
            if not counts[term]:
                del counts[term]
            left += 1
        if len(counts) > best_score:
            best_score, best_center = len(counts), center
    return best_center


def window_spans(
    text: str, terms: list[str], *, window: int, budget: int
) -> list[tuple[int, int]]:
    """Find the passages of ``text`` where ``terms`` are densest.

    Parameters
    ----------
    text
        Full decision text.
    terms
        Folded terms from :func:`query_terms`.
    window
        Size of one excerpt in characters.
    budget
        Total characters to return, approximately (a window is never cut
        mid-word).

    Returns
    -------
    list[tuple[int, int]]
        Non-overlapping ``(start, end)`` spans in document order.
    """
    if not text or not terms or budget < 200:
        return []
    folded = fold(text)
    positions: list[tuple[int, str]] = []
    for term in terms:
        pattern = re.compile(r"(?<!\w)" + re.escape(term))
        for count, match in enumerate(pattern.finditer(folded)):
            if count >= 2000:
                break
            positions.append((match.start(), term))
    positions.sort()
    intervals: list[tuple[int, int]] = []
    used = 0
    while positions and used + 200 <= budget:
        center = _densest(positions, window // 2)
        size = min(window, budget - used)
        start = max(0, center - size // 2)
        end = min(len(text), start + size)
        start = text.rfind(" ", 0, start) + 1 if start else 0
        space = text.find(" ", end)
        end = len(text) if space < 0 else space
        intervals.append((start, end))
        intervals = _merge(intervals)
        used = sum(e - s for s, e in intervals)
        positions = [
            (pos, term)
            for pos, term in positions
            if not any(s <= pos < e for s, e in intervals)
        ]
    return intervals


def _merge(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged
