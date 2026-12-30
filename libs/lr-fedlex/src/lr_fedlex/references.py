"""Parse Swiss statute citations in French, German and Italian.

Recognised forms, with the act resolved to its SR number through the
catalogue (:func:`lr_fedlex.default_catalogue`). Abbreviations of the curated
acts are case- and dot-insensitive; those of the acts generated from Fedlex
match as written, and only when one act uses them (``art. 5 LCart``; an
abbreviation two acts share, or a withheld one such as ``LPA``, keeps
``sr=None``). In a text that is not federal (``federal=False``: a
cantonal decision, a question for a cantonal court), the abbreviation of a
generated act may well be a cantonal act's (``LPers``, ``LMP``): it then
resolves only when the text also designates the federal act, by its SR
number (``RS 172.220.1``, ``SR 172.220.1``) or one of its titles. Curated
acts resolve in any text::

    art. 429 al. 1 let. c CPP        Art. 429 Abs. 1 lit. c StPO
    art. 429 cpv. 1 lett. c CPP      Art. 429 Abs. 1 Bst. c StPO
    art. 5 par. 5 CEDH               Art. 5 Ziff. 5 EMRK
    art. 5 § 1 let. c CEDH           art. 6 n. 1 CEDU
    art. 41 ss CO                    Art. 41 ff. OR / art. 41 e segg. CO
    art. 429-431 CPP                 Art. 2 bis Art. 4 ZGB
    art. 429 et 430 CPP              artt. 429 e 430 CPP
    art. 29 al. 2 Cst. et 6 par. 1 CEDH
    art. 41 al. 1 et 2 CO            art. 336c al. 1 let. c et al. 2 CO
    art. 8 Cst.                      Art. 1 SchlT ZGB / art. 1 Tit. fin. CC
    art. 140 ch. 1 al. 1 CP          art. 1er al. 1 CC / article premier CC
    art. 29 al. 2, 1re phrase, Cst.  art. 10 al. 3 in fine CPP

Paragraphs are ``al.`` / ``Abs.`` / ``cpv.`` / ``par.`` / ``§``, letters
``let.`` / ``lit.`` / ``Bst.`` / ``lett.`` and numbers ``ch.`` / ``Ziff.`` /
``n.`` / ``cifra``. In treaties (SR ``0.*``) the numbered paragraphs are
cited with ``ch.`` / ``Ziff.`` / ``n.``, so those are read as paragraphs.
Lists and ranges of paragraphs, letters and numbers are kept
(``paragraphs``, ``letters``, ``numbers``); sentence designations (``1re
phrase``, ``Satz 2``, ``in fine``) are skipped.

An article listed before the act it belongs to takes that act
(``art. 429 et 430 CPP``). Cantonal acts are never resolved to the federal
act of the same name: ``art. 36 Cst./GE``, ``Cst-GE``, ``Cst. GE``,
``Cst. genevoise`` and ``CPP-GE`` keep ``sr=None``. Unknown acts are kept as
written with ``sr=None`` when they look like an abbreviation
(``art. 20 LPAC``); an article without any act has ``act=None``. Malformed
input never raises and long inputs are scanned in linear time.

Geneva acts (:mod:`lr_fedlex.geneva`) resolve to their rsGE number in
``cantonal_sr``, with ``canton`` ``GE`` (``sr`` stays ``None``): an
abbreviation of the Geneva catalogue followed by a Geneva marker in any text
(``art. 62 LPA/GE``, ``art. 4 LREC-GE``, ``art. 36 Cst./GE``, ``LaCP
genevoise``; a generic ``cant.`` means the text's canton), and a bare one
where the text's canton is Geneva (``canton="GE"``: a Geneva decision, a
question for a Geneva court) and it names no federal act there: a curated
federal act always wins (``CPP`` is the federal code in Geneva too), a
generated one only when the text gives its SR number or title.
"""

from __future__ import annotations

import functools
import re

from dataclasses import dataclass, field, replace
from typing import Iterable

from .articles import (
    ANNEX_PATTERN,
    ANNEX_WORDS,
    FINAL_TITLE,
    LATIN_SUFFIXES,
    annex_suffix,
    split_annex,
)
from .catalogue import (
    _TITLE_DATE_RE,
    LANGUAGES,
    NOT_ACTS,
    ActCatalogue,
    FedlexAct,
    default_catalogue,
    normalize_act_key,
)
from .geneva import CANTON, GenevaAct, geneva_catalogue, split_canton

