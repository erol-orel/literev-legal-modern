"""Parse Swiss statute citations in French, German and Italian.

Recognised forms, with the act resolved to its SR number through the
catalogue (abbreviations are case- and dot-insensitive)::

    art. 429 al. 1 let. c CPP        Art. 429 Abs. 1 lit. c StPO
    art. 429 cpv. 1 lett. c CPP      Art. 429 Abs. 1 Bst. c StPO
    art. 5 par. 5 CEDH               Art. 5 Ziff. 5 EMRK
    art. 5 § 1 let. c CEDH           art. 6 n. 1 CEDU
    art. 41 ss CO                    Art. 41 ff. OR
    art. 429-431 CPP                 Art. 429 bis 431 StPO
    art. 429 et 430 CPP              artt. 429 e 430 CPP
    art. 29 al. 2 Cst. et 6 par. 1 CEDH
    art. 8 Cst.                      Art. 1 SchlT ZGB / art. 1 Tit. fin. CC
    art. 7 ch. 2 CP                  art. 29 al. 2, 1re phrase, Cst.

Paragraphs are ``al.`` / ``Abs.`` / ``cpv.`` / ``par.`` / ``§``, letters
``let.`` / ``lit.`` / ``Bst.`` / ``lett.`` and numbers ``ch.`` / ``Ziff.`` /
``n.`` / ``cifra``. In treaties (SR ``0.*``) the numbered paragraphs are
cited with ``ch.`` / ``Ziff.`` / ``n.``, so those are read as paragraphs.

An article listed before the act it belongs to takes that act
(``art. 429 et 430 CPP``). Unknown acts are kept as written with
``sr=None`` when they look like an abbreviation (``art. 20 LPAC``); an
article without any act has ``act=None``. Malformed input never raises.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, replace

from .articles import FINAL_TITLE, LATIN_SUFFIXES
from .catalogue import CATALOGUE, LANGUAGES, find_act, normalize_act_key

__all__ = [
    "StatuteReference",
    "extract_references",
    "format_reference",
    "parse_reference",
]

_LATIN = "|".join(sorted((*LATIN_SUFFIXES, "nonies"), key=len, reverse=True))
_FLAGS = re.IGNORECASE | re.UNICODE

# Article number: digits, then an attached letter and/or Latin ordinal
# (55a, 269bis, 64abis), or a spaced Latin ordinal that does not start a
# range (``335 bis CP``, but not ``429 bis 431``).
_ARTNUM = (
    rf"\d{{1,4}}(?!\d)"
    rf"(?:[a-z](?:{_LATIN})?(?![a-zà-ÿ])|(?:{_LATIN})(?![a-zà-ÿ]))?"
    rf"(?:[ \t](?:{_LATIN})(?![a-zà-ÿ])(?![ \t]*\d))?"
)
_ARTICLE_KEYWORD_RE = re.compile(
    r"(?<![\wÀ-ÿ])(?:art(?:icles?|icoli|icolo|ikel|ikeln|t)?)\.?\s*(?=\d)",
    _FLAGS,
)
_NUMBER_RE = re.compile(_ARTNUM, _FLAGS)
_RANGE_RE = re.compile(
    rf"(?:\s*(?:-|\u2013|\u2014)\s*|\s+(?:à|a|bis)\s+)(?:art\.?\s*)?(?={_ARTNUM})",
    _FLAGS,
)
_FOLLOWING_RE = re.compile(
    r"\s*(?:et\s+suiv(?:ants)?\.?|ss\.?|s\.|sv\.|suiv\.|ff\.?|f\.|"
    r"segg\.?|seg\.?|sgg\.?)(?![\wÀ-ÿ])",
    _FLAGS,
)
_FINAL_TITLE_RE = re.compile(
    r"\s*,?\s*(?:tit(?:re)?\.?\s*fin(?:al)?\.?|titolo\s+finale|"
    r"schlt(?:it)?\.?)(?![\wÀ-ÿ])",
    _FLAGS,
)
_PROVISIONS_RE = re.compile(
    r"\s*,?\s*(?P<kind>disp(?:\.|ositions?)\s*(?:trans(?:\.|itoires?)|"
    r"fin(?:\.|ales?))|übest\.?|schlb(?:est)?\.?|disp\.\s*trans\.|"
    r"disp\.\s*fin\.)(?![\wÀ-ÿ])",
    _FLAGS,
)
# Markers are followed by a dot or a space ("al. 1", "Abs 1"), so that
# "Buchstaben c" is not read as letter "n" of "Buchstabe".
_MARKER_WORDS = {
    "paragraph": (
        "al",
        "alin",
        "alinéa",
        "alinéas",
        "abs",
        "absatz",
        "absätze",
        "cpv",
        "capoverso",
        "capoversi",
        "par",
        "para",
        "paragraphe",
        "paragraphes",
        "paragrafo",
        "paragrafi",
    ),
    "letter": (
        "let",
        "lett",
        "lettre",
        "lettres",
        "lettera",
        "lettere",
        "lit",
        "bst",
        "buchstabe",
        "buchstaben",
    ),
    "number": (
        "ch",
        "chiffre",
        "chiffres",
        "ziff",
        "ziffer",
        "ziffern",
        "n",
        "no",
        "nr",
        "num",
        "numero",
        "numeri",
        "cifra",
        "cifre",
        "cif",
    ),
}
_MARKER_SYMBOLS = {"paragraph": "§\\s*", "letter": "", "number": "n°\\s*"}
_SUB_MARKERS = {
    kind: "(?:"
    + "|".join(sorted(words, key=len, reverse=True))
    + r")(?:\.\s*|\s+)"
    + (f"|{_MARKER_SYMBOLS[kind]}" if _MARKER_SYMBOLS[kind] else "")
    for kind, words in _MARKER_WORDS.items()
}
_VALUE = {
    "paragraph": rf"\d{{1,3}}(?:\s?(?:{_LATIN})(?![a-z])(?!\s*\d))?",
    "letter": rf"[a-z](?:{_LATIN})?(?![a-zà-ÿ])\)?",
    "number": rf"\d{{1,3}}[a-z]?(?:{_LATIN})?(?![a-zà-ÿ])",
}
_SUB_RES = {
    kind: re.compile(
        rf"\s*,?\s*(?<![\wÀ-ÿ])(?:{marker})(?P<value>{_VALUE[kind]})",
        _FLAGS,
    )
    for kind, marker in _SUB_MARKERS.items()
}
_ANY_SUB_RE = re.compile(
    rf"\s*,?\s*(?:{'|'.join(_SUB_MARKERS.values())})\w", _FLAGS
)
_VALUE_CONTINUATION_RE = {
    kind: re.compile(
        rf"(?:\s*(?:,|-|\u2013)\s*|\s+(?:et|und|e|ou|oder|o|à|bis)\s+)"
        rf"(?P<value>{value})",
        _FLAGS,
    )
    for kind, value in _VALUE.items()
}
_SENTENCE_RE = re.compile(
    r"\s*,?\s*(?:\d{1,2}\s*(?:re|ère|er|e|ème|è)?\s*phrase|phr\.\s*\d{1,2}|"
    r"satz\s*\d{1,2}|\d{1,2}\.\s*satz|"
    r"(?:primo|secondo|terzo|quarto|prima|seconda|terza)\s+periodo|"
    r"periodo\s*\d{1,2}|per\.\s*\d{1,2})(?![\wÀ-ÿ])",
    _FLAGS,
)
_PREPOSITION = r"(?:du|de\s+la|de\s+l['\u2019]|des|der|dell['\u2019]|della|del|dello|dei|degli)"
_ARTICLE_WORD = r"art(?:icles?|icoli|icolo|ikel|ikeln|t)?\.?\s*"
_ARTICLE_ARTICLE = (
    r"(?:l['\u2019]\s*|les\s+|des\s+|der\s+|den\s+|dem\s+|gli\s+|"
    r"dell['\u2019]\s*|degli\s+)?"
)
# Lists: "art. 429 et 430", "Art. 8 und Art. 13", "art. 2 CC; art. 8 CEDH".
_CONNECTOR_RE = re.compile(
    r"(?:\s*[,;]\s*|\s+(?:et|und|e|ou|oder|o|ainsi\s+que|sowie|resp\.|"
    r"respectivement|bzw\.|beziehungsweise|rispettivamente)\s+)"
    rf"(?:{_ARTICLE_ARTICLE}(?P<keyword>{_ARTICLE_WORD}))?(?=\d)",
    _FLAGS,
)
# Related provisions: "art. 429 al. 1 let. c en relation avec l'art. 431
# CPP", "Art. 8 i.V.m. Art. 13 BV"; always followed by "art.".
_RELATION_RE = re.compile(
    r"\s*,?\s*(?:en\s+relation\s+avec|en\s+lien\s+avec|"
    r"en\s+liaison\s+avec|en\s+corrélation\s+avec|combinés?\s+avec|"
    r"i\.\s*V\.\s*m\.|in\s+Verbindung\s+mit|"
    r"in\s+relazione\s+(?:con|al(?:l['\u2019])?)|"
    r"in\s+combinato\s+disposto\s+con|cum)\s*"
    rf"{_ARTICLE_ARTICLE}(?P<keyword>{_ARTICLE_WORD})(?=\d)",
    _FLAGS,
)
_CLAUSE_END_RE = re.compile(r"\s*(?:[.,;:)\]]|$)")
_UNKNOWN_ACT_RE = re.compile(
    r"(?:a|n|rev)?[A-ZÄÖÜ][A-Za-zÄÖÜäöüéèàçâ]{0,11}"
    r"(?:-[A-Z][A-Za-z]{1,3})?\.?(?:/[A-Z]{2})?(?![\wÀ-ÿ])"
)
# Upper-case words that follow article numbers but are not acts.
_NOT_ACTS = frozenset(
    {
        "ATF",
        "BGE",
        "DTF",
        "JdT",
        "SJ",
        "RO",
        "AS",
        "FF",
        "BBl",
        "RS",
        "SR",
        "TF",
        "BGer",
        "CHF",
        "II",
        "III",
        "IV",
        "VI",
        "VII",
        "VIII",
        "IX",
        "XI",
        "XII",
    }
)


def _abbreviation_pattern(abbreviation: str) -> str:
    parts = []
    for char in abbreviation:
        if char == ".":
            parts.append(r"\.?\s*")
        elif char == " ":
            parts.append(r"\s+")
        elif char == "-":
            parts.append(r"[-\s]?")
        else:
            parts.append(re.escape(char))
    pattern = "".join(parts)
    if pattern.endswith(r"\s*"):
        pattern = pattern[: -len(r"\s*")]
    return pattern + r"\.?"


def _known_acts_re() -> re.Pattern[str]:
    abbreviations = {a for act in CATALOGUE for a in act.all_abbreviations}
    patterns = [
        _abbreviation_pattern(abbreviation)
        for abbreviation in sorted(abbreviations, key=len, reverse=True)
    ]
    return re.compile(
        rf"(?:{'|'.join(patterns)})(?![\wÀ-ÿ])(?!/[A-Za-z])", _FLAGS
    )


_KNOWN_ACT_RE = _known_acts_re()
# Abbreviations whose official form ends with a dot ("Cst.", "Cost.").
_DOTTED_ACT_KEYS = frozenset(
    normalize_act_key(abbreviation)
    for act in CATALOGUE
    for abbreviation in act.all_abbreviations
    if abbreviation.endswith(".")
)
_PREPOSITION_ACT_RE = re.compile(
    rf"\s*{_PREPOSITION}\s*(?={_KNOWN_ACT_RE.pattern})", _FLAGS
)
_SPACE_RE = re.compile("[\\s\u00a0\u202f]+")
_GAP_RE = re.compile(r"\s*")
_COMMA_GAP_RE = re.compile(r"\s*,\s*")


@dataclass(frozen=True, slots=True)
class StatuteReference:
    """One statute citation found in a text.

    ``act`` is the abbreviation as written (``StPO``) and ``sr`` its SR number
    when the act is in the catalogue. ``article`` is the canonical article
    designation (``429``, ``5a``, ``269bis``, ``1 Tit. fin.``); a range sets
    ``article_end`` and ``ss`` / ``ff.`` sets ``following``. ``start`` and
    ``end`` delimit the citation in the original text.
    """

    act: str | None
    sr: str | None
    article: str
    paragraph: str | None = None
    letter: str | None = None
    number: str | None = None
    article_end: str | None = None
    following: bool = False
    text: str = ""
    start: int = 0
    end: int = 0


@dataclass
class _Item:
    article: str
    start: int
    end: int
    article_end: str | None = None
    following: bool = False
    paragraph: str | None = None
    letter: str | None = None
    number: str | None = None
    qualifier: str = ""
    act: str | None = None
    via_keyword: bool = True


def _canonical_number(raw: str) -> str:
    return re.sub(r"\s+", "", raw).lower()


def _clean_letter(raw: str) -> str:
    return raw.rstrip(")").lower()


class _Scanner:
    def __init__(self, text: str) -> None:
        self.text = text

    def match(
        self, pattern: re.Pattern[str], pos: int
    ) -> re.Match[str] | None:
        return pattern.match(self.text, pos)

    def item(self, pos: int, via_keyword: bool) -> _Item | None:
        number = self.match(_NUMBER_RE, pos)
        if number is None:
            return None
        item = _Item(
            article=_canonical_number(number.group(0)),
            start=pos,
            end=number.end(),
            via_keyword=via_keyword,
        )
        pos = number.end()
        range_sep = self.match(_RANGE_RE, pos)
        if range_sep is not None:
            end_number = self.match(_NUMBER_RE, range_sep.end())
            if end_number is not None:
                item.article_end = _canonical_number(end_number.group(0))
                pos = end_number.end()
        pos = self._designations(item, pos)
        pos = self._act(item, pos)
        item.end = pos
        return item

    def _designations(self, item: _Item, pos: int) -> int:
        while True:
            following = self.match(_FOLLOWING_RE, pos)
            if following is not None:
                item.following = True
                pos = following.end()
                continue
            final_title = self.match(_FINAL_TITLE_RE, pos)
            if final_title is not None:
                item.qualifier = FINAL_TITLE
                pos = final_title.end()
                continue
            provisions = self.match(_PROVISIONS_RE, pos)
            if provisions is not None:
                kind = provisions.group("kind").lower()
                item.qualifier = (
                    "disp. fin." if "fin" in kind else "disp. trans."
                )
                pos = provisions.end()
                continue
            sentence = self.match(_SENTENCE_RE, pos)
            if sentence is not None:
                pos = sentence.end()
                continue
            advanced = False
            for kind, pattern in _SUB_RES.items():
                sub = self.match(pattern, pos)
                if sub is None:
                    continue
                value = sub.group("value")
                if getattr(item, kind) is None:
                    setattr(
                        item,
                        kind,
                        _clean_letter(value)
                        if kind == "letter"
                        else _canonical_number(value),
                    )
                pos = self._continuations(kind, sub.end())
                advanced = True
                break
            if not advanced:
                return pos

    def _continuations(self, kind: str, pos: int) -> int:
        """Skip ``al. 1 et 2`` / ``let. a-c`` lists after a designation."""
        pattern = _VALUE_CONTINUATION_RE[kind]
        while True:
            continuation = self.match(pattern, pos)
            if continuation is None:
                return pos
            if self.match(_SENTENCE_RE, pos):
                # "al. 2, 1re phrase": an ordinal, not another paragraph.
                return pos
            value = continuation.group("value")
            if kind != "letter":
                digits = re.match(r"\d+", value)
                if digits is None or int(digits.group(0)) > 20:
                    return pos
                if self.match(_ANY_SUB_RE, continuation.end()):
                    # "al. 1 et 6 al. 2": 6 is the next article.
                    return pos
            pos = continuation.end()

    def _act(self, item: _Item, pos: int) -> int:
        preposition = self.match(_PREPOSITION_ACT_RE, pos)
        start = preposition.end() if preposition is not None else pos
        # A known act may follow a comma ("al. 2, 1re phrase, Cst.").
        for gap in (_GAP_RE, _COMMA_GAP_RE):
            gap_match = self.match(gap, start)
            if gap_match is None:
                continue
            known = self.match(_KNOWN_ACT_RE, gap_match.end())
            if known is not None:
                act_text = _SPACE_RE.sub(" ", known.group(0)).strip()
                end = known.end()
                if (
                    act_text.endswith(".")
                    and normalize_act_key(act_text) not in _DOTTED_ACT_KEYS
                ):
                    # "art. 111 CP." - the dot ends the sentence.
                    act_text = act_text[:-1]
                    end -= 1
                item.act = act_text
                return end
        if preposition is not None:
            return pos
        gap_match = self.match(_GAP_RE, start)
        token_start = gap_match.end() if gap_match is not None else start
        unknown = self.match(_UNKNOWN_ACT_RE, token_start)
        if unknown is not None:
            bare = unknown.group(0).rstrip(".")
            uppercase = sum(1 for char in bare if char.isupper())
            if uppercase >= 2 and bare not in _NOT_ACTS:
                item.act = bare
                return unknown.start() + len(bare)
        return pos

    def chain(self, pos: int) -> tuple[list[_Item], int]:
        """Parse ``art. N ... [et N ...]*`` starting after the keyword."""
        items: list[_Item] = []
        first = self.item(pos, via_keyword=True)
        if first is None:
            return items, pos
        items.append(first)
        pos = first.end
        while True:
            connector = self.match(_CONNECTOR_RE, pos) or self.match(
                _RELATION_RE, pos
            )
            if connector is None:
                break
            keyword_start = connector.start("keyword")
            following = self.item(
                connector.end(), via_keyword=keyword_start >= 0
            )
            if following is None:
                break
            if not following.via_keyword and not self._plausible(following):
                break
            if keyword_start >= 0:
                following.start = keyword_start
            items.append(following)
            pos = following.end
        return items, pos

    def _plausible(self, item: _Item) -> bool:
        """A bare number after ``et`` is an article only in citation shape."""
        if item.act or item.paragraph or item.letter or item.number:
            return True
        if item.following or item.article_end:
            return True
        if self.match(_CLAUSE_END_RE, item.end):
            return True
        return bool(self.match(_CONNECTOR_RE, item.end))


def _resolve(item: _Item, text: str) -> StatuteReference:
    act = find_act(item.act) if item.act else None
    paragraph, number = item.paragraph, item.number
    if act is not None and act.is_treaty and number and not paragraph:
        paragraph, number = number, None
    article = item.article
    article_end = item.article_end
    if item.qualifier:
        article = f"{article} {item.qualifier}"
        if article_end:
            article_end = f"{article_end} {item.qualifier}"
    return StatuteReference(
        act=item.act,
        sr=act.sr if act else None,
        article=article,
        paragraph=paragraph,
        letter=item.letter,
        number=number,
        article_end=article_end,
        following=item.following,
        text=text[item.start : item.end].strip(),
        start=item.start,
        end=item.end,
    )


def _propagate_acts(items: list[_Item]) -> None:
    """``art. 429 et 430 CPP``: earlier items take the next item's act."""
    next_act: str | None = None
    for item in reversed(items):
        if item.act:
            next_act = item.act
        elif next_act:
            item.act = next_act


