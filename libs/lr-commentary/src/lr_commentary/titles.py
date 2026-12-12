"""What a commentary's title says it comments.

Titles name the provision and the act in the language of the version:
``Art. 14 DBG`` / ``Art. 14 LIFD`` / ``Art. 14 FDTA``, a part of an article
(``Art. 96 Abs. 1 BV``, ``Art. 5 lit. f und g DSG``), several articles
(``Art. 54/55 ZGB``, ``Art. 85 und 86 ZGB``, ``Art. 106-109 SchKG``),
preliminary remarks on a group of articles (``Vorb. zu Art. 32 — 37 LugÜ``,
``Rem. sur art. 13-14a LHID``, ``Oss. sugli art. 376-378 CPP``), an
introduction to an act (``Einleitung KGTG``) or something else
(``Übergangsbestimmungen zur Aktienrechtsrevision vom 19. Juni 2020``).
A treaty's title may end with its name in brackets
(``Art. 1 CCC (Convention on Cybercrime)``).
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from typing import Literal

from lr_fedlex import expand_article_range, normalize_article

TitleKind = Literal["article", "preliminary", "introduction", "other"]

_PARENTHESIS_RE = re.compile(r"\s*\((?:[^()]|\([^()]*\))*\)\s*$")
_PRELIMINARY_RE = re.compile(
    r"^(?:Vorb(?:em(?:erkungen?)?)?\.?\s+zu|Rem(?:arques?)?\.?\s+"
    r"(?:pr[ée]liminaires?\s+)?(?:sur|to|on|aux)|Oss(?:ervazioni)?\.?\s+"
    r"(?:preliminari\s+)?(?:sugli|sull[ae]?|agli|all[ae]?)|Prel(?:iminary)?\.?"
    r"\s+rem(?:arks?)?\.?\s+(?:on|to))\s+",
    re.IGNORECASE,
)
_INTRODUCTION_RE = re.compile(
    r"^(?:Einleitung|Introduction|Introduzione)\b", re.IGNORECASE
)
_ARTICLE_RE = re.compile(r"\bArt(?:t|s)?\.?\s+(?=\d)", re.IGNORECASE)
_DESIGNATION = r"\d+[a-z]*"
_FIRST_RE = re.compile(rf"\s*({_DESIGNATION})")
_NEXT_RE = re.compile(
    "\\s*(?:(?P<range>[-\N{EN DASH}\N{EM DASH}])|/|,|\\s(?:und|et|e|and)\\s)"
    rf"\s*(?:art\.?\s*)?(?P<designation>{_DESIGNATION})(?![.\d])",
    re.IGNORECASE,
)
_SUBDIVISION_RE = re.compile(
    r"^\s*(?:Abs|al|cpv|para|par|lit|let|lett|Ziff|ch|n|cifra)\.?\s",
    re.IGNORECASE,
)
_NUMBER_TOKEN_RE = re.compile(r"\d+[a-z]*")
_LETTERS_RE = re.compile(
    r"\b(?:lett|lit|let)\.?\s+((?:[a-z]\b(?:\s*(?:,|\bund\b|\bet\b|\be\b"
    r"|\bed\b|\band\b|\bo\b|\boder\b|\bou\b)\s*)?)+)",
    re.IGNORECASE,
)
_CONNECTORS = frozenset({"und", "et", "e", "ed", "and", "o", "oder", "ou"})


@dataclass(frozen=True, slots=True)
class TitleParts:
    """A commentary title, read.

    Attributes
    ----------
    kind
        ``article`` (one or more articles, or a part of one),
        ``preliminary`` (remarks before a group of articles),
        ``introduction`` (to the whole act) or ``other``.
    articles
        The articles commented, canonical (``14a``, ``179quater``); ranges
        expanded when the articles between are knowable.
    subdivision
        The part of the article commented, as written (``Abs. 1``,
        ``al. 2 let. a``), empty for the whole article.
    act_abbr
        The act's abbreviation as the title writes it (``DBG``, ``Cst.``),
        empty for ``other``.
    """

    kind: TitleKind
    articles: tuple[str, ...]
    subdivision: str
    act_abbr: str

    @property
    def subdivision_key(self) -> str:
        """The subdivision's numbers and letters, the same in every
        language (``Abs. 2 lit. a`` and ``al. 2 let. a`` give ``2 a``)."""
        text = self.subdivision.lower()
        tokens = _NUMBER_TOKEN_RE.findall(text)
        for match in _LETTERS_RE.finditer(text):
            words = re.findall(r"[a-z]+", match.group(1))
            # « lit. e »: a letter; « lit. f und g »: two, « und » joins.
            letters = [w for w in words if len(w) == 1]
            if len(letters) > 1:
                letters = [w for w in letters if w not in _CONNECTORS] or [
                    letters[0]
                ]
            tokens += letters
        return " ".join(tokens)


def _designations(text: str) -> tuple[list[str], str]:
    """The articles at the start of ``text`` and what follows them."""
    first = _FIRST_RE.match(text)
    if first is None:
        return [], text
    found = [first.group(1)]
    ranges: list[tuple[str, str]] = []
    position = first.end()
    while True:
        following = _NEXT_RE.match(text, position)
        if following is None:
            break
        designation = following.group("designation")
        if following.group("range"):
            ranges.append((found[-1], designation))
        found.append(designation)
        position = following.end()
    articles: list[str] = []
    for value in found:
        canonical = normalize_article(value)
        if not canonical:
            continue
        span = next((pair for pair in ranges if pair[1] == value), None)
        low = normalize_article(span[0]) if span else None
        expanded = expand_article_range(low, canonical) if low else [canonical]
        for article in expanded:
            if article not in articles:
                articles.append(article)
    return articles, text[position:]


def parse_title(title: str) -> TitleParts:
    """Read what a commentary title comments.

    Parameters
    ----------
    title
        The ``title`` of a commentary as the API gives it.

    Returns
    -------
    TitleParts
        Its kind, articles, subdivision and act abbreviation.

    Examples
    --------
    >>> parse_title("Art. 96 Abs. 2 lit. a BV")
    TitleParts(kind='article', articles=('96',), subdivision='Abs. 2 lit. a', act_abbr='BV')
    """
    text = re.sub(r"\s+", " ", (title or "").replace("\xa0", " ")).strip()
    text = _PARENTHESIS_RE.sub("", text)
    if _INTRODUCTION_RE.match(text):
        abbreviation = text.split(" ")[-1] if " " in text else ""
        return TitleParts("introduction", (), "", abbreviation)
    preliminary = _PRELIMINARY_RE.match(text)
    body = text[preliminary.end() :] if preliminary else text
    if not preliminary and not _ARTICLE_RE.match(body):
        return TitleParts("other", (), "", "")
    if " " not in body:
        return TitleParts("other", (), "", "")
    head, abbreviation = body.rsplit(" ", 1)
    articles: list[str] = []
    subdivision = ""
    starts = list(_ARTICLE_RE.finditer(head))
    if preliminary and not starts:
        starts_text = [head]
    else:
        starts_text = [
            head[match.end() : following.start() if following else None]
            for match, following in zip(starts, [*starts[1:], None])
        ]
    for part in starts_text:
        found, rest = _designations(part)
        for article in found:
            if article not in articles:
                articles.append(article)
        if not subdivision and _SUBDIVISION_RE.match(rest):
            subdivision = rest.strip()
    if not articles:
        return TitleParts("other", (), "", "")
    return TitleParts(
        "preliminary" if preliminary else "article",
        tuple(articles),
        subdivision,
        abbreviation,
    )