__all__ = [
    "StatuteReference",
    "extract_references",
    "format_reference",
    "parse_reference",
]

_LATIN = "|".join(sorted((*LATIN_SUFFIXES, "nonies"), key=len, reverse=True))
_FLAGS = re.IGNORECASE | re.UNICODE
_WORD_END = r"(?![\wÀ-ÿ])"
# An optional comma between designations, linear on long runs of spaces.
_SEP = r"\s*(?:,\s*)?"
_FIRST_WORDS = r"premier|première|premiere|primo|erster"

# Article number: digits with an attached ordinal (1er), letter and/or Latin
# ordinal (55a, 269bis, 64abis), or a spaced Latin ordinal that does not
# start a range ("335 bis CP", but not "429 bis 431" / "2 bis Art. 4").
_ARTNUM = (
    rf"\d{{1,4}}(?!\d)"
    rf"(?:(?:er|re)(?![a-zà-ÿ])"
    rf"|[a-z](?:{_LATIN})?(?![a-zà-ÿ])"
    rf"|(?:{_LATIN})(?![a-zà-ÿ]))?"
    rf"(?:[ \t](?:{_LATIN})(?![a-zà-ÿ])"
    rf"(?![ \t]*(?:\d|art\b|artikel\b)))?"
)
_ARTICLE_KEYWORD_RE = re.compile(
    r"(?<![\wÀ-ÿ])(?:art(?:icles?|icoli|icolo|ikel|ikeln|t)?)"
    rf"\.?\s*(?=\d|(?:{_FIRST_WORDS}){_WORD_END})"
    # « § 22 VRG/ZH »: how several cantons number their articles. Read only
    # before an act naming its canton: elsewhere « § » marks a paragraph.
    r"|(?P<sign>§§?)\s*(?=\d)",
    _FLAGS,
)
# An act written with its canton: « VRG/ZH ».
_CANTONAL_ACT_RE = re.compile(r"/[A-Z]{2}$")
_NUMBER_RE = re.compile(_ARTNUM, _FLAGS)
_FIRST_RE = re.compile(rf"(?:{_FIRST_WORDS}){_WORD_END}", _FLAGS)
_RANGE_RE = re.compile(
    r"(?:\s*(?:-|\u2013|\u2014)\s*|\s+(?:à|a|bis)\s+)"
    rf"(?:art(?:ikel)?\.?\s*)?(?={_ARTNUM})",
    _FLAGS,
)
_FOLLOWING_RE = re.compile(
    r"\s*(?:(?:et|e|und)\s+)?(?:et\s+suiv(?:ants)?\.?|ss\.?|s\.|sv\.|"
    rf"suiv\.|ff\.?|f\.|segg\.?|seg\.?|sgg\.?|seguenti){_WORD_END}",
    _FLAGS,
)
_FINAL_TITLE_RE = re.compile(
    rf"{_SEP}(?:tit(?:re)?\.?\s*fin(?:al)?\.?|titolo\s+finale|"
    rf"schlt(?:it)?\.?){_WORD_END}",
    _FLAGS,
)
# With what joins it to the agreement: « annexe I à l'ALCP », « Anhang I
# zum FZA ».
_ANNEX_RE = re.compile(
    rf"{_SEP}{ANNEX_PATTERN}"
    r"(?:\s+(?:à\s+l['\N{RIGHT SINGLE QUOTATION MARK}]"
    r"|all['\N{RIGHT SINGLE QUOTATION MARK}]|zum\b))?",
    _FLAGS,
)
_PROVISIONS_RE = re.compile(
    rf"{_SEP}(?P<kind>disp(?:\.|ositions?)\s*(?:trans(?:\.|itoires?)|"
    r"fin(?:\.|ales?))|übest\.?|schlb(?:est)?\.?|disp\.\s*trans\.|"
    rf"disp\.\s*fin\.){_WORD_END}",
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
    "paragraph": (
        rf"\d{{1,3}}(?:er|re)?(?:\s?(?:{_LATIN})(?![a-z])(?!\s*\d))?"
        rf"(?![\d\w])|(?:{_FIRST_WORDS}){_WORD_END}"
    ),
    "letter": rf"[a-z](?:{_LATIN})?(?![a-zà-ÿ])\)?",
    "number": rf"\d{{1,3}}[a-z]?(?:{_LATIN})?(?![a-zà-ÿ])",
}
_SUB_RES = {
    kind: re.compile(
        rf"{_SEP}(?<![\wÀ-ÿ])(?:{marker})(?P<value>{_VALUE[kind]})",
        _FLAGS,
    )
    for kind, marker in _SUB_MARKERS.items()
}
# "let. c et al. 2": another designation of the same article.
_SUB_LIST_RES = {
    kind: re.compile(
        r"\s+(?:et|und|e|ou|oder|o)\s+"
        rf"(?:{marker})(?P<value>{_VALUE[kind]})",
        _FLAGS,
    )
    for kind, marker in _SUB_MARKERS.items()
}
_PARAGRAPH_MARKER_RE = re.compile(
    rf"{_SEP}(?:{_SUB_MARKERS['paragraph']})\w", _FLAGS
)
_CONTINUATION_RES = {
    kind: re.compile(
        r"(?:\s*(?P<range>-|\u2013)\s*|\s*,\s*|"
        r"\s+(?:(?P<range_word>à|bis)|et|und|e|ou|oder|o)\s+)"
        rf"(?P<value>{value})",
        _FLAGS,
    )
    for kind, value in _VALUE.items()
}
_SENTENCE_RE = re.compile(
    rf"{_SEP}(?:\d{{1,2}}\s*(?:re|ère|er|e|ème|eme|è)?\s*phrase|"
    r"(?:première|premiere|deuxième|deuxieme|seconde|second|troisième|"
    r"troisieme|quatrième|quatrieme|dernière|derniere)\s+phrase|"
    r"phr\.\s*\d{1,2}|"
    r"(?:satz|s\.)\s*\d{1,2}|\d{1,2}\.\s*satz|"
    r"(?:erster|zweiter|dritter|vierter|letzter)\s+satz(?:teil)?|"
    r"(?:primo|secondo|terzo|quarto|ultimo|prima|seconda|terza)\s+periodo|"
    r"periodo\s*\d{1,2}|per\.\s*\d{1,2}|"
    rf"in\s+fine|in\s+initio|in\s+limine|i\.\s*f\.|i\.\s*i\.){_WORD_END}",
    _FLAGS,
)
_PREPOSITION = (
    r"(?:du|de\s+la|de\s+l['\u2019]|des|der|dell['\u2019]|della|del|dello|"
    r"dei|degli)"
)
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
    rf"{_SEP}(?:en\s+relation\s+avec|en\s+lien\s+avec|"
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
_CANTONS = (
    "AG|AI|AR|BE|BL|BS|FR|GE|GL|GR|JU|LU|NE|NW|OW|SG|SH|SO|SZ|TG|TI|UR|VD|"
    "VS|ZG|ZH"
)
# A canton after the abbreviation makes it a cantonal act: "Cst./GE",
# "Cst-GE", "Cst. GE", "CPP GE" (codes are upper case), or an adjective:
# "Cst. gen.", "Cst. genevoise", "Cost. cant.".
_CANTON_CODE_RE = re.compile(rf"\s*\.?\s*[/\-]?\s*(?:{_CANTONS})(?![\wÀ-ÿ])")
_CANTON_WORD_RE = re.compile(
    r"\s*(?:cant(?:onale?|onal)?\.?|gen\.|genevoise|vaudoise|valaisanne|"
    r"fribourgeoise|neuch[aâ]teloise|jurassienne|bernoise|tessinoise|"
    r"zurichoise|ticinese|kantonal\w*|cantonale|cantonal)"
    rf"(?:{_WORD_END}|(?<=\.))",
    _FLAGS,
)
_MAX_LIST = 20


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


