"""Parse Swiss statute references such as ``art. 429 al. 1 let. c CPP``.

The planner writes legal bases as free text in French, German, Italian or
English (``Art. 431 Abs. 2 StPO``, ``art. 429 cpv. 1 lett. c CPP``,
``art. 5 par. 5 CEDH``, ``Article 5(5) ECHR``, ``art. 41 ss CO``). This module
turns them into :class:`ArticleReference` values the statute port can look
up, and formats labels back for the memo. It is deliberately small and
dependency-free; unknown act abbreviations pass through unchanged so the
statute port can still try them.
"""

from __future__ import annotations

import re

from dataclasses import dataclass

from lr_contracts.research import StatuteArticle

__all__ = [
    "ArticleReference",
    "act_variants",
    "format_label",
    "parse_reference",
    "parse_references",
]


@dataclass(frozen=True, slots=True)
class ArticleReference:
    """A parsed reference to one statute article.

    Parameters
    ----------
    act
        Canonical act abbreviation (French form for the acts this module
        knows, e.g. ``CPP`` for ``StPO``), otherwise the abbreviation as
        written.
    article
        Article number, lower-cased, e.g. ``429``, ``5a``, ``12bis``.
    paragraph
        Paragraph (alinéa / Absatz / capoverso / §) number, or ``""``.
    letter
        Letter (let. / lit. / lett.), or ``""``.
    written_act
        The act abbreviation exactly as written in the reference.
    """

    act: str
    article: str
    paragraph: str = ""
    letter: str = ""
    written_act: str = ""


# Lower-cased abbreviation (dots removed) -> canonical abbreviation.
_ACT_ALIASES: dict[str, str] = {
    "cpp": "CPP",
    "stpo": "CPP",
    "cp": "CP",
    "stgb": "CP",
    "cc": "CC",
    "zgb": "CC",
    "co": "CO",
    "or": "CO",
    "cst": "Cst.",
    "bv": "Cst.",
    "cost": "Cst.",
    "ltf": "LTF",
    "bgg": "LTF",
    "cpc": "CPC",
    "zpo": "CPC",
    "cedh": "CEDH",
    "emrk": "CEDH",
    "cedu": "CEDH",
    "echr": "CEDH",
    "convention": "CEDH",
    "conv": "CEDH",
    "lp": "LP",
    "schkg": "LP",
    "lef": "LP",
    "lavi": "LAVI",
    "ohg": "LAVI",
    "lav": "LAVI",
    "lei": "LEI",
    "aig": "LEI",
    "lstri": "LEI",
    "pa": "PA",
    "vwvg": "PA",
    "lrcf": "LRCF",
    "lresp": "LRCF",
    "ldip": "LDIP",
    "iprg": "LDIP",
    "lasi": "LAsi",
    "asylg": "LAsi",
    "lpga": "LPGA",
    "atsg": "LPGA",
    "laa": "LAA",
    "uvg": "LAA",
    "lainf": "LAA",
    "lai": "LAI",
    "ivg": "LAI",
    "lavs": "LAVS",
    "ahvg": "LAVS",
    "lpp": "LPP",
    "bvg": "LPP",
    "laci": "LACI",
    "avig": "LACI",
    "ladi": "LACI",
    "ppmin": "PPMin",
    "jstpo": "PPMin",
    "dpmin": "DPMin",
    "jstg": "DPMin",
    "lstup": "LStup",
    "betmg": "LStup",
    "lcr": "LCR",
    "svg": "LCR",
    "lcd": "LCD",
    "uwg": "LCD",
    "lpd": "LPD",
    "dsg": "LPD",
}

# Full act names (lower-cased, connectors removed) -> canonical abbreviation.
_ACT_NAMES: dict[str, str] = {
    "code de procédure pénale": "CPP",
    "code de procédure pénale suisse": "CPP",
    "strafprozessordnung": "CPP",
    "codice di procedura penale": "CPP",
    "code pénal": "CP",
    "code pénal suisse": "CP",
    "strafgesetzbuch": "CP",
    "codice penale": "CP",
    "code civil": "CC",
    "zivilgesetzbuch": "CC",
    "codice civile": "CC",
    "code des obligations": "CO",
    "obligationenrecht": "CO",
    "codice delle obbligazioni": "CO",
    "constitution": "Cst.",
    "constitution fédérale": "Cst.",
    "bundesverfassung": "Cst.",
    "costituzione federale": "Cst.",
    "convention européenne des droits de l'homme": "CEDH",
    "european convention on human rights": "CEDH",
    "convention": "CEDH",
}