def extract_references(text: str | None) -> list[StatuteReference]:
    """All statute citations in ``text``, in order of appearance."""
    if not text or not isinstance(text, str):
        return []
    scanner = _Scanner(text)
    references: list[StatuteReference] = []
    pos = 0
    while True:
        keyword = _ARTICLE_KEYWORD_RE.search(text, pos)
        if keyword is None:
            break
        items, end = scanner.chain(keyword.end())
        if not items:
            pos = keyword.end()
            continue
        items[0].start = keyword.start()
        _propagate_acts(items)
        references.extend(_resolve(item, text) for item in items)
        pos = max(end, keyword.end())
    return references


_LEADING_ACT_RE = re.compile(
    rf"^\s*(?P<act>{_KNOWN_ACT_RE.pattern})\s*,?\s*"
    rf"(?:art(?:icle|ikel|icolo)?\.?\s*)?(?P<rest>\d.*)$",
    _FLAGS,
)


def parse_reference(text: str | None) -> StatuteReference | None:
    """The first statute citation in ``text``, or ``None``.

    Besides the forms of :func:`extract_references`, a bare citation without
    ``art.`` is accepted (``429 al. 1 CPP``, ``CPP 429``).
    """
    if not text or not isinstance(text, str):
        return None
    references = extract_references(text)
    if references:
        first = references[0]
        if first.act is None:
            # "StPO Art. 429 Abs. 1": the act written before the article.
            before = text[: first.start].strip().rstrip(",").strip()
            if before and _KNOWN_ACT_RE.fullmatch(before):
                act_text = _SPACE_RE.sub(" ", before)
                act = find_act(act_text)
                return replace(
                    first,
                    act=act_text,
                    sr=act.sr if act else None,
                    text=text[len(text) - len(text.lstrip()) : first.end],
                    start=len(text) - len(text.lstrip()),
                )
        return first
    stripped = text.strip()
    leading = _LEADING_ACT_RE.match(stripped)
    if leading is not None:
        rest = leading.group("rest")
        reference = parse_reference(f"art. {rest}")
        if reference is not None and reference.act is None:
            act_text = _SPACE_RE.sub(" ", leading.group("act")).strip()
            act = find_act(act_text)
            return replace(
                reference,
                act=act_text,
                sr=act.sr if act else None,
                text=stripped,
                start=0,
                end=len(text),
            )
        return reference
    if stripped[:1].isdigit():
        prefix = "art. "
        references = extract_references(prefix + stripped)
        if references:
            leading_space = len(text) - len(text.lstrip())
            first = references[0]
            end = first.end - len(prefix) + leading_space
            return replace(
                first,
                start=leading_space,
                end=end,
                text=text[leading_space:end].strip(),
            )
    return None