def _alternation(abbreviations: Iterable[str]) -> str:
    """Regex matching any of ``abbreviations``, longest first."""
    patterns = [
        _abbreviation_pattern(abbreviation)
        for abbreviation in sorted(set(abbreviations), key=len, reverse=True)
    ]
    if not patterns:
        return "(?!)"
    return f"(?:{'|'.join(patterns)}){_WORD_END}(?!/[A-Za-z])"


@dataclass(frozen=True)
class _Grammar:
    """Patterns recognising the acts of one catalogue.

    Curated abbreviations match in any case (``cst``, ``CPP``), except
    those of two capitals, which are words too (``OR``, not the English
    « Article 6 or Article 13 » nor « Or, » opening a sentence; ``CO``,
    ``CC``, ``CP``, ``PA``); generated ones only as written (``LA`` is the
    Aviation Act, ``la`` an article). The patterns matching only as written
    switch case-insensitivity off.
    """

    catalogue: ActCatalogue
    known: tuple[re.Pattern[str], ...]
    # Abbreviations whose official form ends with a dot ("Cst.", "Cost.").
    dotted: frozenset[str]
    preposition: re.Pattern[str]
    leading: re.Pattern[str]

    def known_act(self, text: str, pos: int) -> re.Match[str] | None:
        """The longest known act at ``pos`` (curated on a tie)."""
        best: re.Match[str] | None = None
        for pattern in self.known:
            found = pattern.match(text, pos)
            if found is not None and (
                best is None or found.end() > best.end()
            ):
                best = found
        return best

    def is_known_act(self, text: str) -> bool:
        return any(pattern.fullmatch(text) for pattern in self.known)