_PREFIXES = {
    "art",
    "arts",
    "artt",
    "article",
    "articles",
    "artikel",
    "articolo",
    "articoli",
}
_PARAGRAPH_MARKERS = {
    "al",
    "alinéa",
    "alinea",
    "abs",
    "absatz",
    "cpv",
    "capoverso",
    "par",
    "para",
    "paragraph",
    "paragraphe",
    "§",
    "ch",
    "chiffre",
    "ziff",
    "ziffer",
    "n",
    "nr",
    "no",
    "n°",
    "num",
}
_LETTER_MARKERS = {
    "let",
    "lettre",
    "lit",
    "litt",
    "litera",
    "lett",
    "lettera",
    "bst",
    "buchstabe",
}
_SEQUELS = {"s", "ss", "f", "ff", "seq", "sq", "sqq", "segg", "seg"}
# English "or" is left out: it is also the German abbreviation of the CO.
_CONNECTORS = {"et", "und", "e", "and", "sowie", "ou", "oder", "o"}
# Case-law series that look like "act + number" but are decisions.
_NOT_ACTS = {"atf", "bge", "dtf", "tf", "bger", "jdt", "sj", "rjn"}
_NAME_FILLERS = {
    "de",
    "la",
    "le",
    "du",
    "des",
    "der",
    "die",
    "das",
    "della",
    "del",
    "dello",
    "of",
    "the",
}

_SUFFIX = (
    r"(?:bis|ter|quater|quinquies|sexies|septies|octies|nonies|novies"
    r"|decies)"
)
_TOKEN_RE = re.compile(
    rf"\d+(?:\s?{_SUFFIX}(?![a-zà-ÿ])|[a-z](?![a-zà-ÿ]))?"
    r"|n°|§|[A-Za-zÀ-ÿ'][A-Za-zÀ-ÿ'\-]*\.?"
    r"|[(),;/\-\u2013]",
    re.IGNORECASE,
)
_ARTICLE_RE = re.compile(rf"^\d{{1,4}}(?:{_SUFFIX}|[a-z])?$")
_PARAGRAPH_RE = re.compile(rf"^\d{{1,3}}(?:{_SUFFIX}|[a-z])?$")
_LETTER_RE = re.compile(r"^[a-z](?:bis|ter)?$")
# A parenthesis holding words (a comment), not "(5)" or "(c)".
_COMMENT_RE = re.compile(r"\([^()]*[A-Za-zÀ-ÿ]{2,}[^()]*\)")


def _key(token: str) -> str:
    return token.lower().rstrip(".")


def _is_number(token: str) -> bool:
    return token[:1].isdigit()


def _canonical_act(words: list[str]) -> tuple[str, str] | None:
    """Return ``(canonical, written)`` for the act named by ``words``."""
    start = 0
    while start < len(words) and _key(words[start]) in _NAME_FILLERS:
        start += 1
    words = words[start:]
    if not words or _key(words[0]) in _NOT_ACTS:
        return None
    first = words[0]
    alias = _ACT_ALIASES.get(_key(first).replace("-", ""))
    if alias:
        return alias, first
    for length in range(len(words), 0, -1):
        candidate = " ".join(_key(w) for w in words[:length])
        if candidate in _ACT_NAMES:
            return _ACT_NAMES[candidate], " ".join(words[:length])
    # Unknown act: an abbreviation is short and starts with a capital.
    if len(first) <= 12 and first[:1].isupper():
        return first, first
    return None


def _normalise_number(token: str) -> str:
    return re.sub(r"\s+", "", token).lower()


def _parse_articles(
    tokens: list[str],
) -> tuple[list[tuple[str, str, str]], int]:
    """Parse the article list at the start of ``tokens``.

    Returns the ``(article, paragraph, letter)`` triples and the index of the
    first token after the list.
    """
    items: list[tuple[str, str, str]] = []
    article = paragraph = letter = ""
    index = 0
    expect_range_end = False

    def flush() -> None:
        nonlocal article, paragraph, letter
        if article:
            items.append((article, paragraph, letter))
        article = paragraph = letter = ""

    while index < len(tokens):
        token = tokens[index]
        key = _key(token)
        nxt = tokens[index + 1] if index + 1 < len(tokens) else ""
        if _is_number(token):
            number = _normalise_number(token)
            if expect_range_end and items and _ARTICLE_RE.match(number):
                start = items[-1][0]
                if start.isdigit() and number.isdigit():
                    first, last = int(start), int(number)
                    if 0 < last - first <= 5:
                        items.extend(
                            (str(n), "", "")
                            for n in range(first + 1, last + 1)
                        )
                    expect_range_end = False
                    index += 1
                    continue
            expect_range_end = False
            if not _ARTICLE_RE.match(number):
                break
            flush()
            article = number
        elif key in _PARAGRAPH_MARKERS and article and _is_number(nxt):
            if _PARAGRAPH_RE.match(_normalise_number(nxt)):
                paragraph = _normalise_number(nxt)
            index += 1
        elif key in _LETTER_MARKERS and article and nxt:
            if _LETTER_RE.match(nxt.lower().rstrip(".")):
                letter = nxt.lower().rstrip(".")
                index += 1
        elif token == "(" and article and index + 2 < len(tokens):
            inner, closing = tokens[index + 1], tokens[index + 2]
            if closing != ")":
                break
            if _is_number(inner) and not paragraph:
                paragraph = _normalise_number(inner)
            elif _LETTER_RE.match(inner.lower()):
                letter = inner.lower()
            index += 2
        elif key in _SEQUELS or (key == "et" and _key(nxt) == "seq"):
            if key == "et":
                index += 1
        elif key in _CONNECTORS or token in {",", ";", "/"}:
            flush()
        elif token in {"-", "\u2013"} and article:
            flush()
            expect_range_end = True
        elif key in _PREFIXES:
            pass
        else:
            break
        index += 1
    flush()
    return items, index


