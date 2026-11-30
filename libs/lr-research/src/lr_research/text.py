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
from dataclasses import dataclass
from functools import lru_cache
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


@lru_cache(maxsize=32)
def _normalized_source(text: str) -> tuple[str, array[int], str]:
    """Cached :func:`normalize_with_map` for long source texts."""
    normalized, index, base = normalize_with_map(text)
    return normalized, array("I", index), base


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
    """

    score: float
    text: str


_ELLIPSIS_RE = re.compile(
    r"\s*(?:\[\s*(?:…|\.\.\.)\s*\]|\(\s*(?:…|\.\.\.)\s*\)|…|\.\.\.)\s*"
)
_EDGE_QUOTES = "\"'«»“”„\u2039\u203a\u2018\u2019 \n\t"
_MIN_FUZZY_CHARS = 20


def _locate(
    segment: str, text: str, start: int
) -> tuple[float, int, int] | None:
    """Find normalized ``segment`` in normalized ``text``."""
    position = text.find(segment, start)
    if position < 0:
        position = text.find(segment)
    if position >= 0:
        return 100.0, position, position + len(segment)
    words = segment.split(" ")
    if len(segment) < _MIN_FUZZY_CHARS or len(words) < 4:
        return None
    candidates: set[int] = set()
    for first in range(0, len(words) - 3, 2):
        shingle = " ".join(words[first : first + 4])
        offset = len(" ".join(words[:first])) + (1 if first else 0)
        found = text.find(shingle)
        hits = 0
        while found >= 0 and hits < 5:
            candidates.add(max(0, found - offset))
            found = text.find(shingle, found + 1)
            hits += 1
        if len(candidates) > 40:
            break
    best: tuple[float, int, int] | None = None
    for candidate in sorted(candidates):
        low = max(0, candidate - 40)
        high = min(len(text), candidate + len(segment) + 40)
        alignment = fuzz.partial_ratio_alignment(segment, text[low:high])
        if alignment is None:
            continue
        if best is None or alignment.score > best[0]:
            best = (
                alignment.score,
                low + alignment.dest_start,
                low + alignment.dest_end,
            )
    return best


def _expand_to_words(text: str, start: int, end: int) -> tuple[int, int]:
    while start > 0 and text[start - 1] != " ":
        start -= 1
    while end < len(text) and text[end] != " ":
        end += 1
    return start, end


def _tidy(span: str) -> str:
    """Undo line-end hyphenation and layout line breaks in a source span."""
    span = re.sub(r"(\w)[-\u00ad][ \t]*\n\s*(?=[a-zà-ÿ])", r"\1", span)
    return re.sub(r"\s+", " ", span).strip()


def match_quote(quote: str, source: str) -> QuoteMatch:
    """Locate a (possibly elided) quotation in a source text.

    Parameters
    ----------
    quote
        The quotation as the model wrote it; omissions may be marked with
        ``[…]``, ``(...)``, ``…`` or ``...``.
    source
        The full text the quotation should come from.

    Returns
    -------
    QuoteMatch
        Score of the worst segment and the matching source characters.
    """
    norm_source, index, base = _normalized_source(source or "")
    segments = [
        normalize(part.strip(_EDGE_QUOTES))
        for part in _ELLIPSIS_RE.split((quote or "").strip(_EDGE_QUOTES))
    ]
    segments = [segment for segment in segments if len(segment) >= 3]
    if not segments or not norm_source:
        return QuoteMatch(0.0, "")
    scores: list[float] = []
    pieces: list[str] = []
    position = 0
    for segment in segments:
        found = _locate(segment, norm_source, position)
        if found is None:
            return QuoteMatch(0.0, "")
        score, start, end = found
        if score < 100.0:
            start, end = _expand_to_words(norm_source, start, end)
        scores.append(score)
        pieces.append(_tidy(base[index[start] : index[end - 1] + 1]))
        position = end
    return QuoteMatch(min(scores), " […] ".join(pieces))


def contains_passage(
    passage: str, sources: list[str], threshold: float
) -> bool:
    """Return whether ``passage`` is found in any of ``sources``."""
    return any(
        match_quote(passage, source).score >= threshold for source in sources
    )


# Sentences -----------------------------------------------------------------

_ABBREVIATIONS = frozenset(
    "art arts artt al let lit lett litt ch consid cons cf p pp ex abs erw "
    "bst ziff par para n no nr s ss f ff vgl z bzw etc fr sfr cst cpv op "
    "cit éd vol réf resp c seq dr me mme m mm st rz rn not prof ca env "
    "resp spéc spec sog ggf lett cfr cpv ecc pag".split()
)
_BOUNDARY_RE = re.compile(
    r"[.!?…]+[»\"”)]*(?:\s*\[[^\]\n]{1,40}\])*\s+(?=[A-ZÀ-Ý«\"“(])"
)
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+•]|\d{1,2}[.)])\s+")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s*")


def split_sentences(text: str) -> list[str]:
    """Split Markdown text into sentences.

    Lines and list items are split first; inside a line, a period followed
    by an upper-case letter ends a sentence unless it closes a legal
    abbreviation (``art.``, ``al.``, ``consid.``, ``E.``). Citation markers
    after the period stay with the sentence they close.

    Parameters
    ----------
    text
        Markdown text.

    Returns
    -------
    list[str]
        The sentences, stripped.
    """
    sentences: list[str] = []
    for raw_line in (text or "").splitlines():
        line = _HEADING_RE.sub("", _LIST_MARKER_RE.sub("", raw_line)).strip()
        if not line:
            continue
        start = 0
        for match in _BOUNDARY_RE.finditer(line):
            before = line[start : match.start()].rsplit(None, 1)
            last = before[-1] if before else ""
            word = last.strip('([«"*_').lower()
            if word in _ABBREVIATIONS or (len(word) == 1 and word.isalpha()):
                continue
            sentences.append(line[start : match.end()].strip())
            start = match.end()
        tail = line[start:].strip()
        if tail:
            sentences.append(tail)
    return sentences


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
_WORD_RE = re.compile(r"[a-z]+")


def extract_number_words(text: str) -> set[float]:
    """Return the values of numbers written in words (``dix jours``)."""
    return {
        _NUMBER_WORDS[word]
        for word in _WORD_RE.findall(fold(text or ""))
        if word in _NUMBER_WORDS
    }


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