def _word_like(abbreviation: str) -> bool:
    """Whether a curated abbreviation is also a word: two capitals."""
    return (
        len(abbreviation) == 2
        and abbreviation.isalpha()
        and abbreviation.isupper()
    )


@functools.lru_cache(maxsize=4)
def _grammar_of(catalogue: ActCatalogue) -> _Grammar:
    curated_abbreviations = catalogue.curated_abbreviations
    curated = _alternation(
        a for a in curated_abbreviations if not _word_like(a)
    )
    words = _alternation(a for a in curated_abbreviations if _word_like(a))
    as_written = f"(?-i:{words})"
    generated = f"(?-i:{_alternation(catalogue.generated_abbreviations)})"
    either = f"(?:{curated}|{as_written}|{generated})"
    return _Grammar(
        catalogue=catalogue,
        known=(
            re.compile(curated, _FLAGS),
            re.compile(as_written, _FLAGS),
            re.compile(generated, _FLAGS),
        ),
        dotted=frozenset(
            normalize_act_key(abbreviation)
            for abbreviation in (
                *catalogue.curated_abbreviations,
                *catalogue.generated_abbreviations,
            )
            if abbreviation.endswith(".")
        ),
        preposition=re.compile(rf"\s*{_PREPOSITION}\s*(?={either})", _FLAGS),
        leading=re.compile(
            rf"^\s*(?P<act>{either}){_SEP}"
            rf"(?:art(?:icle|ikel|icolo)?\.?\s*)?(?P<rest>\d.*)$",
            _FLAGS,
        ),
    )


def _grammar() -> _Grammar:
    return _grammar_of(default_catalogue())


_SPACE_RE = re.compile("[\\s\u00a0\u202f]+")
_GAP_RE = re.compile(r"\s*")
_COMMA_GAP_RE = re.compile(r"\s*,\s*")
_APOSTROPHES = str.maketrans({"\u2019": "'", "\u02bc": "'"})


def _fold(text: str) -> str:
    """``text`` for a title comparison: case, spaces and apostrophes, and
    without the enactment dates titles carry (``loi fédérale du 18 mars
    1994 sur l'assurance-maladie`` is the title ``Loi fédérale sur
    l'assurance-maladie``)."""
    folded = _SPACE_RE.sub(" ", text.translate(_APOSTROPHES)).casefold()
    return _TITLE_DATE_RE.sub("", folded)


class _Context:
    """Which catalogue acts may resolve in one text.

    Curated acts resolve in any text, generated acts in a federal one and
    in a text of a canton whose whole collection is known (Geneva: an
    abbreviation none of its acts bears); in another, a generated act
    resolves only when the text also gives its SR number after ``RS`` /
    ``SR`` or one of its titles, since its abbreviation may be a cantonal
    act's (``LPers``, ``LMP``). ``canton`` is the canton of the text
    (``GE``), whose acts a bare abbreviation may name.
    """

    def __init__(self, text: str, federal: bool, canton: str = "") -> None:
        self.text = text
        self.federal = federal
        self.canton = (canton or "").strip().upper()
        self._folded: str | None = None
        self._designated: dict[str, bool] = {}

    def allows(self, act: FedlexAct | None) -> FedlexAct | None:
        """``act`` when it may resolve in this text, else ``None``."""
        if act is None or self.federal or act.is_curated:
            return act
        return act if self.designated(act) else None

    def designated(self, act: FedlexAct) -> bool:
        """Whether the text gives the act's SR number or one of its titles."""
        if act.sr not in self._designated:
            self._designated[act.sr] = self._designates(act)
        return self._designated[act.sr]

    def resolve(
        self, written: str | None, cantonal: bool, catalogue: ActCatalogue
    ) -> tuple[FedlexAct | None, GenevaAct | None]:
        """The federal or the Geneva act ``written`` names in this text."""
        if not written:
            return None, None
        if cantonal:
            base, canton = split_canton(written)
            if canton == "":
                canton = self.canton
            if canton != CANTON:
                return None, None
            return None, geneva_catalogue().find(base, marked=True)
        federal = catalogue.find(written)
        if federal is not None and federal.is_curated:
            return federal, None
        if self.canton == CANTON:
            local = geneva_catalogue().find(written)
            if local is not None:
                if federal is not None and self.designated(federal):
                    return federal, None
                return None, local
            # The canton's whole collection is known (every act of the
            # rsGE): an abbreviation none of its acts bears is the federal
            # act's, curated or not.
            return federal, None
        return self.allows(federal), None

    def _designates(self, act: FedlexAct) -> bool:
        marker = re.compile(
            rf"(?<![\wÀ-ÿ])(?:RS|SR)[\s\u00a0\u202f]*{re.escape(act.sr)}"
            r"(?!\.?\d)"
        )
        if marker.search(self.text):
            return True
        if self._folded is None:
            self._folded = _fold(self.text)
        return any(
            title.strip() and _fold(title.strip()) in self._folded
            for _, title in act.titles
        )