def parse_references(text: str) -> list[ArticleReference]:
    """Parse every article named in one reference string.

    Parameters
    ----------
    text
        A reference such as ``"art. 429 al. 1 let. c CPP"``,
        ``"Art. 429 und 431 StPO"`` or ``"Article 5(5) ECHR"``.

    Returns
    -------
    list[ArticleReference]
        One entry per article (empty when no act or article is found).
    """
    cleaned = _COMMENT_RE.sub(" ", (text or "").replace("\u00a0", " "))
    tokens = _TOKEN_RE.findall(cleaned)
    if not tokens:
        return []

    # Act-first notation: "CPP 429 al. 1".
    if (
        len(tokens) > 1
        and not _is_number(tokens[0])
        and _key(tokens[0]) not in _PREFIXES
        and _is_number(tokens[1])
    ):
        act = _canonical_act([tokens[0]])
        items, _ = _parse_articles(tokens[1:])
        if act is None or not items:
            return []
        return [
            ArticleReference(act[0], art, par, let, act[1])
            for art, par, let in items
        ]

    start = 0
    while start < len(tokens) and _key(tokens[start]) in _PREFIXES:
        start += 1
    items, end = _parse_articles(tokens[start:])
    if not items:
        return []
    words: list[str] = []
    for token in tokens[start + end :]:
        if not token[:1].isalpha():
            break
        words.append(token)
        if len(words) >= 6:
            break
    act = _canonical_act(words)
    if act is None:
        return []
    return [
        ArticleReference(act[0], art, par, let, act[1])
        for art, par, let in items
    ]


def parse_reference(text: str) -> ArticleReference | None:
    """Parse the first article named in ``text``.

    Parameters
    ----------
    text
        A reference such as ``"art. 429 al. 1 let. c CPP"``.

    Returns
    -------
    ArticleReference | None
        The parsed reference, or ``None`` when ``text`` names no article of
        an identifiable act.
    """
    references = parse_references(text)
    return references[0] if references else None


def act_variants(reference: ArticleReference) -> list[str]:
    """Return the act spellings to try against the statute port, best first."""
    variants: list[str] = []
    for value in (
        reference.act,
        reference.written_act,
        reference.act.rstrip("."),
        reference.written_act.rstrip("."),
    ):
        if value and value not in variants:
            variants.append(value)
    return variants


_PARAGRAPH_LABELS = {"fr": "al.", "de": "Abs.", "it": "cpv.", "en": "para."}
_TREATY_PARAGRAPH_LABELS = {
    "fr": "par.",
    "de": "Ziff.",
    "it": "par.",
    "en": "para.",
}
_LETTER_LABELS = {"fr": "let.", "de": "lit.", "it": "lett.", "en": "let."}


def format_label(
    article: StatuteArticle, paragraph: str = "", letter: str = ""
) -> str:
    """Format a citation label in the article's language.

    Parameters
    ----------
    article
        The statute article as returned by the statute port.
    paragraph, letter
        Optional subdivision.

    Returns
    -------
    str
        For example ``"Art. 429 al. 1 let. c CPP"``,
        ``"Art. 431 Abs. 2 StPO"`` or ``"Art. 5 par. 5 CEDH"``.
    """
    lang = article.lang if article.lang in _PARAGRAPH_LABELS else "fr"
    treaty = article.sr.startswith("0.")
    labels = _TREATY_PARAGRAPH_LABELS if treaty else _PARAGRAPH_LABELS
    parts = [f"Art. {article.article}"]
    if paragraph:
        parts.append(f"{labels[lang]} {paragraph}")
    if letter:
        parts.append(f"{_LETTER_LABELS[lang]} {letter}")
    if article.act_abbr:
        parts.append(article.act_abbr)
    return " ".join(parts)