_LABELS = {
    "fr": {
        "article": "art.",
        "paragraph": "al.",
        "treaty_paragraph": "par.",
        "letter": "let.",
        "number": "ch.",
        "following": "ss",
    },
    "de": {
        "article": "Art.",
        "paragraph": "Abs.",
        "treaty_paragraph": "Ziff.",
        "letter": "Bst.",
        "number": "Ziff.",
        "following": "ff.",
    },
    "it": {
        "article": "art.",
        "paragraph": "cpv.",
        "treaty_paragraph": "par.",
        "letter": "lett.",
        "number": "n.",
        "following": "segg.",
    },
}


_FINAL_TITLE_LABELS = {"fr": FINAL_TITLE, "de": "SchlT", "it": "tit. fin."}


def format_reference(reference: StatuteReference, lang: str = "fr") -> str:
    """Citation in the usual form of ``lang``.

    ``art. 429 al. 1 let. c CPP`` (fr), ``Art. 429 Abs. 1 Bst. c StPO``
    (de), ``art. 429 cpv. 1 lett. c CPP`` (it). The act abbreviation is
    translated when the act is in the catalogue.
    """
    language = lang if lang in LANGUAGES else LANGUAGES[0]
    labels = _LABELS[language]
    act = find_act(reference.sr) if reference.sr else None
    parts = [labels["article"]]
    article = reference.article
    if article.endswith(FINAL_TITLE):
        article = article.replace(FINAL_TITLE, _FINAL_TITLE_LABELS[language])
    if reference.article_end:
        article = f"{article}-{reference.article_end}"
    parts.append(article)
    if reference.paragraph:
        marker = (
            labels["treaty_paragraph"]
            if act is not None and act.is_treaty
            else labels["paragraph"]
        )
        parts.append(f"{marker} {reference.paragraph}")
    if reference.number:
        parts.append(f"{labels['number']} {reference.number}")
    if reference.letter:
        parts.append(f"{labels['letter']} {reference.letter}")
    if reference.following:
        parts.append(labels["following"])
    if act is not None:
        parts.append(act.abbreviation(language))
    elif reference.act:
        parts.append(reference.act)
    return " ".join(parts)