@dataclass(frozen=True, slots=True)
class StatuteReference:
    """One statute citation found in a text.

    ``act`` is the abbreviation as written (``StPO``, ``Cst./GE``) and ``sr``
    its SR number when it is a federal act of the catalogue; a Geneva act
    sets ``canton`` (``GE``) and its rsGE number in ``cantonal_sr``
    instead (see the module documentation). ``article`` is
    the canonical article designation (``429``, ``5a``, ``269bis``,
    ``1 Tit. fin.``); a range sets ``article_end`` and ``ss`` / ``ff.`` sets
    ``following``. ``paragraph``, ``letter`` and ``number`` are the first
    designation of each kind and ``paragraphs``, ``letters``, ``numbers``
    all of them (``al. 1 et 2`` -> ``("1", "2")``; ranges are expanded).
    ``number_first`` records ``ch. 1 al. 2`` order. ``start`` and ``end``
    delimit the citation in the original text.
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
    paragraphs: tuple[str, ...] = ()
    letters: tuple[str, ...] = ()
    numbers: tuple[str, ...] = ()
    number_first: bool = False
    canton: str | None = None
    cantonal_sr: str | None = None


@dataclass
class _Item:
    article: str
    start: int
    end: int
    article_end: str | None = None
    following: bool = False
    paragraphs: list[str] = field(default_factory=list)
    letters: list[str] = field(default_factory=list)
    numbers: list[str] = field(default_factory=list)
    order: list[str] = field(default_factory=list)
    qualifier: str = ""
    act: str | None = None
    cantonal: bool = False
    via_keyword: bool = True

    def values(self, kind: str) -> list[str]:
        return {
            "paragraph": self.paragraphs,
            "letter": self.letters,
            "number": self.numbers,
        }[kind]

    def add(self, kind: str, values: list[str]) -> None:
        target = self.values(kind)
        for value in values:
            if value not in target:
                target.append(value)
        if kind not in self.order:
            self.order.append(kind)

    @property
    def designated(self) -> bool:
        return bool(self.paragraphs or self.letters or self.numbers)


def _canonical_number(raw: str) -> str:
    value = re.sub(r"\s+", "", raw).lower()
    if _FIRST_RE.fullmatch(value):
        return "1"
    return re.sub(r"^(\d+)(?:er|re)$", r"\1", value)


def _clean_letter(raw: str) -> str:
    return raw.rstrip(")").lower()


def _canonical(kind: str, raw: str) -> str:
    return _clean_letter(raw) if kind == "letter" else _canonical_number(raw)


def _expand(kind: str, first: str, last: str) -> list[str]:
    """``("1", "3")`` -> ``["1", "2", "3"]``; ``("b", "d")`` -> b, c, d."""
    if kind == "letter":
        if len(first) == 1 and len(last) == 1 and first < last:
            span = ord(last) - ord(first)
            if span <= _MAX_LIST:
                return [chr(ord(first) + i) for i in range(span + 1)]
        return [first, last]
    if first.isdigit() and last.isdigit():
        lo, hi = int(first), int(last)
        if lo < hi and hi - lo <= _MAX_LIST:
            return [str(n) for n in range(lo, hi + 1)]
    return [first, last]


class _Scanner:
    def __init__(self, text: str, grammar: _Grammar) -> None:
        self.text = text
        self.grammar = grammar

    def match(
        self, pattern: re.Pattern[str], pos: int
    ) -> re.Match[str] | None:
        return pattern.match(self.text, pos)

    def _article_number(self, pos: int) -> re.Match[str] | None:
        return self.match(_NUMBER_RE, pos) or self.match(_FIRST_RE, pos)

    def item(self, pos: int, via_keyword: bool) -> _Item | None:
        number = self._article_number(pos)
        if number is None:
            return None
        item = _Item(
            article=_canonical_number(number.group(0)),
            start=pos,
            end=number.end(),
            via_keyword=via_keyword,
        )
        pos = number.end()
        if item.article.endswith("s") and self.text[pos : pos + 1] == ".":
            # "art. 429s. CPP": "s." (et suivant) glued to the number.
            item.article = item.article[:-1]
            item.following = True
            pos += 1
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
            # Sentences first: "Abs. 3 S. 2" is sentence 2, not "S." (ff.).
            sentence = self.match(_SENTENCE_RE, pos)
            if sentence is not None:
                pos = sentence.end()
                continue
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
            annex = self.match(_ANNEX_RE, pos)
            if annex is not None:
                item.qualifier = annex_suffix(annex.group("annex"))
                pos = annex.end()
                continue
            provisions = self.match(_PROVISIONS_RE, pos)
            if provisions is not None:
                kind = provisions.group("kind").lower()
                item.qualifier = (
                    "disp. fin."
                    if "fin" in kind or "schl" in kind
                    else "disp. trans."
                )
                pos = provisions.end()
                continue
            designation = self._designation(item, pos)
            if designation is None:
                return pos
            pos = designation

    def _designation(self, item: _Item, pos: int) -> int | None:
        """One designation (``al. 1``, ``let. c``) with its list, or None."""
        patterns = [_SUB_RES]
        if item.designated:
            patterns.append(_SUB_LIST_RES)
        for group in patterns:
            for kind, pattern in group.items():
                sub = self.match(pattern, pos)
                if sub is None:
                    continue
                item.add(kind, [_canonical(kind, sub.group("value"))])
                return self._continuations(item, kind, sub.end())
        return None

    def _continuations(self, item: _Item, kind: str, pos: int) -> int:
        """``al. 1 et 2`` / ``al. 1-3`` / ``let. a à c`` after a designation.

        A small number after ``et`` continues the list unless it carries its
        own paragraph marker (``al. 1 et 6 al. 2``: art. 6) or is a sentence
        ordinal (``al. 2, 1re phrase``).
        """
        pattern = _CONTINUATION_RES[kind]
        while True:
            continuation = self.match(pattern, pos)
            if continuation is None or self.match(_SENTENCE_RE, pos):
                return pos
            value = _canonical(kind, continuation.group("value"))
            if kind != "letter":
                digits = re.match(r"\d+", value)
                if digits is None or int(digits.group(0)) > _MAX_LIST:
                    return pos
                if self.match(_PARAGRAPH_MARKER_RE, continuation.end()):
                    return pos
            if continuation.group("range") or continuation.group("range_word"):
                previous = item.values(kind)[-1]
                item.add(kind, _expand(kind, previous, value))
            else:
                item.add(kind, [value])
            pos = continuation.end()

    def _cantonal(self, pos: int) -> re.Match[str] | None:
        return self.match(_CANTON_CODE_RE, pos) or self.match(
            _CANTON_WORD_RE, pos
        )

    def _act(self, item: _Item, pos: int) -> int:
        preposition = self.match(self.grammar.preposition, pos)
        start = preposition.end() if preposition is not None else pos
        # A known act may follow a comma ("al. 2, 1re phrase, Cst.").
        for gap in (_GAP_RE, _COMMA_GAP_RE):
            gap_match = self.match(gap, start)
            if gap_match is None:
                continue
            known = self.grammar.known_act(self.text, gap_match.end())
            if known is None:
                continue
            act_text = _SPACE_RE.sub(" ", known.group(0)).strip()
            end = known.end()
            canton = self._cantonal(end)
            if canton is None and act_text.endswith("."):
                canton = self._cantonal(end - 1)
                if canton is not None:
                    end -= 1
                    act_text = act_text[:-1]
            if canton is not None:
                # "art. 36 Cst./GE": the cantonal constitution.
                item.act = _SPACE_RE.sub(
                    " ", act_text + self.text[end : canton.end()]
                ).strip()
                item.cantonal = True
                return canton.end()
            if (
                act_text.endswith(".")
                and normalize_act_key(act_text) not in self.grammar.dotted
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
            if uppercase >= 2 and bare not in NOT_ACTS:
                end = unknown.start() + len(bare)
                canton = self._cantonal(end)
                if canton is not None:
                    # "Art. 9 KV ZH", "art. 62 LPA genevoise": keep the
                    # canton with the act.
                    bare = _SPACE_RE.sub(
                        " ", self.text[unknown.start() : canton.end()]
                    ).strip()
                    end = canton.end()
                item.act = bare
                # "LPA/GE", "LPA-GE", "KV ZH": a canton's act.
                item.cantonal = (
                    "/" in bare
                    or canton is not None
                    or split_canton(bare)[1] is not None
                )
                return end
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
        if item.act or item.designated:
            return True
        if item.following or item.article_end:
            return True
        if self.match(_CLAUSE_END_RE, item.end):
            return True
        return bool(self.match(_CONNECTOR_RE, item.end))


def _resolve(
    item: _Item, text: str, catalogue: ActCatalogue, context: _Context
) -> StatuteReference:
    act, local = context.resolve(item.act, item.cantonal, catalogue)
    paragraphs, numbers = list(item.paragraphs), list(item.numbers)
    number_first = (
        "number" in item.order
        and "paragraph" in item.order
        and item.order.index("number") < item.order.index("paragraph")
    )
    if act is not None and act.is_treaty and numbers and not paragraphs:
        paragraphs, numbers = numbers, []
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
        paragraph=paragraphs[0] if paragraphs else None,
        letter=item.letters[0] if item.letters else None,
        number=numbers[0] if numbers else None,
        article_end=article_end,
        following=item.following,
        text=text[item.start : item.end].strip(),
        start=item.start,
        end=item.end,
        paragraphs=tuple(paragraphs),
        letters=tuple(item.letters),
        numbers=tuple(numbers),
        number_first=number_first,
        canton=CANTON if local else None,
        cantonal_sr=local.number if local else None,
    )


def _propagate_acts(items: list[_Item]) -> None:
    """``art. 429 et 430 CPP``: earlier items take the next item's act."""
    next_item: _Item | None = None
    for item in reversed(items):
        if item.act:
            next_item = item
        elif next_item is not None:
            item.act = next_item.act
            item.cantonal = next_item.cantonal


