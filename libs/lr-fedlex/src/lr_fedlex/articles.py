"""Article designations: canonical form, sort key and range expansion.

Swiss federal acts number their articles ``429``, ``5a``, ``269bis`` or
``64abis`` (an inserted article between two others). The canonical form used
in the index, in document ids and by :func:`lr_fedlex.parse_reference` is the
number followed by its lower-case suffix without spaces (``269bis``).

The Civil Code's final title (*Titre final*, *Schlusstitel*, *Titolo finale*)
numbers its articles from 1 again; those articles are designated
``"<n> Tit. fin."`` in every language (``1 Tit. fin.``) so they do not collide
with the articles of the code itself. So are the articles of a treaty's annex
(``"5 annexe I"``: art. 5 of annex I of the agreement on the free movement of
persons).
"""

from __future__ import annotations

import re

__all__ = [
    "ANNEX_WORDS",
    "FINAL_TITLE",
    "LATIN_SUFFIXES",
    "article_sort_key",
    "expand_article_range",
    "normalize_article",
    "split_annex",
]

#: Latin ordinals used for inserted articles, in order.
LATIN_SUFFIXES: tuple[str, ...] = (
    "bis",
    "ter",
    "quater",
    "quinquies",
    "sexies",
    "septies",
    "octies",
    "novies",
    "decies",
    "undecies",
    "duodecies",
    "terdecies",
    "quaterdecies",
    "quindecies",
    "sexdecies",
    "septdecies",
)
_LATIN_ALIASES = {"nonies": "novies"}
_LATIN_PATTERN = "|".join(
    sorted((*LATIN_SUFFIXES, *_LATIN_ALIASES), key=len, reverse=True)
)

FINAL_TITLE = "Tit. fin."

#: What an annex is called; the French word is the canonical one.
ANNEX_WORDS: dict[str, str] = {
    "fr": "annexe",
    "de": "Anhang",
    "it": "allegato",
}
#: « de l'annexe I », « Anhang I », « dell'allegato I »: the annexes that
#: number their own articles bear a Roman numeral.
ANNEX_PATTERN = (
    r"(?:(?:de\s+|à\s+|dell|all)?l?['\N{RIGHT SINGLE QUOTATION MARK}]\s*"
    r"|(?:von|zum|des|zu)\s+)?"
    r"(?:annexe|anhangs?|allegato)\s+(?P<annex>[IVX]{1,5})\b"
)

_PREFIX_RE = re.compile(
    r"^\s*(?:art(?:icles?|icoli|icolo|ikel|t)?\b\.?)\s*", re.IGNORECASE
)
_FINAL_TITLE_RE = re.compile(
    r"\s*(?:tit(?:re)?\.?\s*fin(?:al)?\.?|titolo\s+finale|"
    r"schlt(?:it)?\.?|schlusstitel)\s*$",
    re.IGNORECASE,
)
_ANNEX_RE = re.compile(rf"\s+{ANNEX_PATTERN}\s*$", re.IGNORECASE)
_DESIGNATION_RE = re.compile(
    rf"(?P<number>\d{{1,4}})\s*(?P<letter>[a-z]?)\s*"
    rf"(?P<latin>{_LATIN_PATTERN})?",
    re.IGNORECASE,
)
_MAX_RANGE = 400


def _canonical_latin(value: str | None) -> str:
    if not value:
        return ""
    lowered = value.lower()
    return _LATIN_ALIASES.get(lowered, lowered)