def extract_references(
    text: str | None, *, federal: bool = True, canton: str = ""
) -> list[StatuteReference]:
    """All statute citations in ``text``, in order of appearance.

    Parameters
    ----------
    text
        Any text; anything else than a non-empty string gives ``[]``.
    federal
        Whether ``text`` is federal (a federal decision, a federal act).
        When it is not, a generated act resolves only when the text also
        gives its SR number or title (see the module documentation).
    canton
        The canton of the text (``GE``), or ``""``: with ``GE``, a bare
        abbreviation of a Geneva act that names no federal act here is the
        Geneva act.

    Returns
    -------
    list[StatuteReference]
        The citations, ``sr`` set for the federal acts resolved,
        ``cantonal_sr`` for the Geneva ones.
    """
    if not text or not isinstance(text, str):
        return []
    grammar = _grammar()
    context = _Context(text, federal, canton)
    scanner = _Scanner(text, grammar)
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
        if keyword["sign"] and not all(
            _CANTONAL_ACT_RE.search(item.act or "") for item in items
        ):
            pos = keyword.end()
            continue
        references.extend(
            _resolve(item, text, grammar.catalogue, context) for item in items
        )
        pos = max(end, keyword.end())
    return references


def parse_reference(
    text: str | None, *, federal: bool = True, canton: str = ""
) -> StatuteReference | None:
    """The first statute citation in ``text``, or ``None``.

    Besides the forms of :func:`extract_references`, a bare citation without
    ``art.`` is accepted (``429 al. 1 CPP``, ``CPP 429``). ``federal`` and
    ``canton`` are as for :func:`extract_references`.
    """
    if not text or not isinstance(text, str):
        return None
    grammar = _grammar()
    context = _Context(text, federal, canton)
    references = extract_references(text, federal=federal, canton=canton)
    if references:
        first = references[0]
        if first.act is None:
            # "StPO Art. 429 Abs. 1": the act written before the article.
            before = text[: first.start].strip().rstrip(",").strip()
            if before and grammar.is_known_act(before):
                act_text = _SPACE_RE.sub(" ", before)
                act, local = context.resolve(
                    act_text, False, grammar.catalogue
                )
                return replace(
                    first,
                    act=act_text,
                    sr=act.sr if act else None,
                    text=text[len(text) - len(text.lstrip()) : first.end],
                    start=len(text) - len(text.lstrip()),
                    canton=CANTON if local else None,
                    cantonal_sr=local.number if local else None,
                )
        return first
    stripped = text.strip()
    leading = grammar.leading.match(stripped)
    if leading is not None:
        rest = leading.group("rest")
        reference = parse_reference(
            f"art. {rest}", federal=federal, canton=canton
        )
        if reference is not None and reference.act is None:
            act_text = _SPACE_RE.sub(" ", leading.group("act")).strip()
            act, local = context.resolve(act_text, False, grammar.catalogue)
            return replace(
                reference,
                act=act_text,
                sr=act.sr if act else None,
                text=stripped,
                start=0,
                end=len(text),
                canton=CANTON if local else None,
                cantonal_sr=local.number if local else None,
            )
        return reference
    if stripped[:1].isdigit():
        prefix = "art. "
        references = extract_references(
            prefix + stripped, federal=federal, canton=canton
        )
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
        "and": "et",
    },
    "de": {
        "article": "Art.",
        "paragraph": "Abs.",
        "treaty_paragraph": "Ziff.",
        "letter": "Bst.",
        "number": "Ziff.",
        "following": "ff.",
        "and": "und",
    },
    "it": {
        "article": "art.",
        "paragraph": "cpv.",
        "treaty_paragraph": "par.",
        "letter": "lett.",
        "number": "n.",
        "following": "segg.",
        "and": "e",
    },
}
#: The Convention, whose paragraphs German calls « Ziff. »; those of the
#: other treaties are « Abs. » (« Art. 3 Abs. 1 KRK »).
ECHR_SR = "0.101"
_QUALIFIER_LABELS = {
    FINAL_TITLE: {"fr": FINAL_TITLE, "de": "SchlT", "it": "tit. fin."},
    "disp. trans.": {
        "fr": "disp. trans.",
        "de": "ÜBest.",
        "it": "disp. trans.",
    },
    "disp. fin.": {"fr": "disp. fin.", "de": "SchlB", "it": "disp. fin."},
}


def _split_qualifier(article: str) -> tuple[str, str]:
    number, annex = split_annex(article)
    if annex:
        return number, annex_suffix(annex)
    for qualifier in _QUALIFIER_LABELS:
        if article.endswith(f" {qualifier}"):
            return article[: -len(qualifier) - 1], qualifier
    return article, ""


def _join(values: tuple[str, ...], conjunction: str) -> str:
    if len(values) <= 1:
        return "".join(values)
    return f"{', '.join(values[:-1])} {conjunction} {values[-1]}"


def format_reference(reference: StatuteReference, lang: str = "fr") -> str:
    """Citation in the usual form of ``lang``.

    ``art. 429 al. 1 let. c CPP`` (fr), ``Art. 429 Abs. 1 Bst. c StPO``
    (de), ``art. 429 cpv. 1 lett. c CPP`` (it). The act abbreviation and the
    final/transitional qualifiers are translated when the act is in the
    catalogue; lists keep all their values (``al. 1 et 2``).
    """
    language = lang if lang in LANGUAGES else LANGUAGES[0]
    labels = _LABELS[language]
    act = default_catalogue().find(reference.sr) if reference.sr else None
    article, qualifier = _split_qualifier(reference.article)
    if reference.article_end:
        end, _ = _split_qualifier(reference.article_end)
        article = f"{article}-{end}"
    parts = [labels["article"], article]
    paragraphs = reference.paragraphs or (
        (reference.paragraph,) if reference.paragraph else ()
    )
    numbers = reference.numbers or (
        (reference.number,) if reference.number else ()
    )
    letters = reference.letters or (
        (reference.letter,) if reference.letter else ()
    )
    paragraph_marker = (
        labels["treaty_paragraph"]
        if act is not None
        and act.is_treaty
        and (language != "de" or act.sr == ECHR_SR)
        else labels["paragraph"]
    )
    designations = [
        (paragraph_marker, paragraphs),
        (labels["number"], numbers),
    ]
    if reference.number_first:
        designations.reverse()
    designations.append((labels["letter"], letters))
    for marker, values in designations:
        if values:
            parts.append(f"{marker} {_join(values, labels['and'])}")
    if reference.following:
        parts.append(labels["following"])
    annex = split_annex(reference.article)[1]
    if annex:
        parts.append(f"{ANNEX_WORDS[language]} {annex}")
    elif qualifier:
        parts.append(_QUALIFIER_LABELS[qualifier][language])
    if act is not None:
        parts.append(act.abbreviation(language))
    elif reference.act:
        parts.append(reference.act)
    return " ".join(parts)