def normalize_article(value: object) -> str | None:
    """Canonical article designation, or ``None`` if there is none.

    ``"Art. 429"`` -> ``"429"``, ``"335 bis"`` -> ``"335bis"``,
    ``"64A bis"`` -> ``"64abis"``, ``"1 SchlT"`` -> ``"1 Tit. fin."``,
    ``"5 Anhang I"`` -> ``"5 annexe I"``.
    """
    if value is None:
        return None
    text = str(value).replace("\u00a0", " ").strip()
    if not text:
        return None
    text = _PREFIX_RE.sub("", text)
    annex = _ANNEX_RE.search(text)
    if annex is not None:
        text = text[: annex.start()]
    final_title = False
    stripped = _FINAL_TITLE_RE.sub("", text)
    if stripped != text:
        final_title = True
        text = stripped
    match = _DESIGNATION_RE.fullmatch(text.strip())
    if not match:
        return None
    designation = (
        str(int(match.group("number")))
        + match.group("letter").lower()
        + _canonical_latin(match.group("latin"))
    )
    if final_title:
        return f"{designation} {FINAL_TITLE}"
    if annex is not None:
        return f"{designation} {annex_suffix(annex.group('annex'))}"
    return designation


def annex_suffix(numeral: str) -> str:
    """What the designations of an annex's articles end with:
    ``annexe I``."""
    return f"{ANNEX_WORDS['fr']} {numeral.upper()}"


def split_annex(article: str) -> tuple[str, str]:
    """A canonical designation's number and its annex: ``("5", "I")`` for
    ``5 annexe I``, ``("5", "")`` for ``5``."""
    number, found, numeral = article.partition(f" {ANNEX_WORDS['fr']} ")
    return (number, numeral) if found else (article, "")


def article_sort_key(article: str) -> int:
    """Numeric part of an article designation (``"5a"`` -> ``5``)."""
    match = re.match(r"\s*(\d+)", article or "")
    return int(match.group(1)) if match else 0


def _split(designation: str) -> tuple[int, str, str] | None:
    match = _DESIGNATION_RE.fullmatch(designation)
    if not match:
        return None
    return (
        int(match.group("number")),
        match.group("letter").lower(),
        _canonical_latin(match.group("latin")),
    )


def _suffix_rank(letter: str, latin: str) -> tuple[int, int]:
    letter_rank = ord(letter) - ord("a") + 1 if letter else 0
    latin_rank = LATIN_SUFFIXES.index(latin) + 1 if latin else 0
    return letter_rank, latin_rank


def expand_article_range(start: str, end: str) -> list[str]:
    """Articles from ``start`` to ``end`` inclusive, when that is knowable.

    ``("105", "107")`` -> ``["105", "106", "107"]``;
    ``("274", "274g")`` -> ``["274", "274a", ..., "274g"]``;
    ``("48bis", "48sexies")`` -> ``["48bis", "48ter", ..., "48sexies"]``.
    When the intermediate articles cannot be derived (different numbers with
    suffixes, a reversed range, an oversized range), only the two endpoints
    are returned.
    """
    first = _split(start)
    last = _split(end)
    if first is None or last is None:
        return [value for value in (start, end) if value]
    number_a, letter_a, latin_a = first
    number_b, letter_b, latin_b = last
    endpoints = [start, end] if start != end else [start]
    if number_a == number_b:
        if latin_a and latin_b and letter_a == letter_b:
            lo = LATIN_SUFFIXES.index(latin_a)
            hi = LATIN_SUFFIXES.index(latin_b)
            if lo <= hi:
                return [
                    f"{number_a}{letter_a}{suffix}"
                    for suffix in LATIN_SUFFIXES[lo : hi + 1]
                ]
        if not latin_a and not latin_b:
            lo_rank = _suffix_rank(letter_a, "")[0]
            hi_rank = _suffix_rank(letter_b, "")[0]
            if lo_rank <= hi_rank:
                return [
                    f"{number_a}{chr(ord('a') + rank - 1) if rank else ''}"
                    for rank in range(lo_rank, hi_rank + 1)
                ]
        if not letter_a and not letter_b and not latin_a and latin_b:
            hi = LATIN_SUFFIXES.index(latin_b)
            return [str(number_a)] + [
                f"{number_a}{suffix}" for suffix in LATIN_SUFFIXES[: hi + 1]
            ]
        return endpoints
    plain = not (letter_a or latin_a or letter_b or latin_b)
    if plain and number_a < number_b and number_b - number_a < _MAX_RANGE:
        return [str(number) for number in range(number_a, number_b + 1)]
    return endpoints
